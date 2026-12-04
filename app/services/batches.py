"""Сервисы: документы, партии (регистрация → лаборатория → сорт → акт приёмки), взаиморасчёты."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from app.config import settings
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Acceptance,
    AuditLog,
    DiscrepancyAct,
    ProductBatch,
    QualityIndicator,
    QualityNorms,
    RawBatch,
    RawBatchProductBatch,
    Receipt,
    Settlement,
    Supplier,
    User,
)
from app.models.enums import BatchStatus, DiscrepancyKind, Grade
from app.reference_data import DOC_PREFIXES
from app.schemas import BatchWeightsImport, GradeCorrectionIn, QualityIn
from app.schemas.batches import QUALITY_FIELDS
from app.services import calculation as calc
from app.services.quality import determine_grade

# Допустимое расхождение веса (факт vs ТТН), при превышении — партия «принята с расхождением»
WEIGHT_DISCREPANCY_TOLERANCE_PCT = Decimal("2.0")

QUALITY_UNITS: dict[str, str] = {
    "fat_percent": "%",
    "protein_percent": "%",
    "density": "кг/м³",
    "acidity": "°T",
    "temperature": "°C",
    "purity_group": "группа",
    "somatic_cells": "тыс./см³",
    "kmafanm": "КОЕ/см³",
    "organoleptic": None,
}

GRADES_ACCEPTABLE = {Grade.extra.value, Grade.highest.value, Grade.first.value}


# ---------- Документы ----------
def _placeholder(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:16]}"


_DOC_NUMBER_ATTR = {Acceptance: "doc_number", DiscrepancyAct: "act_number", Receipt: "number"}


def assign_doc_number(obj: Acceptance | DiscrepancyAct | Receipt, prefix: str, year: int) -> None:
    """Номер вида АП-2026-000123: префикс-год-id (id уникален → номер уникален)."""
    setattr(obj, _DOC_NUMBER_ATTR[type(obj)], f"{prefix}-{year}-{obj.id:06d}")


def fnum(value) -> float | None:
    """Decimal → float для ответов API (None остаётся None)."""
    return float(value) if isinstance(value, Decimal) else value


# ---------- Вспомогательные ----------
async def get_batch(session: AsyncSession, batch_id: int) -> RawBatch:
    batch = await session.get(RawBatch, batch_id)
    if batch is None:
        raise HTTPException(status_code=404, detail="Партия не найдена")
    return batch


async def get_active_norms(session: AsyncSession, norms_id: int | None = None) -> QualityNorms:
    if norms_id:
        norms = await session.get(QualityNorms, norms_id)
        if norms is None:
            raise HTTPException(status_code=404, detail="Версия норм не найдена")
        return norms
    norms = await session.scalar(
        select(QualityNorms).where(QualityNorms.is_active.is_(True)).order_by(QualityNorms.effective_from.desc()).limit(1)
    )
    if norms is None:
        raise HTTPException(status_code=500, detail="Не заданы нормы качества. Выполните миграцию или добавьте версию норм")
    return norms


def snapshot(model) -> dict[str, Any]:
    """Снимок всех колонок объекта (для аудита старое/новое значение)."""
    out: dict[str, Any] = {}
    for c in model.__table__.columns:
        v = getattr(model, c.key)
        if isinstance(v, Decimal):
            v = float(v)
        elif isinstance(v, (datetime,)):
            v = v.isoformat()
        elif hasattr(v, "isoformat"):
            v = v.isoformat()
        out[c.key] = v
    return out


async def weight_discrepancy(batch: RawBatch) -> Decimal | None:
    """Процент расхождения фактического веса с заявленным (None, если вес не введён)."""
    if batch.declared_weight_kg is None or batch.physical_weight_kg is None or batch.declared_weight_kg == 0:
        return None
    diff = abs(batch.physical_weight_kg - batch.declared_weight_kg)
    return (diff / batch.declared_weight_kg * Decimal(100)).quantize(Decimal("0.01"))


async def ensure_discrepancy(session: AsyncSession, batch: RawBatch, kind: str, reason: str, declared_value, actual_value, user: User | None, ip: str | None) -> DiscrepancyAct | None:
    """Создаёт акт расхождения, если для партии нет открытого акта этого типа."""
    existing = await session.scalar(
        select(DiscrepancyAct).where(DiscrepancyAct.batch_id == batch.id, DiscrepancyAct.kind == kind, DiscrepancyAct.status == "open")
    )
    if existing:
        return existing
    act = DiscrepancyAct(
        act_number=_placeholder(DOC_PREFIXES["discrepancy"]),
        batch_id=batch.id,
        kind=kind,
        reason=reason,
        declared_value=str(declared_value) if declared_value is not None else None,
        actual_value=str(actual_value) if actual_value is not None else None,
        created_by=user.id if user else None,
    )
    session.add(act)
    await session.flush()
    assign_doc_number(act, DOC_PREFIXES["discrepancy"], datetime.now(settings.tz).year)
    from app.audit import write_audit

    await write_audit(session, user=user, action="discrepancy.auto_create", entity_type="discrepancy_acts", entity_id=act.id, new_value=snapshot(act), ip_address=ip)
    return act


async def update_batch_state(session: AsyncSession, batch: RawBatch, user: User | None, ip: str | None) -> None:
    """Переводит статус партии по сорту/весу и синхронизирует акт приёмки.

    * сорт «несортовое» → «возврат», акт расхождения (качество);
    * сорт определён и есть фактический вес → «принята» или «принята с расхождением»;
    * иначе → «на лабораторном контроле».
    """
    from app.audit import write_audit

    old_status = batch.status
    grade = batch.grade
    if grade == Grade.substandard.value:
        batch.status = BatchStatus.returned
        await ensure_discrepancy(
            session, batch, DiscrepancyKind.quality.value, "Молоко не соответствует требованиям СТБ 1598-2006 (несортовое)",
            None, batch.grade, user, ip,
        )
        await void_acceptance(session, batch, user, ip)
    elif grade in GRADES_ACCEPTABLE and batch.physical_weight_kg is not None:
        pct = await weight_discrepancy(batch)
        if pct is not None and pct > WEIGHT_DISCREPANCY_TOLERANCE_PCT:
            batch.status = BatchStatus.accepted_with_discrepancy
            await ensure_discrepancy(
                session, batch, DiscrepancyKind.quantity.value,
                f"Расхождение фактического веса с ТТН {pct}% (допустимо до {WEIGHT_DISCREPANCY_TOLERANCE_PCT}%)",
                batch.declared_weight_kg, batch.physical_weight_kg, user, ip,
            )
        else:
            batch.status = BatchStatus.accepted
        await ensure_acceptance(session, batch, user, ip)
    elif grade in GRADES_ACCEPTABLE:
        batch.status = BatchStatus.lab_control
    else:
        batch.status = BatchStatus.lab_control
    if old_status != batch.status:
        await write_audit(session, user=user, action="batch.status", entity_type="raw_batches", entity_id=batch.id,
                          old_value={"status": old_status}, new_value={"status": batch.status}, ip_address=ip)


async def ensure_acceptance(session: AsyncSession, batch: RawBatch, user: User | None, ip: str | None) -> Acceptance:
    """Создаёт или пересчитывает акт приёмки и квитанцию по текущим данным партии."""
    from app.audit import write_audit

    result = calc.calculate(batch, batch.supplier, batch.grade)
    batch.credited_weight_kg = result["credited_weight_kg"]
    batch.fat_kg = result["fat_kg"]
    batch.protein_kg = result["protein_kg"]
    lab_results = {f: calc_json(getattr(batch, f)) for f in QUALITY_FIELDS if getattr(batch, f) is not None}
    # Явный запрос вместо ленивой загрузки связи: в асинхронном коде обращение
    # к незагруженному атрибуту приводит к MissingGreenlet.
    acceptance = await session.scalar(select(Acceptance).where(Acceptance.batch_id == batch.id))
    if acceptance is None:
        acceptance = Acceptance(
            doc_number=_placeholder(DOC_PREFIXES["acceptance"]),
            batch_id=batch.id,
            supplier_id=batch.supplier_id,
            acceptance_date=batch.arrival_datetime,
            lab_results=lab_results,
            norms_id=batch.norms_id,
            grade=batch.grade,
            physical_weight_kg=result["physical_weight_kg"],
            credited_weight_kg=result["credited_weight_kg"],
            fat_kg=result["fat_kg"],
            protein_kg=result["protein_kg"],
            price_per_kg=result["price_per_kg"],
            base_amount=result["base_amount"],
            surcharges={k: float(v) for k, v in result["surcharges"].items()},
            calculation_details=calc.calculation_json(result),
            total_amount=result["total_amount"],
            created_by=user.id if user else None,
        )
        session.add(acceptance)
        await session.flush()
        assign_doc_number(acceptance, DOC_PREFIXES["acceptance"], batch.arrival_datetime.astimezone(settings.tz).year)
        receipt = Receipt(
            number=_placeholder(DOC_PREFIXES["receipt"]),
            receipt_date=batch.arrival_datetime.astimezone(settings.tz).date(),
            batch_id=batch.id,
            supplier_id=batch.supplier_id,
            acceptance_id=acceptance.id,
            amount=result["total_amount"],
        )
        session.add(receipt)
        await session.flush()
        assign_doc_number(receipt, DOC_PREFIXES["receipt"], receipt.receipt_date.year)
        await write_audit(session, user=user, action="acceptance.create", entity_type="acceptances", entity_id=acceptance.id,
                          new_value=calc.calculation_json(result), ip_address=ip)
    else:
        old = snapshot(acceptance)
        acceptance.lab_results = lab_results
        acceptance.norms_id = batch.norms_id
        acceptance.grade = batch.grade
        acceptance.physical_weight_kg = result["physical_weight_kg"]
        acceptance.credited_weight_kg = result["credited_weight_kg"]
        acceptance.fat_kg = result["fat_kg"]
        acceptance.protein_kg = result["protein_kg"]
        acceptance.price_per_kg = result["price_per_kg"]
        acceptance.base_amount = result["base_amount"]
        acceptance.surcharges = {k: float(v) for k, v in result["surcharges"].items()}
        acceptance.calculation_details = calc.calculation_json(result)
        subtotal = result["total_amount"] + (acceptance.manual_adjustment or Decimal(0))
        acceptance.total_amount = calc.q2(subtotal)
        await session.flush()
        batch.acceptance = acceptance
        if acceptance.receipt:
            acceptance.receipt.amount = acceptance.total_amount
        new = snapshot(acceptance)
        await write_audit(session, user=user, action="acceptance.recalculate", entity_type="acceptances", entity_id=acceptance.id,
                          old_value=old, new_value=new, ip_address=ip)
    await session.flush()
    batch.acceptance = acceptance
    return acceptance


async def void_acceptance(session: AsyncSession, batch: RawBatch, user: User | None, ip: str | None) -> None:
    """Аннулирует акт приёмки и квитанцию при возврате партии (значения сохраняются в аудите)."""
    from app.audit import write_audit

    acceptance = await session.scalar(select(Acceptance).where(Acceptance.batch_id == batch.id))
    if acceptance is None:
        return
    await write_audit(session, user=user, action="acceptance.void", entity_type="acceptances", entity_id=acceptance.id,
                      old_value=snapshot(acceptance), ip_address=ip)
    if acceptance.receipt:
        await session.delete(acceptance.receipt)
    await session.delete(acceptance)
    batch.credited_weight_kg = batch.fat_kg = batch.protein_kg = None
    await session.flush()
    session.expire(batch, ["acceptance"])


def calc_json(value):
    return fnum(value)


# ---------- Партии ----------
async def create_batch(session: AsyncSession, data, user: User, ip: str | None = None) -> RawBatch:
    from app.audit import write_audit

    supplier = await session.get(Supplier, data.supplier_id)
    if supplier is None:
        raise HTTPException(status_code=404, detail="Поставщик не найден")
    if not supplier.is_active:
        raise HTTPException(status_code=409, detail="Поставщик архивирован")
    batch = RawBatch(
        supplier_id=data.supplier_id,
        batch_no=data.batch_no.strip(),
        external_id=data.external_id,
        arrival_datetime=data.arrival_datetime,
        machine_number=data.machine_number.strip(),
        driver_name=data.driver_name,
        declared_weight_kg=data.declared_weight_kg,
        physical_weight_kg=data.physical_weight_kg,
        weight_source=data.weight_source,
        is_population_milk=data.is_population_milk,
        is_cooled=data.is_cooled,
        is_delivered=data.is_delivered,
        note=data.note,
        status=BatchStatus.lab_control if data.physical_weight_kg is not None else BatchStatus.registered,
        created_by=user.id,
    )
    session.add(batch)
    try:
        await session.flush()
    except Exception as exc:  # IntegrityError → 409
        await session.rollback()
        raise HTTPException(status_code=409, detail="Партия с такими реквизитами (поставщик, номер, машина, время) уже зарегистрирована") from exc
    await write_audit(session, user=user, action="batch.create", entity_type="raw_batches", entity_id=batch.id, new_value=snapshot(batch), ip_address=ip)
    if data.quality:
        await apply_quality(session, batch, QualityIn(**data.quality), user, ip)
    elif data.physical_weight_kg is not None:
        await session.refresh(batch)
    return batch


async def update_batch(session: AsyncSession, batch: RawBatch, data, user: User, ip: str | None = None) -> RawBatch:
    from app.audit import write_audit

    old = snapshot(batch)
    changed = data.model_dump(exclude_unset=True, exclude_none=False)
    for key, value in changed.items():
        if key == "status" and value is not None:
            batch.status = value
        elif value is not None:
            setattr(batch, key, value)
    await session.flush()
    await write_audit(session, user=user, action="batch.update", entity_type="raw_batches", entity_id=batch.id, old_value=old,
                      new_value=snapshot(batch), ip_address=ip)
    recalculated_keys = {"physical_weight_kg", "declared_weight_kg", "is_population_milk", "is_cooled", "is_delivered"}
    if recalculated_keys & changed.keys():
        await update_batch_state(session, batch, user, ip)
    return batch


async def apply_quality(session: AsyncSession, batch: RawBatch, data: QualityIn, user: User, ip: str | None = None) -> dict[str, Any]:
    """Записывает показатели, пересчитывает сорт (если не ручной) и статус/акт приёмки."""
    from app.audit import write_audit

    norms = await get_active_norms(session, data.norms_id)
    now = datetime.now(timezone.utc)
    old_values = {f: getattr(batch, f) for f in QUALITY_FIELDS}
    new_values: dict[str, Any] = {}
    for field in QUALITY_FIELDS:
        value = getattr(data, field)
        if value is None:
            continue
        setattr(batch, field, value)
        new_values[field] = value
        session.add(
            QualityIndicator(
                batch_id=batch.id,
                name=field,
                value=value if field != "organoleptic" else None,
                text_value=str(value) if field == "organoleptic" else None,
                unit=QUALITY_UNITS.get(field),
                recorded_at=now,
                recorded_by=user.id,
                source=data.source,
            )
        )
    batch.quality_recorded_at = now
    batch.norms_id = norms.id
    await write_audit(session, user=user, action="batch.quality", entity_type="raw_batches", entity_id=batch.id,
                      old_value=old_values, new_value=new_values, ip_address=ip)

    old_grade = batch.grade
    if not batch.grade_manual:
        values = {f: getattr(batch, f) for f in QUALITY_FIELDS}
        verdict = determine_grade(values, norms.norms)
        batch.grade = verdict["grade"]
        if old_grade != batch.grade:
            await write_audit(session, user=user, action="batch.grade", entity_type="raw_batches", entity_id=batch.id,
                              old_value={"grade": old_grade, "manual": False}, new_value={"grade": batch.grade, "manual": False, "reason": verdict["reason"]},
                              ip_address=ip)
    else:
        verdict = {"grade": batch.grade, "reason": f"Сорт установлен вручную: {batch.grade_override_reason or ''}", "missing": [], "violations": [], "checks": {}}
    await update_batch_state(session, batch, user, ip)
    await session.flush()
    result = calc.calculate(batch, batch.supplier, batch.grade)
    acceptance = batch.acceptance
    return {
        "batch_id": batch.id,
        "grade": batch.grade,
        "grade_manual": batch.grade_manual,
        "grade_reason": verdict["reason"],
        "missing": verdict["missing"],
        "violations": verdict["violations"],
        "checks": verdict["checks"],
        "status": batch.status,
        "credited_weight_kg": result["credited_weight_kg"] if batch.status != BatchStatus.returned else None,
        "fat_kg": result["fat_kg"] if batch.status != BatchStatus.returned else None,
        "protein_kg": result["protein_kg"] if batch.status != BatchStatus.returned else None,
        "price_per_kg": result["price_per_kg"] if batch.status != BatchStatus.returned else None,
        "surcharges": result["surcharges"] if batch.status != BatchStatus.returned else None,
        "total_amount": result["total_amount"] if batch.status != BatchStatus.returned else None,
        "acceptance_id": acceptance.id if acceptance else None,
    }


async def set_grade_manual(session: AsyncSession, batch: RawBatch, data: GradeCorrectionIn, user: User, ip: str | None = None) -> dict[str, Any]:
    from app.audit import write_audit

    old = {"grade": batch.grade, "manual": batch.grade_manual, "reason": batch.grade_override_reason}
    batch.grade = data.grade
    batch.grade_manual = True
    batch.grade_override_reason = data.reason
    await write_audit(session, user=user, action="batch.grade_manual", entity_type="raw_batches", entity_id=batch.id, old_value=old,
                      new_value={"grade": data.grade, "manual": True, "reason": data.reason}, ip_address=ip)
    await update_batch_state(session, batch, user, ip)
    await session.flush()
    result = calc.calculate(batch, batch.supplier, batch.grade)
    acceptance = batch.acceptance
    return {
        "batch_id": batch.id, "grade": batch.grade, "grade_manual": True, "grade_reason": data.reason,
        "missing": [], "violations": [], "checks": {}, "status": batch.status,
        "credited_weight_kg": result["credited_weight_kg"], "fat_kg": result["fat_kg"], "protein_kg": result["protein_kg"],
        "price_per_kg": result["price_per_kg"], "surcharges": result["surcharges"],
        "total_amount": result["total_amount"] if acceptance else None,
        "acceptance_id": acceptance.id if acceptance else None,
    }


async def import_weights(session: AsyncSession, data: BatchWeightsImport, user: User | None, ip: str | None = None) -> list[dict[str, Any]]:
    """Импорт весов со счётчиков: сопоставление по номеру машины с открытой партией."""
    from app.audit import write_audit

    results = []
    for item in data.weights:
        batch = None
        if item.batch_id:
            batch = await session.get(RawBatch, item.batch_id)
        else:
            batch = await session.scalar(
                select(RawBatch)
                .where(
                    RawBatch.machine_number == item.machine_number.strip(),
                    RawBatch.physical_weight_kg.is_(None),
                    RawBatch.status.in_([BatchStatus.registered, BatchStatus.lab_control]),
                )
                .order_by(RawBatch.arrival_datetime.desc())
                .limit(1)
            )
        if batch is None:
            results.append({"machine_number": item.machine_number, "status": "not_found"})
            continue
        old = batch.physical_weight_kg
        batch.physical_weight_kg = item.weight_kg
        batch.weight_source = "counter"
        await write_audit(session, user=user, action="batch.weight_counter", entity_type="raw_batches", entity_id=batch.id,
                          old_value={"physical_weight_kg": old}, new_value={"physical_weight_kg": item.weight_kg}, ip_address=ip)
        await update_batch_state(session, batch, user, ip)
        results.append({"machine_number": item.machine_number, "batch_id": batch.id, "status": "updated", "batch_status": batch.status})
    await session.flush()
    return results


async def recalculate(session: AsyncSession, batch: RawBatch, user: User, ip: str | None = None) -> Acceptance | None:
    await update_batch_state(session, batch, user, ip)
    await session.flush()
    await session.refresh(batch, attribute_names=["acceptance"])
    return batch.acceptance


# ---------- Взаиморасчёты ----------
async def supplier_balances(session: AsyncSession, supplier_id: int | None = None, period: str | None = None) -> list[dict[str, Any]]:
    """Начислено (акты приёмки), оплачено (платежи), долг — по каждому поставщику."""
    accrued_stmt = (
        select(Acceptance.supplier_id, func.sum(Acceptance.total_amount).label("accrued"))
        .join(RawBatch, RawBatch.id == Acceptance.batch_id)
        .group_by(Acceptance.supplier_id)
    )
    if period:
        from app.db import period_equals

        accrued_stmt = accrued_stmt.where(period_equals(Acceptance.acceptance_date, period))
    if supplier_id:
        accrued_stmt = accrued_stmt.where(Acceptance.supplier_id == supplier_id)
    accrued = {r[0]: r[1] for r in (await session.execute(accrued_stmt)).all()}

    paid_stmt = select(Settlement.supplier_id, func.sum(Settlement.paid_amount).label("paid")).group_by(Settlement.supplier_id)
    if period:
        paid_stmt = paid_stmt.where(Settlement.period == period)
    if supplier_id:
        paid_stmt = paid_stmt.where(Settlement.supplier_id == supplier_id)
    paid = {r[0]: r[1] for r in (await session.execute(paid_stmt)).all()}

    suppliers = await session.execute(select(Supplier.id, Supplier.name).where(Supplier.is_active.is_(True) if supplier_id is None else Supplier.id == supplier_id))
    rows = []
    for sid, name in suppliers.all():
        a = accrued.get(sid) or Decimal(0)
        p = paid.get(sid) or Decimal(0)
        rows.append({"supplier_id": sid, "supplier_name": name, "accrued_amount": a, "paid_amount": p, "debt_amount": a - p})
    return rows


async def settle_upsert(session: AsyncSession, data, user: User, ip: str | None = None) -> Settlement:
    from app.audit import write_audit

    if await session.get(Supplier, data.supplier_id) is None:
        raise HTTPException(status_code=404, detail="Поставщик не найден")
    debt = data.accrued_amount - data.paid_amount
    st = Settlement(
        supplier_id=data.supplier_id, period=data.period, payment_date=data.payment_date, doc_number=data.doc_number,
        accrued_amount=data.accrued_amount, paid_amount=data.paid_amount, debt_amount=debt, note=data.note, created_by=user.id,
    )
    session.add(st)
    try:
        await session.flush()
    except Exception as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail="Запись взаиморасчёта с таким документом за период уже существует") from exc
    await write_audit(session, user=user, action="settlement.create", entity_type="settlements", entity_id=st.id, new_value=snapshot(st), ip_address=ip)
    return st


async def product_batch_create(session: AsyncSession, data, user: User, ip: str | None = None) -> ProductBatch:
    from app.audit import write_audit

    pb = ProductBatch(
        batch_number=data.batch_number, product_name=data.product_name, production_date=data.production_date,
        line=data.line, quantity_kg=data.quantity_kg, external_id=data.external_id, extra=data.extra,
    )
    session.add(pb)
    try:
        await session.flush()
    except Exception as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail="Партия продукции с таким номером уже существует") from exc
    for raw_id in data.raw_batch_ids:
        rb = await session.get(RawBatch, raw_id)
        if rb is None:
            raise HTTPException(status_code=404, detail=f"Сырьевая партия {raw_id} не найдена")
        session.add(RawBatchProductBatch(raw_batch_id=raw_id, product_batch_id=pb.id))
    await write_audit(session, user=user, action="product_batch.create", entity_type="products_batches", entity_id=pb.id, new_value=snapshot(pb), ip_address=ip)
    await session.flush()
    return pb


async def traceability(session: AsyncSession, raw_batch_id: int) -> dict[str, Any]:
    """Прослеживаемость: сырьевая партия → партии продукции."""
    from app.schemas.common import to_jsonable

    batch = await get_batch(session, raw_batch_id)
    links = (await session.execute(select(RawBatchProductBatch.product_batch_id).where(RawBatchProductBatch.raw_batch_id == raw_batch_id))).scalars().all()
    products = (await session.execute(select(ProductBatch).where(ProductBatch.id.in_(links)))).scalars().all() if links else []
    return {
        "raw_batch": {
            "id": batch.id,
            "batch_no": batch.batch_no,
            "supplier": batch.supplier.name,
            # Даты — ISO-строки: ответ отдаётся напрямую в JSON.
            "arrival_datetime": batch.arrival_datetime.isoformat() if batch.arrival_datetime else None,
            "grade": batch.grade,
            "physical_weight_kg": fnum(batch.physical_weight_kg),
            "credited_weight_kg": fnum(batch.credited_weight_kg),
        },
        "product_batches": [
            {
                "id": p.id,
                "batch_number": p.batch_number,
                "product_name": p.product_name,
                "production_date": p.production_date.isoformat() if p.production_date else None,
                "quantity_kg": fnum(p.quantity_kg),
            }
            for p in products
        ],
    }


async def product_traceability(session: AsyncSession, product_batch_id: int) -> dict[str, Any]:
    """Прослеживаемость: партия продукции → использованные партии сырья."""
    pb = await session.get(ProductBatch, product_batch_id)
    if pb is None:
        raise HTTPException(status_code=404, detail="Партия продукции не найдена")
    links = (await session.execute(
        select(RawBatchProductBatch.raw_batch_id).where(RawBatchProductBatch.product_batch_id == product_batch_id)
    )).scalars().all()
    batches = list((await session.scalars(select(RawBatch).where(RawBatch.id.in_(links)))).all()) if links else []
    return {
        "product_batch": {
            "id": pb.id,
            "batch_number": pb.batch_number,
            "product_name": pb.product_name,
            "production_date": pb.production_date.isoformat() if pb.production_date else None,
            "quantity_kg": fnum(pb.quantity_kg),
        },
        "raw_batches": [
            {
                "id": b.id,
                "batch_no": b.batch_no,
                "supplier": b.supplier.name if b.supplier else None,
                "arrival_datetime": b.arrival_datetime.isoformat() if b.arrival_datetime else None,
                "grade": b.grade,
                "physical_weight_kg": fnum(b.physical_weight_kg),
                "credited_weight_kg": fnum(b.credited_weight_kg),
                "fat_percent": fnum(b.fat_percent),
                "protein_percent": fnum(b.protein_percent),
                "status": b.status,
            }
            for b in batches
        ],
    }


async def supplier_raw_history(session: AsyncSession, supplier_id: int, limit: int = 50) -> list[RawBatch]:
    return list((await session.scalars(select(RawBatch).where(RawBatch.supplier_id == supplier_id).order_by(RawBatch.arrival_datetime.desc()).limit(limit))).all())


__all__ = [
    "WEIGHT_DISCREPANCY_TOLERANCE_PCT",
    "get_batch",
    "get_active_norms",
    "weight_discrepancy",
    "ensure_discrepancy",
    "update_batch_state",
    "ensure_acceptance",
    "void_acceptance",
    "create_batch",
    "update_batch",
    "apply_quality",
    "set_grade_manual",
    "import_weights",
    "recalculate",
    "supplier_balances",
    "settle_upsert",
    "product_batch_create",
    "traceability",
    "product_traceability",
    "supplier_raw_history",
]
