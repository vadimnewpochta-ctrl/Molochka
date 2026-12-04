"""Интеграция с весовыми счётчиками (весовая).

Фактический вес автоцистерны берётся с весовых счётчиков, а не вводится вручную:
приложение запрашивает у весовой JSON-список взвешиваний и сопоставляет их с
открытыми партиями по номеру машины (метод ``import_weights``). Обмен journal'ится
в ``integration_log`` (система ``counter``).

Ожидаемый формат ответа весовой (допускаются варианты имён полей):

.. code-block:: json

    {"items": [{"machine_number": "4321 AB-7", "weight_kg": 3825.4,
                "measured_at": "2026-12-03T08:15:00+03:00"}]}
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

import httpx
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import to_jsonable, write_audit
from app.integrations.base import create_log, endpoint_for, http_client
from app.models import IntegrationLog
from app.models.enums import IntegrationDirection, IntegrationStatus, IntegrationSystem
from app.schemas.batches import BatchWeightsImport, BatchWeightsImportItem
from app.services.batches import import_weights

logger = logging.getLogger("app.integrations.counters")

SYSTEM = IntegrationSystem.counter.value
OPERATION_FETCH = "weights.fetch"

# Возможные имена полей в ответе весовой (порядок = приоритет)
LIST_KEYS = ("items", "weights", "data", "results", "measurements")
MACHINE_KEYS = ("machine_number", "car_number", "truck_number", "vehicle_number", "vehicle", "truck", "number")
WEIGHT_KG_KEYS = ("weight_kg", "net_weight_kg", "net_kg", "mass_kg", "weight", "mass", "value")
WEIGHT_T_KEYS = ("weight_t", "net_t", "tonnes", "tons")
WEIGHT_G_KEYS = ("weight_g", "grams", "mass_g")
TIME_KEYS = ("measured_at", "timestamp", "time", "datetime", "date_time", "weighed_at")
BATCH_KEYS = ("batch_id", "raw_batch_id")
COUNTER_KEYS = ("counter_id", "scale_id", "device_id")


def _first(item: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        if item.get(key) not in (None, ""):
            return item[key]
    return None


def _parse_time(value: Any) -> datetime | str | None:
    """Время взвешивания: ISO-строка, epoch-секунды или None."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return datetime.fromtimestamp(float(value), tz=timezone.utc)
    return str(value)


def normalize_counter_payload(raw: Any) -> list[BatchWeightsImportItem]:
    """Приводит ответ весовой к списку взвешиваний (кг, ISO-время)."""
    if isinstance(raw, dict):
        source = _first(raw, LIST_KEYS)
        if source is None:
            # Одиночное взвешивание передано как плоский объект
            source = [raw] if _first(raw, MACHINE_KEYS) is not None else []
    elif isinstance(raw, list):
        source = raw
    else:
        source = []
    items: list[BatchWeightsImportItem] = []
    for entry in source:
        if not isinstance(entry, dict):
            continue
        machine = _first(entry, MACHINE_KEYS)
        weight = _first(entry, WEIGHT_KG_KEYS)
        if weight is None:
            weight = _first(entry, WEIGHT_T_KEYS)
            if weight is not None:
                weight = float(weight) * 1000
        if weight is None:
            weight = _first(entry, WEIGHT_G_KEYS)
            if weight is not None:
                weight = float(weight) / 1000
        if machine is None or weight is None:
            continue
        items.append(
            BatchWeightsImportItem(
                machine_number=str(machine).strip()[:32],
                weight_kg=weight,
                measured_at=_parse_time(_first(entry, TIME_KEYS)),
                batch_id=_first(entry, BATCH_KEYS),
                counter_id=(str(_first(entry, COUNTER_KEYS))[:64] if _first(entry, COUNTER_KEYS) is not None else None),
            )
        )
    return items


async def fetch_counter_weights(
    session: AsyncSession,
    user=None,
    ip: str | None = None,
    since: datetime | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Запрашивает взвешивания у весовой и применяет их к открытым партиям.

    Возвращает словарь с количеством полученных/применённых записей, результатом
    сопоставления и идентификатором записи журнала. При недоступности весовой
    отвечает 502 (запись в журнале остаётся для анализа).
    """
    url, _ = endpoint_for(SYSTEM)
    if not url:
        raise HTTPException(status_code=409, detail="Интеграция с весовыми счётчиками не настроена: задайте COUNTERS_URL в .env")
    params = {"from": since.astimezone(timezone.utc).isoformat()} if since is not None else None
    entry = await create_log(
        session,
        system=SYSTEM,
        direction=IntegrationDirection.inbound,
        operation=OPERATION_FETCH,
        request_payload={"url": url, "params": params},
        entity_type="raw_batches",
        idempotency_key=idempotency_key,
    )
    try:
        response = await http_client().get(url, params=params, headers={"Accept": "application/json"})
        entry.status_code = response.status_code
        if response.status_code >= 400:
            entry.status = IntegrationStatus.failed.value
            entry.error = f"Весовая вернула HTTP {response.status_code}: {response.text[:500]}"
            await session.flush()
            raise HTTPException(status_code=502, detail={"message": "Весовая вернула ошибку", "status_code": response.status_code, "integration_log_id": entry.id})
        raw: Any = response.json()
        items = normalize_counter_payload(raw)
        entry.response_payload = to_jsonable(raw)
        results = await import_weights(session, BatchWeightsImport(weights=items), user, ip)
        entry.status = IntegrationStatus.success.value
        entry.processed_at = datetime.now(timezone.utc)
        await write_audit(session, user=user, action="integration.counters_fetch", entity_type="integration_log", entity_id=entry.id,
                          new_value={"items": len(items), "applied": sum(1 for r in results if r.get("status") == "updated")}, ip_address=ip)
        await session.flush()
    except HTTPException:
        raise
    except httpx.HTTPError as exc:
        entry.status = IntegrationStatus.failed.value
        entry.status_code = None
        entry.error = f"Ошибка соединения с весовой: {exc.__class__.__name__}: {exc}"[:2000]
        await session.flush()
        raise HTTPException(status_code=502, detail={"message": "Весовая недоступна", "error": entry.error, "integration_log_id": entry.id}) from exc
    except (ValueError, ValidationError) as exc:
        entry.status = IntegrationStatus.failed.value
        entry.error = f"Некорректный ответ весовой: {exc}"[:2000]
        await session.flush()
        raise HTTPException(status_code=502, detail={"message": "Некорректный ответ весовой", "error": entry.error, "integration_log_id": entry.id}) from exc
    return {
        "integration_log_id": entry.id,
        "received": len(items),
        "results": results,
    }
