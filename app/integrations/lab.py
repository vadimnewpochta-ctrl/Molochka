"""Интеграция с лабораторией (ЛИС / лабораторный журнал).

Лабораторная информационная система передаёт результаты показателей качества
партии; они применяются тем же алгоритмом, что и ручной ввод (``apply_quality``):
автоматическое определение сорта по СТБ 1598-2006, пересчёт зачётного веса и
стоимости, смена статуса партии, запись в журнал качества и аудит.

Входящий документ:

.. code-block:: json

    {"results": [{"batch_id": 12, "fat_percent": 3.65, "protein_percent": 3.12,
                  "acidity": 17, "temperature": 6.0, "purity_group": 1,
                  "somatic_cells": 320, "kmafanm": 48000,
                  "organoleptic": "норма"}],
     "message_id": "LIS-2026-12-03-0001"}

Партия задаётся как ``batch_id``; либо ``batch_no`` + ``supplier_id``;
либо ``batch_external_id``; либо ``business_key`` (тот же поиск, что для 1С).
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.base import normalize_key, receive_inbound
from app.integrations.one_c import _resolve_batch
from app.models.enums import IntegrationSystem
from app.schemas.batches import QUALITY_FIELDS, QualityIn
from app.services.batches import apply_quality

logger = logging.getLogger("app.integrations.lab")

SYSTEM = IntegrationSystem.lab.value
OPERATION_RESULTS = "lab.results"
SOURCE = "lis"


def _result_items(payload: Any) -> list[dict[str, Any]]:
    """Список результатов: {"results": [...]} | [...] | одиночный объект партии."""
    if isinstance(payload, dict):
        for key in ("results", "items", "data", "analyses"):
            value = payload.get(key)
            if isinstance(value, list):
                return [v for v in value if isinstance(v, dict)]
        if any(payload.get(k) for k in ("batch_id", "batch_no", "batch_external_id", "business_key")):
            return [payload]
    elif isinstance(payload, list):
        return [v for v in payload if isinstance(v, dict)]
    return []


async def receive_lab_results(
    session: AsyncSession,
    payload: Any,
    user=None,
    ip: str | None = None,
    idempotency_key: str | None = None,
) -> tuple[Any, dict[str, Any], bool]:
    """Применяет результаты лаборатории к партиям с записью в журнал интеграций.

    Возвращает (запись журнала, результат, признак повторной обработки). При
    ошибке в одном из результатов весь документ отклоняется (422/404), а неудача
    фиксируется в журнале отдельной транзакцией.
    """
    document = payload if isinstance(payload, dict) else {"items": payload}
    key = normalize_key(idempotency_key) or normalize_key(
        document.get("idempotency_key") or document.get("message_id") or document.get("key")
    )
    items = _result_items(payload)

    async def handler(session: AsyncSession) -> dict[str, Any]:
        if not items:
            raise HTTPException(status_code=422, detail="В документе нет результатов лаборатории")
        processed: list[dict[str, Any]] = []
        for item in items:
            batch = await _resolve_batch(session, item)
            values = {f: item[f] for f in QUALITY_FIELDS if item.get(f) is not None}
            if not values:
                raise HTTPException(status_code=422, detail=f"Для партии {batch.id} не передано ни одного показателя качества")
            quality = QualityIn(**values, source=str(item.get("source") or SOURCE))
            result = await apply_quality(session, batch, quality, user, ip)
            processed.append(
                {
                    "batch_id": batch.id,
                    "grade": result.get("grade"),
                    "status": result.get("status"),
                    "credited_weight_kg": result.get("credited_weight_kg"),
                    "total_amount": result.get("total_amount"),
                }
            )
        return {"processed": len(processed), "results": processed}

    return await receive_inbound(
        session,
        system=SYSTEM,
        operation=OPERATION_RESULTS,
        payload=document,
        entity_type="raw_batches",
        entity_id=None,
        idempotency_key=key,
        handler=handler,
    )


__all__ = ["SYSTEM", "OPERATION_RESULTS", "receive_lab_results"]
