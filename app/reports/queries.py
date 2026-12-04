"""Сборка данных отчётов (реестр приёмок, качество, взаиморасчёты, сводка, акты расхождений, прослеживаемость)."""
from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.config import settings
from app.models import Acceptance, DiscrepancyAct, RawBatch, Settlement, Supplier
from app.models.enums import DISCREPANCY_KIND_LABELS, STATUS_LABELS, DiscrepancyKind
from app.models.production import ProductBatch, RawBatchProductBatch
from app.reports.render import Column, ReportData, period_text

ACCEPTED = ("accepted", "accepted_with_discrepancy")


def _period_bounds(filters) -> tuple[datetime | None, datetime | None]:
    start = datetime.combine(filters.date_from, time.min, tzinfo=settings.tz) if filters.date_from else None
    end = datetime.combine(filters.date_to, time.max, tzinfo=settings.tz) if filters.date_to else None
    return start, end


def _batch_conditions(filters) -> list[Any]:
    """Условия периода/поставщика/сорта/района для запросов по партиям."""
    start, end = _period_bounds(filters)
    conds: list[Any] = []
    if start is not None:
        conds.append(RawBatch.arrival_datetime >= start)
    if end is not None:
        conds.append(RawBatch.arrival_datetime <= end)
    if filters.supplier_id is not None:
        conds.append(RawBatch.supplier_id == filters.supplier_id)
    if filters.grade:
        conds.append(RawBatch.grade == filters.grade)
    return conds


def _kind_label(kind: str) -> str:
    try:
        return DISCREPANCY_KIND_LABELS[DiscrepancyKind(kind)]
    except ValueError:
        return kind


def _sum_surcharges(surcharges: dict[str, Any] | None) -> Decimal:
    if not surcharges:
        return Decimal(0)
    return sum((Decimal(str(v)) for v in surcharges.values() if v is not None), Decimal(0))


# ---------- 1. Реестр приёмок ----------
async def acceptance_register(session: AsyncSession, filters) -> ReportData:
    stmt = (
        select(RawBatch)
        .join(Supplier, Supplier.id == RawBatch.supplier_id)
        .options(joinedload(RawBatch.supplier), selectinload(RawBatch.acceptance))
        .where(*_batch_conditions(filters))
    )
    if filters.region:
        stmt = stmt.where(Supplier.region == filters.region)
    batches = (await session.scalars(stmt.order_by(RawBatch.arrival_datetime, RawBatch.id))).unique().all()

    rows: list[dict[str, Any]] = []
    totals: dict[str, Decimal] = {k: Decimal(0) for k in ("declared", "physical", "credited", "fat_kg", "protein_kg", "base_amount", "surcharges", "manual_adjustment", "total")}
    for b in batches:
        a = b.acceptance
        surcharges = _sum_surcharges(a.surcharges if a else None)
        rows.append({
            "n": len(rows) + 1,
            "doc_number": a.doc_number if a else "—",
            "date": b.arrival_datetime,
            "supplier": b.supplier.name,
            "unp": b.supplier.unp,
            "region": b.supplier.region,
            "batch_no": b.batch_no,
            "machine_number": b.machine_number,
            "driver_name": b.driver_name or "",
            "declared": b.declared_weight_kg,
            "physical": b.physical_weight_kg,
            "fat": b.fat_percent,
            "protein": b.protein_percent,
            "grade": b.grade or "—",
            "credited": a.credited_weight_kg if a else None,
            "fat_kg": a.fat_kg if a else None,
            "protein_kg": a.protein_kg if a else None,
            "price": a.price_per_kg if a else None,
            "surcharges": surcharges if a else None,
            "base_amount": a.base_amount if a else None,
            "manual_adjustment": a.manual_adjustment if a else None,
            "total": a.total_amount if a else None,
            "status": STATUS_LABELS.get(b.status, b.status),
        })
        for key, value in (("declared", b.declared_weight_kg), ("physical", b.physical_weight_kg), ("credited", a.credited_weight_kg if a else None),
                          ("fat_kg", a.fat_kg if a else None), ("protein_kg", a.protein_kg if a else None), ("base_amount", a.base_amount if a else None),
                          ("manual_adjustment", a.manual_adjustment if a else None), ("total", a.total_amount if a else None)):
            if value is not None:
                totals[key] += Decimal(str(value))
        if a:
            totals["surcharges"] += surcharges
    return ReportData(
        key="acceptances",
        title="Реестр приёмок молочного сырья",
        period=period_text(filters),
        columns=[
            Column("n", "№", "int"), Column("doc_number", "№ акта"), Column("date", "Дата, время", "datetime"),
            Column("supplier", "Поставщик"), Column("unp", "УНП"), Column("region", "Район"), Column("batch_no", "№ ТТН/партии"),
            Column("machine_number", "Машина"), Column("driver_name", "Водитель"),
            Column("declared", "Вес по ТТН, кг", "weight"), Column("physical", "Факт. вес, кг", "weight"),
            Column("fat", "Жир, %", "percent"), Column("protein", "Белок, %", "percent"), Column("grade", "Сорт"),
            Column("credited", "Зачётный вес, кг", "weight"), Column("fat_kg", "Жир, кг", "weight"), Column("protein_kg", "Белок, кг", "weight"),
            Column("price", "Цена, руб/кг", "price"), Column("surcharges", "Надбавки, руб", "money"), Column("base_amount", "Сумма, руб", "money"),
            Column("manual_adjustment", "Корректировка, руб", "money"), Column("total", "Итого, руб", "money"), Column("status", "Статус"),
        ],
        rows=rows,
        totals={"label": f"Итого ({len(rows)} партий)", **totals},
    )


# ---------- 2. Отчёт по качеству ----------
async def quality_report(session: AsyncSession, filters) -> ReportData:
    stmt = (
        select(RawBatch)
        .join(Supplier, Supplier.id == RawBatch.supplier_id)
        .options(joinedload(RawBatch.supplier), joinedload(RawBatch.norms))
        .where(RawBatch.quality_recorded_at.is_not(None), *_batch_conditions(filters))
    )
    if filters.region:
        stmt = stmt.where(Supplier.region == filters.region)
    batches = (await session.scalars(stmt.order_by(RawBatch.arrival_datetime, RawBatch.id))).unique().all()
    rows = [{
        "n": i + 1,
        "date": b.arrival_datetime,
        "supplier": b.supplier.name,
        "batch_no": b.batch_no,
        "machine_number": b.machine_number,
        "fat": b.fat_percent,
        "protein": b.protein_percent,
        "density": b.density,
        "acidity": b.acidity,
        "temperature": b.temperature,
        "purity_group": b.purity_group,
        "somatic_cells": b.somatic_cells,
        "kmafanm": b.kmafanm,
        "organoleptic": b.organoleptic,
        "grade": b.grade or "—",
        "grade_manual": "вручную" if b.grade_manual else "",
        "norms": b.norms.name if b.norms is not None else "",
        "quality_recorded_at": b.quality_recorded_at,
    } for i, b in enumerate(batches)]

    def avg(field: str) -> Decimal | None:
        values = [Decimal(str(getattr(b, field))) for b in batches if getattr(b, field) is not None]
        return (sum(values) / len(values)).quantize(Decimal("0.01")) if values else None

    return ReportData(
        key="quality",
        title="Отчёт по качеству принятого молока",
        period=period_text(filters),
        columns=[
            Column("n", "№", "int"), Column("date", "Дата, время", "datetime"), Column("supplier", "Поставщик"), Column("batch_no", "№ ТТН/партии"),
            Column("machine_number", "Машина"), Column("fat", "Жир, %", "percent"), Column("protein", "Белок, %", "percent"),
            Column("density", "Плотность, кг/м³", "price"), Column("acidity", "Кислотность, °T", "percent"), Column("temperature", "Температура, °C", "percent"),
            Column("purity_group", "Группа чистоты", "int"), Column("somatic_cells", "Сомат. клетки, тыс./см³", "int"),
            Column("kmafanm", "КМАФАнМ, КОЕ/см³", "int"), Column("organoleptic", "Органолептика"), Column("grade", "Сорт"),
            Column("grade_manual", "Сорт вручную"), Column("norms", "Нормы"), Column("quality_recorded_at", "Время анализа", "datetime"),
        ],
        rows=rows,
        totals={"label": f"Среднее / всего ({len(rows)} партий)", "fat": avg("fat_percent"), "protein": avg("protein_percent"),
                "density": avg("density"), "acidity": avg("acidity"), "temperature": avg("temperature")},
        orientation="landscape",
    )


# ---------- 3. Взаиморасчёты ----------
async def settlements_report(session: AsyncSession, filters) -> ReportData:
    """Начислено по актам приёмки, оплачено по платёжным документам, долг — по каждому поставщику."""
    accrued_stmt = (
        select(Acceptance.supplier_id, func.sum(Acceptance.total_amount))
        .join(RawBatch, RawBatch.id == Acceptance.batch_id)
        .group_by(Acceptance.supplier_id)
    )
    if filters.period:
        from app.db import period_equals

        accrued_stmt = accrued_stmt.where(period_equals(Acceptance.acceptance_date, filters.period))
    if filters.date_from:
        accrued_stmt = accrued_stmt.where(Acceptance.acceptance_date.date() >= filters.date_from)
    if filters.date_to:
        accrued_stmt = accrued_stmt.where(Acceptance.acceptance_date.date() <= filters.date_to)
    paid_stmt = select(Settlement.supplier_id, func.sum(Settlement.paid_amount), func.max(Settlement.payment_date)).group_by(Settlement.supplier_id)
    if filters.period:
        paid_stmt = paid_stmt.where(Settlement.period == filters.period)
    if filters.date_from:
        paid_stmt = paid_stmt.where(Settlement.payment_date >= filters.date_from)
    if filters.date_to:
        paid_stmt = paid_stmt.where(Settlement.payment_date <= filters.date_to)
    supplier_stmt = select(Supplier).order_by(Supplier.name)
    if filters.supplier_id is not None:
        supplier_stmt = supplier_stmt.where(Supplier.id == filters.supplier_id)
        accrued_stmt = accrued_stmt.where(Acceptance.supplier_id == filters.supplier_id)
        paid_stmt = paid_stmt.where(Settlement.supplier_id == filters.supplier_id)
    if filters.region:
        supplier_stmt = supplier_stmt.where(Supplier.region == filters.region)
    accrued = {r[0]: r[1] for r in (await session.execute(accrued_stmt)).all()}
    paid = {r[0]: (r[1], r[2]) for r in (await session.execute(paid_stmt)).all()}
    rows: list[dict[str, Any]] = []
    totals = {"accrued": Decimal(0), "paid": Decimal(0), "debt": Decimal(0)}
    for s in (await session.scalars(supplier_stmt)).all():
        a = accrued.get(s.id) or Decimal(0)
        p = paid.get(s.id, (Decimal(0), None))
        if filters.supplier_id is None and a == 0 and p[0] == 0:
            continue
        debt = a - p[0]
        rows.append({
            "n": len(rows) + 1, "supplier": s.name, "unp": s.unp, "region": s.region, "contract": f"№ {s.contract_number} от {s.contract_date.strftime('%d.%m.%Y')}" if s.contract_number else "",
            "accrued": a, "paid": p[0], "debt": debt, "last_payment": p[1],
        })
        totals["accrued"] += a
        totals["paid"] += p[0]
        totals["debt"] += debt
    return ReportData(
        key="settlements",
        title="Взаиморасчёты с поставщиками сырья",
        period=period_text(filters) or "Период: все время",
        orientation="portrait",
        columns=[
            Column("n", "№", "int"), Column("supplier", "Поставщик"), Column("unp", "УНП"), Column("region", "Район"), Column("contract", "Договор"),
            Column("accrued", "Начислено, руб", "money"), Column("paid", "Оплачено, руб", "money"), Column("debt", "Задолженность, руб", "money"),
            Column("last_payment", "Последний платёж", "date"),
        ],
        rows=rows,
        totals={"label": f"Итого ({len(rows)} поставщиков)", **totals},
        meta={"debt_total": totals["debt"], "advance_total": sum((-r["debt"] for r in rows if r["debt"] < 0), Decimal(0))},
    )


# ---------- 4. Сводка приёмок ----------
async def summary_report(session: AsyncSession, filters) -> ReportData:
    """Группировка принятых партий: поставщик × сорт."""
    stmt = (
        select(
            RawBatch.supplier_id, Supplier.name, Supplier.region, RawBatch.grade,
            func.count(RawBatch.id).label("batches"),
            func.sum(RawBatch.physical_weight_kg).label("physical"),
            func.coalesce(func.sum(Acceptance.credited_weight_kg), 0).label("credited"),
            func.coalesce(func.sum(Acceptance.fat_kg), 0).label("fat_kg"),
            func.coalesce(func.sum(Acceptance.protein_kg), 0).label("protein_kg"),
            func.avg(RawBatch.fat_percent).label("avg_fat"),
            func.avg(RawBatch.protein_percent).label("avg_protein"),
            func.coalesce(func.sum(Acceptance.total_amount), 0).label("amount"),
        )
        .join(Supplier, Supplier.id == RawBatch.supplier_id)
        .outerjoin(Acceptance, Acceptance.batch_id == RawBatch.id)
        .where(RawBatch.status.in_(ACCEPTED), *_batch_conditions(filters))
    )
    if filters.region:
        stmt = stmt.where(Supplier.region == filters.region)
    stmt = stmt.group_by(RawBatch.supplier_id, Supplier.name, Supplier.region, RawBatch.grade).order_by(Supplier.name, RawBatch.grade)
    rows = []
    totals = {"batches": 0, "physical": Decimal(0), "credited": Decimal(0), "fat_kg": Decimal(0), "protein_kg": Decimal(0), "amount": Decimal(0)}
    for supplier_id, name, region, grade, batches, physical, credited, fat_kg, protein_kg, avg_fat, avg_protein, amount in (await session.execute(stmt)).all():
        rows.append({
            "supplier": name, "region": region, "grade": grade or "—", "batches": int(batches),
            "physical": physical, "credited": credited, "fat_kg": fat_kg, "protein_kg": protein_kg,
            "avg_fat": Decimal(str(avg_fat)).quantize(Decimal("0.01")) if avg_fat is not None else None,
            "avg_protein": Decimal(str(avg_protein)).quantize(Decimal("0.01")) if avg_protein is not None else None,
            "amount": amount,
        })
        totals["batches"] += int(batches)
        for key, value in (("physical", physical), ("credited", credited), ("fat_kg", fat_kg), ("protein_kg", protein_kg), ("amount", amount)):
            if value is not None:
                totals[key] += Decimal(str(value))
    return ReportData(
        key="summary",
        title="Сводка приёмок по поставщикам и сортам",
        period=period_text(filters),
        orientation="portrait",
        columns=[
            Column("supplier", "Поставщик"), Column("region", "Район"), Column("grade", "Сорт"), Column("batches", "Партий", "int"),
            Column("physical", "Факт. вес, кг", "weight"), Column("credited", "Зачётный вес, кг", "weight"), Column("fat_kg", "Жир, кг", "weight"),
            Column("protein_kg", "Белок, кг", "weight"), Column("avg_fat", "Сред. жир, %", "percent"), Column("avg_protein", "Сред. белок, %", "percent"),
            Column("amount", "Сумма, руб", "money"),
        ],
        rows=rows,
        totals={"label": "Итого", **totals},
    )


# ---------- 5. Акты расхождений ----------
async def discrepancies_report(session: AsyncSession, filters) -> ReportData:
    stmt = (
        select(DiscrepancyAct)
        .join(RawBatch, RawBatch.id == DiscrepancyAct.batch_id)
        .join(Supplier, Supplier.id == RawBatch.supplier_id)
        .options(joinedload(DiscrepancyAct.batch).joinedload(RawBatch.supplier))
    )
    start, end = _period_bounds(filters)
    if start is not None:
        stmt = stmt.where(DiscrepancyAct.created_at >= start)
    if end is not None:
        stmt = stmt.where(DiscrepancyAct.created_at <= end)
    if filters.supplier_id is not None:
        stmt = stmt.where(RawBatch.supplier_id == filters.supplier_id)
    if filters.region:
        stmt = stmt.where(Supplier.region == filters.region)
    if filters.grade:
        stmt = stmt.where(RawBatch.grade == filters.grade)
    acts = (await session.scalars(stmt.order_by(DiscrepancyAct.created_at, DiscrepancyAct.id))).unique().all()
    rows = [{
        "n": i + 1, "act_number": a.act_number, "created_at": a.created_at, "kind": _kind_label(a.kind),
        "batch_no": a.batch.batch_no, "supplier": a.batch.supplier.name, "reason": a.reason,
        "declared_value": a.declared_value, "actual_value": a.actual_value, "decision": a.decision or "",
        "status": "закрыт" if a.status == "resolved" else "открыт", "resolved_at": a.resolved_at,
    } for i, a in enumerate(acts)]
    return ReportData(
        key="discrepancies",
        title="Акты расхождений",
        period=period_text(filters),
        columns=[
            Column("n", "№", "int"), Column("act_number", "№ акта"), Column("created_at", "Дата составления", "datetime"), Column("kind", "Вид"),
            Column("batch_no", "№ партии"), Column("supplier", "Поставщик"), Column("reason", "Причина"), Column("declared_value", "Заявлено"),
            Column("actual_value", "Фактически"), Column("decision", "Решение"), Column("status", "Статус"), Column("resolved_at", "Закрыт", "datetime"),
        ],
        rows=rows,
        totals={"label": f"Всего актов: {len(rows)}, открытых: {sum(1 for a in acts if a.status == 'open')}"},
    )


# ---------- 6. Прослеживаемость ----------
async def traceability_report(session: AsyncSession, filters) -> ReportData:
    """Связи «партия сырья → партия продукции»."""
    stmt = (
        select(RawBatchProductBatch)
        .join(ProductBatch, ProductBatch.id == RawBatchProductBatch.product_batch_id)
        .join(RawBatch, RawBatch.id == RawBatchProductBatch.raw_batch_id)
        .join(Supplier, Supplier.id == RawBatch.supplier_id)
        .options(joinedload(RawBatchProductBatch.product_batch), joinedload(RawBatchProductBatch.raw_batch).joinedload(RawBatch.supplier))
    )
    start, end = _period_bounds(filters)
    if start is not None:
        stmt = stmt.where(RawBatch.arrival_datetime >= start)
    if end is not None:
        stmt = stmt.where(RawBatch.arrival_datetime <= end)
    if filters.supplier_id is not None:
        stmt = stmt.where(RawBatch.supplier_id == filters.supplier_id)
    if filters.grade:
        stmt = stmt.where(RawBatch.grade == filters.grade)
    if filters.region:
        stmt = stmt.where(Supplier.region == filters.region)
    links = (await session.scalars(stmt.order_by(ProductBatch.production_date, ProductBatch.id, RawBatch.id))).unique().all()
    rows = [{
        "product_batch": l.product_batch.batch_number, "product_name": l.product_batch.product_name, "production_date": l.product_batch.production_date,
        "line": l.product_batch.line or "", "product_quantity": l.product_batch.quantity_kg,
        "raw_batch_id": l.raw_batch.id, "raw_batch_no": l.raw_batch.batch_no, "supplier": l.raw_batch.supplier.name,
        "arrival": l.raw_batch.arrival_datetime, "grade": l.raw_batch.grade or "—", "credited": l.raw_batch.credited_weight_kg, "used": l.quantity_kg,
    } for l in links]
    return ReportData(
        key="traceability",
        title="Прослеживаемость: сырьё → продукция",
        period=period_text(filters),
        columns=[
            Column("product_batch", "Партия продукции"), Column("product_name", "Продукт"), Column("production_date", "Дата выработки", "date"),
            Column("line", "Линия"), Column("product_quantity", "Выработано, кг", "weight"), Column("raw_batch_id", "ID партии сырья", "int"),
            Column("raw_batch_no", "№ партии сырья"), Column("supplier", "Поставщик"), Column("arrival", "Дата приёмки", "datetime"), Column("grade", "Сорт"),
            Column("credited", "Зачётный вес, кг", "weight"), Column("used", "Израсходовано, кг", "weight"),
        ],
        rows=rows,
    )


# ---------- Ветеринарный экспорт ----------
async def vet_rows(session: AsyncSession, filters) -> list[dict[str, Any]]:
    """Принятые партии с результатами лаборатории — для ветеринарного контроля."""
    stmt = (
        select(RawBatch)
        .join(Supplier, Supplier.id == RawBatch.supplier_id)
        .options(joinedload(RawBatch.supplier))
        .where(RawBatch.status.in_(ACCEPTED), RawBatch.quality_recorded_at.is_not(None), *_batch_conditions(filters))
    )
    if filters.region:
        stmt = stmt.where(Supplier.region == filters.region)
    batches = (await session.scalars(stmt.order_by(RawBatch.arrival_datetime))).unique().all()
    rows = []
    for b in batches:
        rows.append({
            "batch_id": b.id, "batch_no": b.batch_no, "arrival_date": b.arrival_datetime.date(), "arrival_time": b.arrival_datetime.astimezone(settings.tz).strftime("%H:%M"),
            "supplier": b.supplier.name, "unp": b.supplier.unp, "region": b.supplier.region, "machine_number": b.machine_number,
            "physical_weight_kg": b.physical_weight_kg, "fat_percent": b.fat_percent, "protein_percent": b.protein_percent, "density": b.density,
            "acidity": b.acidity, "temperature": b.temperature, "purity_group": b.purity_group, "somatic_cells": b.somatic_cells, "kmafanm": b.kmafanm,
            "organoleptic": b.organoleptic, "grade": b.grade, "quality_recorded_at": b.quality_recorded_at,
        })
    return rows


VET_COLUMNS = [
    Column("batch_id", "ID"), Column("batch_no", "Номер партии"), Column("arrival_date", "Дата"), Column("arrival_time", "Время"), Column("supplier", "Поставщик"),
    Column("unp", "УНП"), Column("region", "Район"), Column("machine_number", "Машина"), Column("physical_weight_kg", "Вес, кг", "weight"),
    Column("fat_percent", "Жир, %", "percent"), Column("protein_percent", "Белок, %", "percent"), Column("density", "Плотность"), Column("acidity", "Кислотность"),
    Column("temperature", "Температура"), Column("purity_group", "Группа чистоты"), Column("somatic_cells", "Соматические клетки"), Column("kmafanm", "КМАФАнМ"),
    Column("organoleptic", "Органолептика"), Column("grade", "Сорт"), Column("quality_recorded_at", "Дата анализа", "datetime"),
]


BUILDERS = {
    "acceptances": acceptance_register,
    "quality": quality_report,
    "settlements": settlements_report,
    "summary": summary_report,
    "discrepancies": discrepancies_report,
    "traceability": traceability_report,
}
REPORT_TITLES = {
    "acceptances": "Реестр приёмок",
    "quality": "Отчёт по качеству",
    "settlements": "Взаиморасчёты",
    "summary": "Сводка приёмок",
    "discrepancies": "Акты расхождений",
    "traceability": "Прослеживаемость",
}


async def build_report(session: AsyncSession, key: str, filters) -> ReportData:
    builder = BUILDERS.get(key)
    if builder is None:
        raise KeyError(key)
    return await builder(session, filters)


__all__ = ["build_report", "BUILDERS", "REPORT_TITLES", "vet_rows", "VET_COLUMNS", "ACCEPTED"]
