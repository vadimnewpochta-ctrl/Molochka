"""Базовый механизм интеграций с внешними системами.

Любой обмен (1С «ЮИ:Молокозавод», весовые счётчики, лаборатория, склад) выполняется
по одной схеме:

1. До обращения к внешней системе в ``integration_log`` создаётся запись
   (система, направление, операция, полезная нагрузка, ключ идемпотентности).
2. Обмен выполняется общим ``httpx``-клиентом; ответ (полезная нагрузка, код
   ответа, ошибка) сохраняется в ту же запись.
3. При ошибке запись получает статус ``failed`` и запланированное время повтора
   ``next_retry_at``. Повтор выполняется фоновым циклом ``retry_due_integrations``
   либо вручную (``POST /api/integration-log/{id}/resend``).
4. Идемпотентность: ключ из заголовка ``Idempotency-Key`` уникален в журнале;
   повторный запрос с тем же ключом возвращает ранее сохранённый результат без
   повторной обработки. На уровне данных дубли защищает бизнес-ключ партии
   (поставщик + номер машины + дата прибытия + номер партии).
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

import httpx
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import to_jsonable, write_audit
from app.config import settings
from app.db import session_scope
from app.models import IntegrationLog
from app.models.enums import IntegrationDirection, IntegrationStatus, IntegrationSystem

logger = logging.getLogger("app.integrations")

# Интервалы автоповтора исходящих обменов после неудачной попытки, минуты
RETRY_BACKOFF_MINUTES = (1, 5, 15, 60, 240)

# Система → (атрибут настроек с URL, атрибут с токеном или None)
SYSTEM_ENDPOINTS: dict[str, tuple[str | None, str | None]] = {
    IntegrationSystem.one_c.value: ("one_c_url", "one_c_token"),
    IntegrationSystem.warehouse.value: ("warehouse_url", "warehouse_token"),
    IntegrationSystem.counter.value: ("counters_url", None),
}

# Обработчик успешной отправки: сохраняет ответ внешней системы в бизнес-объекте
SuccessHandler = Callable[[AsyncSession, IntegrationLog, dict[str, Any]], Awaitable[None]]
_SUCCESS_HANDLERS: dict[str, SuccessHandler] = {}

_http_client: httpx.AsyncClient | None = None


# ---------- Общий HTTP-клиент ----------
def http_client() -> httpx.AsyncClient:
    """Единый клиент для всех интеграций (создаётся лениво)."""
    global _http_client
    if _http_client is None or _http_client.is_closed:
        _http_client = httpx.AsyncClient(
            timeout=httpx.Timeout(settings.integration_timeout_seconds),
            follow_redirects=False,
            headers={"User-Agent": "milk-supply-integration/1.0"},
        )
    return _http_client


async def close_http_client() -> None:
    """Закрывает клиент (вызывается при остановке приложения)."""
    global _http_client
    if _http_client is not None:
        client, _http_client = _http_client, None
        await client.aclose()


def endpoint_for(system: str) -> tuple[str, str]:
    """URL и токен внешней системы из настроек; пустой URL = интеграция не настроена."""
    url_attr, token_attr = SYSTEM_ENDPOINTS.get(system, (None, None))
    url = (str(getattr(settings, url_attr, "") or "") if url_attr else "").strip()
    token = (str(getattr(settings, token_attr, "") or "") if token_attr else "").strip()
    return url.rstrip("/"), token


def register_success_handler(operation: str) -> Callable[[SuccessHandler], SuccessHandler]:
    """Декоратор: обработчик ответа внешней системы для операции исходящего обмена."""

    def decorator(func: SuccessHandler) -> SuccessHandler:
        _SUCCESS_HANDLERS[operation] = func
        return func

    return decorator


async def apply_success_handler(session: AsyncSession, entry: IntegrationLog) -> None:
    handler = _SUCCESS_HANDLERS.get(entry.operation)
    if handler is not None and entry.response_payload:
        await handler(session, entry, entry.response_payload)


# ---------- Журнал интеграций ----------
def normalize_key(value: str | None) -> str | None:
    if value is None:
        return None
    key = str(value).strip()
    return key[:200] if key else None


async def find_by_key(session: AsyncSession, key: str | None, system: str | None = None) -> IntegrationLog | None:
    if not key:
        return None
    stmt = select(IntegrationLog).where(IntegrationLog.idempotency_key == key[:200])
    if system:
        stmt = stmt.where(IntegrationLog.system == system)
    return await session.scalar(stmt)


async def create_log(
    session: AsyncSession,
    *,
    system: str,
    direction: str,
    operation: str,
    request_payload: Any = None,
    entity_type: str | None = None,
    entity_id: Any = None,
    idempotency_key: str | None = None,
) -> IntegrationLog:
    """Создаёт запись журнала со статусом «ожидает» и фиксирует её (flush)."""
    entry = IntegrationLog(
        system=system,
        direction=direction,
        operation=operation,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        status=IntegrationStatus.pending.value,
        request_payload=to_jsonable(request_payload),
        idempotency_key=normalize_key(idempotency_key),
    )
    session.add(entry)
    await session.flush()
    return entry


async def api_replay(session: AsyncSession, operation: str, key: str | None) -> dict[str, Any] | None:
    """Идемпотентность REST API: ранее сохранённый ответ на запрос с тем же ключом."""
    key = normalize_key(key)
    if not key:
        return None
    row = await find_by_key(session, key, IntegrationSystem.api.value)
    if row is None or row.status != IntegrationStatus.success.value or row.operation != operation:
        return None
    return row.response_payload or {}


# ---------- Исходящий обмен ----------
def _response_payload(response: httpx.Response) -> dict[str, Any]:
    try:
        data = response.json()
    except ValueError:
        return {"body": response.text[:4000]}
    return data if isinstance(data, dict) else {"result": data}


def _plan_retry(entry: IntegrationLog, error: str) -> None:
    now = datetime.now(timezone.utc)
    entry.status = IntegrationStatus.failed.value
    entry.error = (error or "Ошибка обмена")[:2000]
    entry.next_retry_at = None
    if entry.direction == IntegrationDirection.outbound.value and entry.attempt_count < settings.integration_max_attempts:
        minutes = RETRY_BACKOFF_MINUTES[min(entry.attempt_count - 1, len(RETRY_BACKOFF_MINUTES) - 1)]
        entry.next_retry_at = now + timedelta(minutes=minutes)
    elif entry.direction == IntegrationDirection.outbound.value:
        entry.error = f"{entry.error} [автоматические повторы исчерпаны — доступна ручная отправка]".strip()[:2000]


async def _notify_failure(entry) -> None:
    """Сообщает ответственным о сбое обмена, когда автоповторы исчерпаны."""
    try:
        if entry.status != IntegrationStatus.failed.value or entry.next_retry_at is not None:
            return
        import asyncio

        from app.services import notify as notify_service

        asyncio.create_task(notify_service.integration_failed(
            entry.system, entry.operation, entry.error or "ошибка обмена"
        ))
    except Exception:  # noqa: BLE001 — уведомление не должно мешать обмену
        pass


async def attempt_send(session: AsyncSession, entry: IntegrationLog, url: str, token: str) -> IntegrationLog:
    """Одна попытка POST-отправки полезной нагрузки; результат фиксируется в записи журнала."""
    entry.attempt_count = (entry.attempt_count or 0) + 1
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if entry.idempotency_key:
        headers["Idempotency-Key"] = entry.idempotency_key
    try:
        response = await http_client().post(url, json=entry.request_payload, headers=headers)
    except httpx.HTTPError as exc:
        entry.status_code = None
        entry.response_payload = None
        _plan_retry(entry, f"Ошибка соединения с внешней системой: {exc.__class__.__name__}: {exc}")
        await session.flush()
        await _notify_failure(entry)
        return entry
    entry.status_code = response.status_code
    entry.response_payload = _response_payload(response)
    if 200 <= response.status_code < 300:
        entry.status = IntegrationStatus.success.value
        entry.error = None
        entry.next_retry_at = None
        entry.processed_at = datetime.now(timezone.utc)
    else:
        _plan_retry(entry, f"Внешняя система вернула HTTP {response.status_code}: {response.text[:500]}")
    await session.flush()
    await _notify_failure(entry)
    return entry


async def _audit_exchange(session: AsyncSession, entry: IntegrationLog, action: str, user, ip: str | None) -> None:
    await write_audit(
        session,
        user=user,
        action=action,
        entity_type="integration_log",
        entity_id=entry.id,
        new_value={
            "system": entry.system,
            "direction": entry.direction,
            "operation": entry.operation,
            "entity_type": entry.entity_type,
            "entity_id": entry.entity_id,
            "status": entry.status,
            "status_code": entry.status_code,
            "attempt_count": entry.attempt_count,
            "error": entry.error,
        },
        ip_address=ip,
    )


async def send_outbound(
    session: AsyncSession,
    *,
    system: str,
    operation: str,
    payload: Any,
    entity_type: str | None = None,
    entity_id: Any = None,
    idempotency_key: str | None = None,
    user=None,
    ip: str | None = None,
    audit: bool = True,
) -> IntegrationLog:
    """Отправка документа во внешнюю систему с записью в журнале.

    * повторный вызов с ключом уже успешной отправки — возвращает сохранённую запись;
    * не задан URL системы — запись со статусом «пропущено» (интеграция отключена);
    * иначе — попытка отправки; неуспех остаётся в журнале для авто- или ручного повтора.
    """
    key = normalize_key(idempotency_key)
    entry: IntegrationLog | None = None
    if key:
        entry = await find_by_key(session, key)
        if entry is not None and entry.status == IntegrationStatus.success.value:
            return entry
    if entry is None:
        entry = await create_log(
            session,
            system=system,
            direction=IntegrationDirection.outbound.value,
            operation=operation,
            request_payload=payload,
            entity_type=entity_type,
            entity_id=entity_id,
            idempotency_key=key,
        )
    else:
        # Неудачная/пропущенная запись с тем же ключом — повторяем её, а не создаём дубликат
        entry.operation = operation
        entry.request_payload = to_jsonable(payload)
        entry.entity_type = entity_type
        entry.entity_id = str(entity_id) if entity_id is not None else None
        entry.status = IntegrationStatus.pending.value
        entry.error = None
        entry.next_retry_at = None
        await session.flush()

    url, token = endpoint_for(system)
    if not url:
        entry.status = IntegrationStatus.skipped.value
        entry.error = "Интеграция не настроена: не задан URL внешней системы в файле .env"
        await session.flush()
    else:
        await attempt_send(session, entry, url, token)
        if entry.status == IntegrationStatus.success.value:
            await apply_success_handler(session, entry)
    if audit:
        await _audit_exchange(session, entry, "integration.send", user, ip)
    return entry


async def retry_integration(session: AsyncSession, entry: IntegrationLog, user=None, ip: str | None = None) -> IntegrationLog:
    """Ручной повтор исходящего обмена по записи журнала (ключ идемпотентности сохраняется)."""
    if entry.direction != IntegrationDirection.outbound.value:
        raise HTTPException(status_code=409, detail="Повтор доступен только для исходящих обменов")
    if entry.status == IntegrationStatus.success.value:
        return entry
    url, token = endpoint_for(entry.system)
    entry.status = IntegrationStatus.pending.value
    entry.error = None
    entry.next_retry_at = None
    if not url:
        entry.status = IntegrationStatus.skipped.value
        entry.error = "Интеграция не настроена: не задан URL внешней системы в файле .env"
        await session.flush()
    else:
        await attempt_send(session, entry, url, token)
        if entry.status == IntegrationStatus.success.value:
            await apply_success_handler(session, entry)
    await _audit_exchange(session, entry, "integration.resend", user, ip)
    return entry


async def retry_due_integrations() -> int:
    """Фоновый повтор неудачных исходящих обменов, для которых наступило время повтора."""
    now = datetime.now(timezone.utc)
    processed = 0
    async with session_scope() as session:
        rows = (
            await session.scalars(
                select(IntegrationLog)
                .where(
                    IntegrationLog.direction == IntegrationDirection.outbound.value,
                    IntegrationLog.status == IntegrationStatus.failed.value,
                    IntegrationLog.next_retry_at.is_not(None),
                    IntegrationLog.next_retry_at <= now,
                    IntegrationLog.attempt_count < settings.integration_max_attempts,
                )
                .order_by(IntegrationLog.id)
                .limit(50)
            )
        ).all()
        for row in rows:
            await retry_integration(session, row)
            processed += 1
    return processed


async def retry_loop(interval_seconds: float | None = None) -> None:
    """Бесконечный цикл фоновых повторов; вызывается задачей при старте приложения."""
    interval = interval_seconds or settings.integration_retry_seconds
    while True:
        try:
            await asyncio.sleep(interval)
            await retry_due_integrations()
        except asyncio.CancelledError:  # noqa: TRY302 — остановка приложения
            raise
        except Exception:  # noqa: BLE001 — цикл не должен останавливаться из-за одной ошибки
            logger.exception("Ошибка фонового повтора интеграций")


def ensure_sent(entry: IntegrationLog) -> None:
    """Преобразует статус записи журнала в HTTP-ответ маршрута (иначе выбрасывает HTTPException)."""
    if entry.status == IntegrationStatus.success.value:
        return
    if entry.status == IntegrationStatus.skipped.value:
        raise HTTPException(status_code=409, detail={"message": entry.error or "Интеграция не настроена", "integration_log_id": entry.id, "status": entry.status})
    raise HTTPException(
        status_code=502,
        detail={
            "message": "Внешняя система не подтвердила обмен; запись сохранена в журнале и будет повторена",
            "error": entry.error,
            "status_code": entry.status_code,
            "attempt_count": entry.attempt_count,
            "integration_log_id": entry.id,
            "status": entry.status,
        },
    )


# ---------- Входящий обмен ----------
async def log_inbound_failure(
    *,
    system: str,
    operation: str,
    payload: Any,
    entity_type: str | None,
    entity_id: Any,
    idempotency_key: str | None,
    error: str,
    status_code: int | None = None,
) -> IntegrationLog | None:
    """Записывает неудачный входящий документ отдельной транзакцией.

    При обработке с ошибкой транзакция запроса откатывается, поэтому запись о
    неудаче сохраняется в независимой сессии и не теряется.
    """
    try:
        async with session_scope() as session:
            entry = IntegrationLog(
                system=system,
                direction=IntegrationDirection.inbound.value,
                operation=operation,
                entity_type=entity_type,
                entity_id=str(entity_id) if entity_id is not None else None,
                status=IntegrationStatus.failed.value,
                request_payload=to_jsonable(payload),
                idempotency_key=normalize_key(idempotency_key),
                error=(error or "Ошибка обработки")[:2000],
                status_code=status_code,
                attempt_count=1,
                processed_at=datetime.now(timezone.utc),
            )
            session.add(entry)
            await session.flush()
            return entry
    except Exception:  # noqa: BLE001 — журналирование не должно маскировать исходную ошибку
        logger.exception("Не удалось записать неудачный входящий обмен в журнал")
        return None


async def receive_inbound(
    session: AsyncSession,
    *,
    system: str,
    operation: str,
    payload: Any,
    entity_type: str | None,
    entity_id: Any,
    idempotency_key: str | None,
    handler: Callable[[AsyncSession], Awaitable[dict[str, Any]]],
) -> tuple[IntegrationLog, dict[str, Any], bool]:
    """Обрабатывает входящий документ с идемпотентностью и журналированием.

    Возвращает (запись журнала, результат, признак повторной обработки).
    ``handler`` выполняет бизнес-обработку и возвращает словарь-ответ.
    """
    key = normalize_key(idempotency_key)
    if key:
        existing = await find_by_key(session, key, system)
        if existing is not None and existing.status == IntegrationStatus.success.value:
            return existing, existing.response_payload or {}, True
    entry = await create_log(
        session,
        system=system,
        direction=IntegrationDirection.inbound.value,
        operation=operation,
        request_payload=payload,
        entity_type=entity_type,
        entity_id=entity_id,
        idempotency_key=key,
    )
    try:
        result = await handler(session)
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
        await log_inbound_failure(
            system=system,
            operation=operation,
            payload=payload,
            entity_type=entity_type,
            entity_id=entity_id,
            idempotency_key=key,
            error=f"HTTP {exc.status_code}: {detail}",
            status_code=exc.status_code,
        )
        raise
    except Exception as exc:  # noqa: BLE001 — любая внутренняя ошибка фиксируется в журнале и пробрасывается
        await log_inbound_failure(
            system=system,
            operation=operation,
            payload=payload,
            entity_type=entity_type,
            entity_id=entity_id,
            idempotency_key=key,
            error=f"HTTP 500: {exc.__class__.__name__}: {exc}"[:2000],
            status_code=500,
        )
        raise
    entry.status = IntegrationStatus.success.value
    entry.status_code = 200
    entry.response_payload = to_jsonable(result)
    entry.processed_at = datetime.now(timezone.utc)
    await session.flush()
    return entry, result, False


__all__ = [
    "RETRY_BACKOFF_MINUTES",
    "SYSTEM_ENDPOINTS",
    "SuccessHandler",
    "http_client",
    "close_http_client",
    "endpoint_for",
    "register_success_handler",
    "apply_success_handler",
    "normalize_key",
    "find_by_key",
    "create_log",
    "api_replay",
    "attempt_send",
    "send_outbound",
    "retry_integration",
    "retry_due_integrations",
    "retry_loop",
    "ensure_sent",
    "log_inbound_failure",
    "receive_inbound",
]
