"""Обмен с подсистемой 1С «ЮИ:Молокозавод» → «Заготовка молока» (двусторонний JSON).

Исходящие документы (партия молока, акт приёмки, отмена акта) отправляются в
HTTP-сервис 1С; входящие (партия из 1С, подтверждение акта приёмки, контрагенты,
платежи, партии продукции) принимаются через ``POST /api/integrations/1c/receive``.
Формат конверта и состав полей описаны в docs/integrations.md.

Ключ идемпотентности по умолчанию ``1c:<операция>:<id>:<время изменения>``:
повторная отправка неизменённого документа не создаёт новый обмен.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import write_audit
from app.config import settings
from app.integrations.base import register_success_handler, receive_inbound, send_outbound
from app.models import Acceptance, ProductBatch, RawBatch, Settlement, Supplier, User
from app.models.enums import IntegrationSystem
from app.schemas import (
    BatchCreate,
    OneCInbound,
    ProductBatchCreate,
    QualityIn,
    SettlementCreate,
    SupplierCreate,
    SupplierUpdate,
)
from app.services.batches import create_batch, fnum, product_batch_create, settle_upsert, snapshot, supplier_balances
from app.services.registry import create_supplier, update_supplier

SYSTEM = IntegrationSystem.one_c.value

OPERATION_BATCH_SEND = "batch.send"
OPERATION_ACCEPTANCE_SEND = "acceptance.send"
OPERATION_ACCEPTANCE_CANCEL = "acceptance.cancel"
OPERATION_SUPPLIER_SYNC = "supplier.sync"


# ---------- Вспомогательные ----------
def _iso(value: datetime | None) -> str | None:
    """Дата/время в локальном поясе предприятия (UTC+3) в формате ISO."""
    if value is None:
        return None
    return value.astimezone(settings.tz).isoformat(timespec="seconds")


def _supplier_ref(supplier: Supplier | None) -> dict[str, Any] | None:
    if supplier is None:
        return None
    return {"id": supplier.id, "unp": supplier.unp, "name": supplier.name, "region": supplier.region}


def _quality(batch: RawBatch) -> dict[str, Any]:
    return {
        "fat_percent": fnum(batch.fat_percent),
        "protein_percent": fnum(batch.protein_percent),
        "density": fnum(batch.density),
        "acidity": fnum(batch.acidity),
        "temperature": fnum(batch.temperature),
        "purity_group": batch.purity_group,
        "somatic_cells": batch.somatic_cells,
        "kmafanm": batch.kmafanm,
        "organoleptic": batch.organoleptic,
        "recorded_at": _iso(batch.quality_recorded_at),
    }


def batch_payload(batch: RawBatch) -> dict[str, Any]:
    """Документ «Партия сырья» для 1С."""
    return {
        "business_key": batch.business_key,
        "external_id": batch.external_id,
        "batch_no": batch.batch_no,
        "supplier": _supplier_ref(batch.supplier),
        "arrival_datetime": _iso(batch.arrival_datetime),
        "machine_number": batch.machine_number,
        "driver_name": batch.driver_name,
        "declared_weight_kg": fnum(batch.declared_weight_kg),
        "physical_weight_kg": fnum(batch.physical_weight_kg),
        "weight_source": batch.weight_source,
        "quality": _quality(batch),
        "grade": batch.grade,
        "grade_manual": batch.grade_manual,
        "grade_override_reason": batch.grade_override_reason,
        "status": batch.status,
        "credited_weight_kg": fnum(batch.credited_weight_kg),
        "fat_kg": fnum(batch.fat_kg),
        "protein_kg": fnum(batch.protein_kg),
        "is_population_milk": batch.is_population_milk,
        "is_cooled": batch.is_cooled,
        "is_delivered": batch.is_delivered,
        "note": batch.note,
    }


def acceptance_payload(acceptance: Acceptance, cancelled: bool = False) -> dict[str, Any]:
    """Документ «Акт приёмки» (или его отмена) для 1С."""
    batch = acceptance.batch
    return {
        "doc_number": acceptance.doc_number,
        "external_id": acceptance.external_id,
        "cancelled": cancelled,
        "batch": {"id": batch.id, "batch_no": batch.batch_no, "business_key": batch.business_key, "external_id": batch.external_id},
        "supplier": _supplier_ref(acceptance.supplier),
        "acceptance_date": _iso(acceptance.acceptance_date),
        "grade": acceptance.grade,
        "physical_weight_kg": fnum(acceptance.physical_weight_kg),
        "credited_weight_kg": fnum(acceptance.credited_weight_kg),
        "fat_kg": fnum(acceptance.fat_kg),
        "protein_kg": fnum(acceptance.protein_kg),
        "price_per_kg": fnum(acceptance.price_per_kg),
        "base_amount": fnum(acceptance.base_amount),
        "surcharges": {k: fnum(v) for k, v in (acceptance.surcharges or {}).items()},
        "manual_adjustment": fnum(acceptance.manual_adjustment),
        "manual_adjustment_reason": acceptance.manual_adjustment_reason,
        "total_amount": fnum(acceptance.total_amount),
        "is_confirmed": acceptance.is_confirmed,
    }


def _envelope(operation: str, payload: dict[str, Any], key: str | None) -> dict[str, Any]:
    return {
        "operation": operation,
        "generated_at": _iso(datetime.now(timezone.utc)),
        "business_key": payload.get("business_key") or (payload.get("batch") or {}).get("business_key"),
        "idempotency_key": key,
        "payload": payload,
    }


async def _store_external_guid(session: AsyncSession, entry, response: dict[str, Any]) -> None:
    """Сохраняет GUID документа из ответа 1С в объекте (если он ещё не задан)."""
    guid = str(response.get("external_id") or response.get("guid") or "").strip()
    if not guid:
        return
    model, attr = (RawBatch, "external_id") if entry.operation == OPERATION_BATCH_SEND else (Acceptance, "external_id")
    obj = await session.get(model, int(entry.entity_id)) if entry.entity_id else None
    if obj is None or obj.external_id:
        return
    taken = await session.scalar(select(func.count()).select_from(model).where(model.external_id == guid))
    if taken:
        return
    obj.external_id = guid[:64]
    await write_audit(session, user=None, action="integration.guid", entity_type=model.__tablename__, entity_id=obj.id,
                      new_value={"external_id": obj.external_id, "system": SYSTEM, "operation": entry.operation})


register_success_handler(OPERATION_BATCH_SEND)(_store_external_guid)
register_success_handler(OPERATION_ACCEPTANCE_SEND)(_store_external_guid)


async def _state_key(session: AsyncSession, operation: str, entity_id: int, obj: Any) -> str:
    """Ключ идемпотентности по состоянию объекта (время последнего изменения).

    После flush атрибут ``updated_at`` сброшен; в async-режиме его нельзя читать
    лениво, поэтому при необходимости значение явно перечитывается из БД.
    """
    value = obj.__dict__.get("updated_at")
    if value is None:
        await session.refresh(obj, ["updated_at"])
        value = obj.__dict__.get("updated_at")
    stamp = int(value.timestamp()) if value else 0
    return f"1c:{operation}:{entity_id}:{stamp}"


# ---------- Исходящие документы ----------
async def send_batch_to_1c(session: AsyncSession, batch: RawBatch, user: User | None = None, ip: str | None = None,
                           idempotency_key: str | None = None) -> Any:
    """Отправляет партию сырья в 1С («Заготовка молока» регистрирует поступление)."""
    operation = OPERATION_BATCH_SEND
    payload = batch_payload(batch)
    key = idempotency_key or await _state_key(session, operation, batch.id, batch)
    return await send_outbound(
        session, system=SYSTEM, operation=operation, payload=_envelope(operation, payload, key),
        entity_type="raw_batches", entity_id=batch.id, idempotency_key=key, user=user, ip=ip,
    )


async def send_acceptance_to_1c(session: AsyncSession, acceptance: Acceptance, user: User | None = None, ip: str | None = None,
                                idempotency_key: str | None = None, cancelled: bool = False) -> Any:
    """Отправляет акт приёмки (или его отмену при возврате партии) в 1С."""
    operation = OPERATION_ACCEPTANCE_CANCEL if cancelled else OPERATION_ACCEPTANCE_SEND
    payload = acceptance_payload(acceptance, cancelled)
    key = idempotency_key or await _state_key(session, operation, acceptance.id, acceptance)
    return await send_outbound(
        session, system=SYSTEM, operation=operation, payload=_envelope(operation, payload, key),
        entity_type="acceptances", entity_id=acceptance.id, idempotency_key=key, user=user, ip=ip,
    )


async def send_supplier_to_1c(session: AsyncSession, supplier: Supplier, user: User | None = None, ip: str | None = None,
                             idempotency_key: str | None = None) -> Any:
    """Синхронизация контрагента с 1С (справочник «Поставщики» в «Заготовке молока»)."""
    operation = OPERATION_SUPPLIER_SYNC
    payload = {
        "id": supplier.id, "unp": supplier.unp, "name": supplier.name, "region": supplier.region,
        "supplier_type": supplier.supplier_type, "contract_number": supplier.contract_number,
        "contract_date": supplier.contract_date.isoformat() if supplier.contract_date else None,
        "base_fat_percent": fnum(supplier.base_fat_percent), "base_protein_percent": fnum(supplier.base_protein_percent),
        "base_price_per_kg": fnum(supplier.base_price_per_kg), "is_active": supplier.is_active,
    }
    key = idempotency_key or await _state_key(session, operation, supplier.id, supplier)
    return await send_outbound(
        session, system=SYSTEM, operation=operation, payload=_envelope(operation, payload, key),
        entity_type="suppliers", entity_id=supplier.id, idempotency_key=key, user=user, ip=ip,
    )


# ---------- Входящие документы ----------
async def system_user(session: AsyncSession, user: User | None = None) -> User | None:
    """Пользователь, от имени которого выполняются действия интеграции.

    Для документов из 1С это первый активный администратор (техническая учётная запись).
    """
    if user is not None:
        return user
    return await session.scalar(
        select(User).where(User.is_active.is_(True)).order_by(User.id).limit(1)
    )


def _validation_error(exc: ValidationError, what: str) -> HTTPException:
    return HTTPException(status_code=422, detail={
        "message": f"{what}: документ 1С не прошёл проверку данных",
        "errors": exc.errors(include_url=False, include_context=False, include_input=False),
    })


def _normalize_unp(value: Any) -> str | None:
    if value is None or str(value).strip() == "":
        return None
    text = str(value).strip()
    return text if text.isdigit() else text[:9]


async def _resolve_supplier(session: AsyncSession, data: dict[str, Any], required: bool = True) -> int | None:
    """Поставщик по ``supplier_id`` либо по ``supplier_unp`` (с учётом потерянных ведущих нулей)."""
    if data.get("supplier_id") is not None:
        supplier = await session.get(Supplier, int(data["supplier_id"]))
        if supplier is None:
            raise HTTPException(status_code=404, detail="Поставщик не найден")
        return supplier.id
    unp = _normalize_unp(data.get("supplier_unp"))
    if unp:
        supplier = await session.scalar(select(Supplier).where(Supplier.unp == unp))
        if supplier is None and unp.isdigit():
            supplier = await session.scalar(select(Supplier).where(Supplier.unp == unp.zfill(9)))
        if supplier is not None:
            return supplier.id
    if required:
        raise HTTPException(status_code=422, detail="Не удалось определить поставщика: задайте supplier_id или supplier_unp")
    return None


async def _resolve_batch(session: AsyncSession, data: dict[str, Any]) -> RawBatch:
    batch: RawBatch | None = None
    if data.get("batch_id") is not None:
        batch = await session.get(RawBatch, int(data["batch_id"]))
    elif data.get("batch_external_id"):
        batch = await session.scalar(select(RawBatch).where(RawBatch.external_id == str(data["batch_external_id"])[:64]))
    elif data.get("business_key"):
        # Бизнес-ключ содержит время с двоеточиями, поэтому ищем точное совпадение среди партий поставщика
        key = str(data["business_key"])
        supplier_part = key.split(":", 1)[0]
        if supplier_part.isdigit():
            candidates = (await session.scalars(select(RawBatch).where(RawBatch.supplier_id == int(supplier_part)))).all()
            batch = next((c for c in candidates if c.business_key == key), None)
    elif data.get("batch_no") and data.get("supplier_id") is not None:
        batch = await session.scalar(select(RawBatch).where(RawBatch.supplier_id == int(data["supplier_id"]), RawBatch.batch_no == str(data["batch_no"])[:64]))
    if batch is None:
        raise HTTPException(status_code=404, detail="Партия не найдена")
    return batch


async def _inbound_batch(session: AsyncSession, doc: OneCInbound, user: User, ip: str | None) -> dict[str, Any]:
    data = dict(doc.data)
    existing = await session.scalar(select(RawBatch).where(RawBatch.external_id == doc.external_id))
    if existing is not None:
        return {"batch_id": existing.id, "batch_no": existing.batch_no, "status": existing.status, "replayed": True}
    supplier_id = await _resolve_supplier(session, data)
    quality = data.get("quality") or None
    arrival = data.get("arrival_datetime") or data.get("arrival_date")
    if not arrival:
        raise HTTPException(status_code=422, detail="Не задана дата и время прибытия (arrival_datetime)")
    fields = {
        "supplier_id": supplier_id,
        "batch_no": str(data.get("batch_no") or f"1C-{doc.external_id}")[:64],
        "arrival_datetime": arrival,
        "machine_number": str(data.get("machine_number") or "н/д")[:32],
        "driver_name": data.get("driver_name"),
        "declared_weight_kg": data.get("declared_weight_kg"),
        "physical_weight_kg": data.get("physical_weight_kg"),
        "external_id": doc.external_id,
        "weight_source": "1c",
        "is_population_milk": bool(data.get("is_population_milk", False)),
        "is_cooled": bool(data.get("is_cooled", False)),
        "is_delivered": bool(data.get("is_delivered", False)),
        "note": data.get("note"),
        "quality": quality,
    }
    try:
        payload = BatchCreate(**{k: v for k, v in fields.items() if v is not None})
    except ValidationError as exc:
        raise _validation_error(exc, "Партия") from exc
    batch = await create_batch(session, payload, user, ip)
    return {"batch_id": batch.id, "batch_no": batch.batch_no, "status": batch.status, "replayed": False}


async def _inbound_acceptance(session: AsyncSession, doc: OneCInbound, user: User, ip: str | None) -> dict[str, Any]:
    data = dict(doc.data)
    batch = await _resolve_batch(session, data)
    acceptance = batch.acceptance
    if acceptance is None:
        raise HTTPException(status_code=409, detail="Партия ещё не принята: акт приёмки не сформирован")
    changed = False
    if acceptance.external_id != doc.external_id:
        old = snapshot(acceptance)
        acceptance.external_id = doc.external_id
        await write_audit(session, user=user, action="acceptance.external_id", entity_type="acceptances", entity_id=acceptance.id,
                          old_value={"external_id": old["external_id"]}, new_value={"external_id": doc.external_id}, ip_address=ip)
        changed = True
    if data.get("is_confirmed") and not acceptance.is_confirmed:
        acceptance.is_confirmed = True
        acceptance.confirmed_by = user.id
        acceptance.confirmed_at = datetime.now(timezone.utc)
        await write_audit(session, user=user, action="acceptance.confirm", entity_type="acceptances", entity_id=acceptance.id,
                          new_value={"is_confirmed": True}, ip_address=ip)
        changed = True
    return {"batch_id": batch.id, "acceptance_id": acceptance.id, "doc_number": acceptance.doc_number,
            "external_id": acceptance.external_id, "is_confirmed": acceptance.is_confirmed, "replayed": not changed}


_SUPPLIER_FIELDS = (
    "name", "unp", "contract_number", "contract_date", "region", "supplier_type", "base_fat_percent",
    "base_protein_percent", "base_price_per_kg", "grade_prices", "surcharge_rates", "contacts", "is_active", "note",
)
_SUPPLIER_DEFAULTS = {"region": "Сморгонский", "supplier_type": "farm", "base_fat_percent": Decimal("3.4"),
                      "base_protein_percent": Decimal("3.0"), "base_price_per_kg": Decimal(0), "is_active": True}


async def _inbound_supplier(session: AsyncSession, doc: OneCInbound, user: User, ip: str | None) -> dict[str, Any]:
    data = dict(doc.data)
    fields = {k: v for k, v in data.items() if k in _SUPPLIER_FIELDS and v is not None}
    if "unp" in fields:
        fields["unp"] = _normalize_unp(fields["unp"])
    unp = fields.get("unp")
    supplier = await session.scalar(select(Supplier).where(Supplier.unp == unp)) if unp else None
    if supplier is None and unp and unp.isdigit():
        supplier = await session.scalar(select(Supplier).where(Supplier.unp == unp.zfill(9)))
    if supplier is None and not unp and fields.get("name"):
        supplier = await session.scalar(select(Supplier).where(func.lower(Supplier.name) == str(fields["name"]).strip().lower()))
    try:
        if supplier is None:
            if not fields.get("name"):
                raise HTTPException(status_code=422, detail="Для нового поставщика обязательно поле name")
            payload = SupplierCreate(**{**_SUPPLIER_DEFAULTS, **fields})
            supplier = await create_supplier(session, payload, user, ip)
            action = "created"
        else:
            current = {k: getattr(supplier, k) for k in _SUPPLIER_DEFAULTS}
            current.update({k: v for k, v in fields.items() if k in ("name", "unp", "contract_number", "contract_date", "contacts", "note")})
            payload = SupplierUpdate(**{**current, **fields})
            supplier = await update_supplier(session, supplier, payload, user, ip)
            action = "updated"
    except ValidationError as exc:
        raise _validation_error(exc, "Поставщик") from exc
    return {"supplier_id": supplier.id, "unp": supplier.unp, "name": supplier.name, "action": action}


async def _inbound_settlement(session: AsyncSession, doc: OneCInbound, user: User, ip: str | None) -> dict[str, Any]:
    data = dict(doc.data)
    supplier_id = await _resolve_supplier(session, data)
    if not data.get("payment_date") or not data.get("doc_number"):
        raise HTTPException(status_code=422, detail="Для платежа обязательны поля payment_date и doc_number")
    period = str(data.get("period") or str(data["payment_date"])[:7])
    doc_number = str(data["doc_number"])[:64]
    existing = await session.scalar(select(Settlement).where(Settlement.supplier_id == supplier_id, Settlement.period == period, Settlement.doc_number == doc_number))
    if existing is not None:
        return {"settlement_id": existing.id, "period": period, "doc_number": doc_number, "replayed": True}
    accrued = data.get("accrued_amount")
    if accrued is None:
        balances = await supplier_balances(session, supplier_id, period)
        accrued = sum((row["accrued_amount"] for row in balances), Decimal(0))
    try:
        payload = SettlementCreate(
            supplier_id=supplier_id, period=period, payment_date=data["payment_date"], doc_number=doc_number,
            accrued_amount=accrued, paid_amount=data.get("paid_amount") or 0, note=data.get("note"),
        )
        settlement = await settle_upsert(session, payload, user, ip)
    except ValidationError as exc:
        raise _validation_error(exc, "Платёж") from exc
    return {"settlement_id": settlement.id, "period": period, "doc_number": doc_number, "paid_amount": fnum(settlement.paid_amount), "replayed": False}


async def _inbound_product_batch(session: AsyncSession, doc: OneCInbound, user: User, ip: str | None) -> dict[str, Any]:
    data = dict(doc.data)
    batch_number = str(data.get("batch_number") or "").strip()
    if not batch_number:
        raise HTTPException(status_code=422, detail="Не задан номер партии продукции (batch_number)")
    existing = await session.scalar(select(ProductBatch).where(ProductBatch.batch_number == batch_number[:64]))
    if existing is not None:
        return {"product_batch_id": existing.id, "batch_number": existing.batch_number, "replayed": True}
    raw_ids: list[int] = []
    for raw_id in data.get("raw_batch_ids") or []:
        raw_ids.append(int(raw_id))
    for ext in data.get("raw_batch_external_ids") or []:
        rid = await session.scalar(select(RawBatch.id).where(RawBatch.external_id == str(ext)))
        if rid is None:
            raise HTTPException(status_code=404, detail=f"Сырьевая партия с внешним идентификатором {ext} не найдена")
        raw_ids.append(rid)
    try:
        payload = ProductBatchCreate(
            batch_number=batch_number, product_name=data.get("product_name") or "Продукция", production_date=data.get("production_date"),
            line=data.get("line"), quantity_kg=data.get("quantity_kg") or 0, external_id=doc.external_id,
            extra=data.get("extra"), raw_batch_ids=raw_ids,
        )
        product_batch = await product_batch_create(session, payload, user, ip)
    except ValidationError as exc:
        raise _validation_error(exc, "Партия продукции") from exc
    return {"product_batch_id": product_batch.id, "batch_number": product_batch.batch_number, "raw_batch_ids": raw_ids, "replayed": False}


_INBOUND_HANDLERS = {
    "batch": _inbound_batch,
    "acceptance": _inbound_acceptance,
    "supplier": _inbound_supplier,
    "settlement": _inbound_settlement,
    "product_batch": _inbound_product_batch,
}


async def receive_from_1c(session: AsyncSession, doc: OneCInbound, user: User | None = None, ip: str | None = None,
                           idempotency_key: str | None = None) -> tuple[Any, dict[str, Any]]:
    """Принимает документ из 1С: партия, подтверждение акта, поставщик, платёж, партия продукции.

    Возвращает (запись журнала, результат). Повтор документа с тем же ключом или
    внешним идентификатором не создаёт дубликатов.
    """
    actor = await system_user(session, user)
    if actor is None:
        raise HTTPException(status_code=500, detail="Нет активных пользователей: не удалось определить автора документа интеграции")
    key = idempotency_key or doc.key or f"1c:in:{doc.type}:{doc.external_id}"
    handler = _INBOUND_HANDLERS[doc.type]

    async def run(s: AsyncSession) -> dict[str, Any]:
        return await handler(s, doc, actor, ip)

    entry, result, replayed = await receive_inbound(
        session, system=SYSTEM, operation=f"inbound.{doc.type}", payload=doc.model_dump(),
        entity_type=None, entity_id=None, idempotency_key=key, handler=run,
    )
    result["replayed"] = replayed or bool(result.get("replayed"))
    return entry, result


__all__ = [
    "SYSTEM",
    "OPERATION_BATCH_SEND",
    "OPERATION_ACCEPTANCE_SEND",
    "OPERATION_ACCEPTANCE_CANCEL",
    "OPERATION_SUPPLIER_SYNC",
    "batch_payload",
    "acceptance_payload",
    "send_batch_to_1c",
    "send_acceptance_to_1c",
    "send_supplier_to_1c",
    "system_user",
    "receive_from_1c",
]
