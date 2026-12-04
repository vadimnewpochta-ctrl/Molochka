"""Сервисная запись в журнал аудита (append-only)."""
from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, User


def to_jsonable(value: Any) -> Any:
    """Приводит объекты SQLAlchemy/Decimal/datetime к JSON-совместимому виду."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [to_jsonable(v) for v in value]
    if hasattr(value, "value") and isinstance(getattr(value, "value"), (str, int)):  # Enum
        return value.value
    if hasattr(value, "__table__"):  # модель SQLAlchemy → словарь колонок
        return {c.key: to_jsonable(getattr(value, c.key)) for c in value.__table__.columns}
    return str(value)


def diff_values(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """Возвращает только изменившиеся поля (для компактной записи аудита)."""
    changed = {k: {"old": to_jsonable(old.get(k)), "new": to_jsonable(new.get(k))}
               for k in set(old) | set(new) if to_jsonable(old.get(k)) != to_jsonable(new.get(k))}
    return changed


async def write_audit(
    session: AsyncSession,
    *,
    user: User | None,
    action: str,
    entity_type: str,
    entity_id: Any,
    old_value: Any = None,
    new_value: Any = None,
    ip_address: str | None = None,
) -> AuditLog:
    """Добавляет запись в audit_log. Не коммитит — фиксация в транзакции вызывающего кода."""
    entry = AuditLog(
        user_id=user.id if user else None,
        user_login=user.login if user else None,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id),
        old_value=json.loads(json.dumps(to_jsonable(old_value), ensure_ascii=False)) if old_value is not None else None,
        new_value=json.loads(json.dumps(to_jsonable(new_value), ensure_ascii=False)) if new_value is not None else None,
        ip_address=ip_address,
    )
    session.add(entry)
    await session.flush()
    return entry


def client_ip(request) -> str | None:
    """IP клиента (учитывается reverse-proxy заголовок X-Forwarded-For)."""
    forwarded = request.headers.get("x-forwarded-for") if request else None
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    return request.client.host if request and request.client else None
