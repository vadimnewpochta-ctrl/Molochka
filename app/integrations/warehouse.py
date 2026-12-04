"""Передача принятого сырья на склад (внешняя складская система).

После приёмки партия передаётся на склад: во внешнюю складскую систему
отправляется документ поступления (POST JSON). Отправка идёт через общий
механизм ``send_outbound`` (журнал интеграций, авто- и ручные повторы,
идемпотентность, аудит).

Полезная нагрузка:

.. code-block:: json

    {"doc_number": "АП-2026-000001", "date": "2026-12-03T08:30:00+03:00",
     "supplier": {"id": 3, "unp": "590012345", "name": "ООО «...»"},
     "raw_batch": {"id": 12, "batch_no": "ТТН-456", "machine_number": "4321 AB-7",
                   "external_id": "guid-1c"},
     "quantity_kg": 3825.4, "credited_weight_kg": 3950.0, "fat_kg": 139.6,
     "grade": "экстра", "fat_percent": 3.65, "temperature": 6.0}
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.base import normalize_key, send_outbound
from app.integrations.one_c import _iso
from app.models import RawBatch
from app.models.enums import BatchStatus, IntegrationSystem

logger = logging.getLogger("app.integrations.warehouse")

SYSTEM = IntegrationSystem.warehouse.value
OPERATION_RECEIPT_SEND = "receipt.send"
ACCEPTED_STATUSES = (BatchStatus.accepted.value, BatchStatus.accepted_with_discrepancy.value)


def _num(value, digits: int = 3) -> float | None:
    return round(float(value), digits) if value is not None else None


def warehouse_payload(batch: RawBatch) -> dict[str, Any]:
    """Документ поступления на склад по принятой партии."""
    supplier = batch.supplier
    acceptance = batch.acceptance
    return {
        "doc_number": acceptance.doc_number if acceptance else None,
        "date": _iso(batch.arrival_datetime),
        "supplier": {"id": batch.supplier_id, "unp": supplier.unp if supplier else None, "name": supplier.name if supplier else None},
        "raw_batch": {
            "id": batch.id,
            "batch_no": batch.batch_no,
            "machine_number": batch.machine_number,
            "external_id": batch.external_id,
        },
        "quantity_kg": _num(batch.physical_weight_kg),
        "credited_weight_kg": _num(batch.credited_weight_kg),
        "fat_kg": _num(batch.fat_kg),
        "grade": batch.grade,
        "fat_percent": _num(batch.fat_percent, 2),
        "temperature": _num(batch.temperature, 1),
    }


async def _state_key(session: AsyncSession, obj: Any) -> str:
    """Ключ идемпотентности по времени последнего изменения партии (без ленивой загрузки в async)."""
    value = obj.__dict__.get("updated_at")
    if value is None:
        await session.refresh(obj, ["updated_at"])
        value = obj.__dict__.get("updated_at")
    stamp = int(value.timestamp()) if value else 0
    return f"warehouse:{OPERATION_RECEIPT_SEND}:{obj.id}:{stamp}"


async def send_to_warehouse(
    session: AsyncSession,
    batch: RawBatch,
    user=None,
    ip: str | None = None,
    idempotency_key: str | None = None,
) -> Any:
    """Передаёт принятую партию на склад.

    * партия не принята (нет статуса «принята»/«принята с расхождением») → 409;
    * не задан ``WAREHOUSE_URL`` → запись «пропущено», маршрут ответит 409;
    * внешняя система недоступна → запись «ошибка» с авто-повтором, маршрут ответит 502.
    """
    if batch.status not in ACCEPTED_STATUSES or batch.acceptance is None:
        raise HTTPException(
            status_code=409,
            detail="На склад передаётся только принятая партия (статус «принята» или «принята с расхождением»)",
        )
    key = normalize_key(idempotency_key) or await _state_key(session, batch)
    return await send_outbound(
        session,
        system=SYSTEM,
        operation=OPERATION_RECEIPT_SEND,
        payload=warehouse_payload(batch),
        entity_type="raw_batches",
        entity_id=batch.id,
        idempotency_key=key,
        user=user,
        ip=ip,
    )


__all__ = ["SYSTEM", "OPERATION_RECEIPT_SEND", "ACCEPTED_STATUSES", "send_to_warehouse", "warehouse_payload"]
