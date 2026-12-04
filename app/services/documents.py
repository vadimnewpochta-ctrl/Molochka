"""Сервисы документов: акты приёмки (корректировка суммы, подтверждение), акты расхождений, квитанции."""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.audit import diff_values, write_audit
from app.config import settings
from app.models import Acceptance, DiscrepancyAct, Receipt, RawBatch, User
from app.models.enums import BatchStatus
from app.reference_data import DOC_PREFIXES
from app.schemas.batches import AcceptanceAdjustIn, AcceptanceConfirmIn, DiscrepancyCreate, DiscrepancyUpdate
from app.services.batches import _placeholder, assign_doc_number, fnum, recalculate, snapshot

# Статусы партии, при которых акт приёмки считается действующим
ACCEPTED_STATUSES = (BatchStatus.accepted, BatchStatus.accepted_with_discrepancy)


# ---------- Акты приёмки ----------
async def get_acceptance(session: AsyncSession, acceptance_id: int) -> Acceptance:
    acceptance = await session.scalar(
        select(Acceptance).where(Acceptance.id == acceptance_id).options(joinedload(Acceptance.batch), joinedload(Acceptance.supplier))
    )
    if acceptance is None:
        raise HTTPException(status_code=404, detail="Акт приёмки не найден")
    return acceptance


async def find_acceptances(
    session: AsyncSession,
    *,
    supplier_id: int | None = None,
    batch_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    is_confirmed: bool | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[int, list[Acceptance]]:
    """Список актов приёмки с фильтрами; возвращает (всего, страница)."""
    stmt = select(Acceptance).options(joinedload(Acceptance.batch), joinedload(Acceptance.supplier))
    if supplier_id is not None:
        stmt = stmt.where(Acceptance.supplier_id == supplier_id)
    if batch_id is not None:
        stmt = stmt.where(Acceptance.batch_id == batch_id)
    if date_from is not None:
        stmt = stmt.where(Acceptance.acceptance_date >= datetime.combine(date_from, datetime.min.time(), tzinfo=settings.tz))
    if date_to is not None:
        stmt = stmt.where(Acceptance.acceptance_date <= datetime.combine(date_to, datetime.max.time(), tzinfo=settings.tz))
    if is_confirmed is not None:
        stmt = stmt.where(Acceptance.is_confirmed.is_(is_confirmed))
    total = await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    items = list((await session.scalars(stmt.order_by(Acceptance.acceptance_date.desc(), Acceptance.id.desc()).limit(limit).offset(offset))).all())
    return total, items


async def adjust_acceptance(
    session: AsyncSession, acceptance: Acceptance, data: AcceptanceAdjustIn, user: User, ip: str | None = None
) -> Acceptance:
    """Ручная корректировка суммы акта (с указанием причины) с аудитом и пересчётом квитанции."""
    if acceptance.batch.status not in ACCEPTED_STATUSES:
        raise HTTPException(status_code=409, detail="Корректировка возможна только по принятой партии")
    old = {
        "manual_adjustment": fnum(acceptance.manual_adjustment),
        "manual_adjustment_reason": acceptance.manual_adjustment_reason,
        "total_amount": fnum(acceptance.total_amount),
    }
    acceptance.manual_adjustment = data.manual_adjustment
    acceptance.manual_adjustment_reason = data.reason.strip()
    await session.flush()
    acceptance = await recalculate(session, acceptance.batch, user, ip)
    new = {
        "manual_adjustment": fnum(acceptance.manual_adjustment),
        "manual_adjustment_reason": acceptance.manual_adjustment_reason,
        "total_amount": fnum(acceptance.total_amount),
    }
    await write_audit(session, user=user, action="acceptance.adjust", entity_type="acceptances", entity_id=acceptance.id,
                      old_value=old, new_value=new, ip_address=ip)
    return acceptance


async def confirm_acceptance(
    session: AsyncSession, acceptance: Acceptance, data: AcceptanceConfirmIn, user: User, ip: str | None = None
) -> Acceptance:
    """Подтверждение (или снятие подтверждения) акта приёмки. Идемпотентно: повтор не меняет данные."""
    if acceptance.batch.status not in ACCEPTED_STATUSES:
        raise HTTPException(status_code=409, detail="Подтверждение возможно только по принятой партии")
    if acceptance.is_confirmed == data.confirmed:
        return acceptance
    old = {"is_confirmed": acceptance.is_confirmed, "confirmed_at": acceptance.confirmed_at.isoformat() if acceptance.confirmed_at else None}
    acceptance.is_confirmed = data.confirmed
    acceptance.confirmed_by = user.id if data.confirmed else None
    acceptance.confirmed_at = datetime.now(timezone.utc) if data.confirmed else None
    await session.flush()
    new = {"is_confirmed": acceptance.is_confirmed, "confirmed_at": acceptance.confirmed_at.isoformat() if acceptance.confirmed_at else None,
           "confirmed_by": user.login}
    await write_audit(session, user=user, action="acceptance.confirm", entity_type="acceptances", entity_id=acceptance.id,
                      old_value=old, new_value=new, ip_address=ip)
    return acceptance


# ---------- Акты расхождений ----------
async def get_discrepancy(session: AsyncSession, act_id: int) -> DiscrepancyAct:
    act = await session.get(DiscrepancyAct, act_id)
    if act is None:
        raise HTTPException(status_code=404, detail="Акт расхождения не найден")
    return act


async def find_discrepancies(
    session: AsyncSession,
    *,
    status: str | None = None,
    kind: str | None = None,
    batch_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[int, list[DiscrepancyAct]]:
    stmt = select(DiscrepancyAct)
    if status:
        stmt = stmt.where(DiscrepancyAct.status == status)
    if kind:
        stmt = stmt.where(DiscrepancyAct.kind == kind)
    if batch_id is not None:
        stmt = stmt.where(DiscrepancyAct.batch_id == batch_id)
    if date_from is not None:
        stmt = stmt.where(DiscrepancyAct.created_at >= datetime.combine(date_from, datetime.min.time(), tzinfo=settings.tz))
    if date_to is not None:
        stmt = stmt.where(DiscrepancyAct.created_at <= datetime.combine(date_to, datetime.max.time(), tzinfo=settings.tz))
    total = await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    items = list((await session.scalars(stmt.order_by(DiscrepancyAct.created_at.desc(), DiscrepancyAct.id.desc()).limit(limit).offset(offset))).all())
    return total, items


async def create_discrepancy(session: AsyncSession, data: DiscrepancyCreate, user: User, ip: str | None = None) -> DiscrepancyAct:
    """Акт расхождения, оформленный вручную (автоматические создаются при обработке партии)."""
    batch = await session.get(RawBatch, data.batch_id)
    if batch is None:
        raise HTTPException(status_code=404, detail="Партия не найдена")
    act = DiscrepancyAct(
        act_number=_placeholder(DOC_PREFIXES["discrepancy"]),
        batch_id=batch.id,
        kind=data.kind,
        reason=data.reason.strip(),
        declared_value=data.declared_value,
        actual_value=data.actual_value,
        decision=data.decision,
        created_by=user.id,
    )
    session.add(act)
    await session.flush()
    assign_doc_number(act, DOC_PREFIXES["discrepancy"], datetime.now(settings.tz).year)
    await write_audit(session, user=user, action="discrepancy.create", entity_type="discrepancy_acts", entity_id=act.id,
                      new_value=snapshot(act), ip_address=ip)
    return act


async def update_discrepancy(
    session: AsyncSession, act: DiscrepancyAct, data: DiscrepancyUpdate, user: User, ip: str | None = None
) -> DiscrepancyAct:
    """Решение по акту (комментарий) и закрытие/переоткрытие."""
    old = snapshot(act)
    changes = data.model_dump(exclude_unset=True)
    if changes.get("decision") is not None:
        act.decision = changes["decision"].strip() or None
    new_status = changes.get("status")
    if new_status and new_status != act.status:
        act.status = new_status
        act.resolved_at = datetime.now(timezone.utc) if new_status == "resolved" else None
    await session.flush()
    await write_audit(session, user=user, action="discrepancy.update", entity_type="discrepancy_acts", entity_id=act.id,
                      old_value=old, new_value=diff_values(old, snapshot(act)), ip_address=ip)
    return act


async def resolve_discrepancy(session: AsyncSession, act: DiscrepancyAct, decision: str | None, user: User, ip: str | None = None) -> DiscrepancyAct:
    """Закрыть акт расхождения с решением (используется, в т.ч., при принятии партии с расхождением)."""
    data = DiscrepancyUpdate(status="resolved", decision=decision)
    return await update_discrepancy(session, act, data, user, ip)


# ---------- Квитанции ----------
async def get_receipt(session: AsyncSession, receipt_id: int) -> Receipt:
    stmt = (
        select(Receipt)
        .where(Receipt.id == receipt_id)
        .options(
            joinedload(Receipt.acceptance).joinedload(Acceptance.batch).joinedload(RawBatch.supplier),
            joinedload(Receipt.acceptance).joinedload(Acceptance.supplier),
        )
    )
    receipt = await session.scalar(stmt)
    if receipt is None:
        raise HTTPException(status_code=404, detail="Квитанция не найдена")
    return receipt


async def find_receipts(
    session: AsyncSession,
    *,
    supplier_id: int | None = None,
    batch_id: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[int, list[Receipt]]:
    stmt = select(Receipt).options(
        joinedload(Receipt.acceptance).joinedload(Acceptance.batch).joinedload(RawBatch.supplier),
        joinedload(Receipt.acceptance).joinedload(Acceptance.supplier),
    )
    if supplier_id is not None:
        stmt = stmt.where(Receipt.supplier_id == supplier_id)
    if batch_id is not None:
        stmt = stmt.where(Receipt.batch_id == batch_id)
    if date_from is not None:
        stmt = stmt.where(Receipt.receipt_date >= date_from)
    if date_to is not None:
        stmt = stmt.where(Receipt.receipt_date <= date_to)
    total = await session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    items = list((await session.scalars(stmt.order_by(Receipt.receipt_date.desc(), Receipt.id.desc()).limit(limit).offset(offset))).all())
    return total, items


def receipt_data(receipt: Receipt) -> dict[str, Any]:
    """Данные квитанции для печати (PDF/Excel): поставщик, партия, расчёт, сумма."""
    acceptance = receipt.acceptance
    batch = acceptance.batch if acceptance is not None else None
    supplier = None
    if acceptance is not None and acceptance.supplier is not None:
        supplier = acceptance.supplier
    elif batch is not None:
        supplier = batch.supplier
    details: dict[str, Any] = dict(acceptance.calculation_details or {}) if acceptance is not None and acceptance.calculation_details else {}
    return {
        "number": receipt.number,
        "date": receipt.receipt_date.isoformat(),
        "amount": fnum(receipt.amount),
        "supplier": {
            "name": supplier.name if supplier else "",
            "unp": supplier.unp if supplier else None,
            "contract_number": supplier.contract_number if supplier else None,
            "contract_date": supplier.contract_date.isoformat() if supplier and supplier.contract_date else None,
        },
        "acceptance": {
            "doc_number": acceptance.doc_number if acceptance else None,
            "grade": acceptance.grade if acceptance else None,
            "price_per_kg": fnum(acceptance.price_per_kg) if acceptance else None,
            "physical_weight_kg": fnum(acceptance.physical_weight_kg) if acceptance else None,
            "credited_weight_kg": fnum(acceptance.credited_weight_kg) if acceptance else None,
            "fat_kg": fnum(acceptance.fat_kg) if acceptance else None,
            "protein_kg": fnum(acceptance.protein_kg) if acceptance else None,
            "base_amount": fnum(acceptance.base_amount) if acceptance else None,
            "surcharges": acceptance.surcharges if acceptance else None,
            "manual_adjustment": fnum(acceptance.manual_adjustment) if acceptance else None,
            "manual_adjustment_reason": acceptance.manual_adjustment_reason if acceptance else None,
            "details": details,
        },
        "batch": {
            "id": batch.id if batch else None,
            "batch_no": batch.batch_no if batch else None,
            "machine_number": batch.machine_number if batch else None,
            "driver_name": batch.driver_name if batch else None,
            "arrival_datetime": batch.arrival_datetime.astimezone(settings.tz).strftime("%d.%m.%Y %H:%M") if batch else None,
            "fat_percent": fnum(batch.fat_percent) if batch else None,
            "protein_percent": fnum(batch.protein_percent) if batch else None,
            "density": fnum(batch.density) if batch else None,
            "acidity": fnum(batch.acidity) if batch else None,
            "temperature": fnum(batch.temperature) if batch else None,
            "purity_group": batch.purity_group if batch else None,
            "status": batch.status if batch else None,
        },
        "enterprise": {"name": settings.enterprise_name, "address": settings.enterprise_address},
    }


__all__ = [
    "ACCEPTED_STATUSES",
    "get_acceptance",
    "find_acceptances",
    "adjust_acceptance",
    "confirm_acceptance",
    "get_discrepancy",
    "find_discrepancies",
    "create_discrepancy",
    "update_discrepancy",
    "resolve_discrepancy",
    "get_receipt",
    "find_receipts",
    "receipt_data",
]
