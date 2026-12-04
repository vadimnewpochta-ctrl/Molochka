"""Маршрут журнала аудита: только чтение (таблица append-only)."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from app.models import AuditLog
from app.routers.deps import Db, Limit, Offset, apply_filters, date_from, date_to, page, paginate
from app.schemas.misc import AuditLogOut
from app.schemas.common import Page
from app.security import require_permission
from typing import Annotated

router = APIRouter(prefix="/api/audit", tags=["Аудит"])

Reader = Annotated[object, Depends(require_permission("audit:read"))]


@router.get("", response_model=Page[AuditLogOut], summary="Журнал аудита")
async def list_audit(
    db: Db,
    user: Reader,
    user_id: int | None = Query(default=None),
    action: str | None = Query(default=None),
    entity_type: str | None = Query(default=None),
    entity_id: str | None = Query(default=None),
    date_from_: date | None = Query(default=None, alias="date_from"),
    date_to_: date | None = Query(default=None, alias="date_to"),
    limit: Limit = 100,
    offset: Offset = 0,
) -> Page[AuditLogOut]:
    """Только для чтения: запись в audit_log невозможна (триггер append-only)."""
    stmt = select(AuditLog)
    stmt = apply_filters(
        stmt,
        AuditLog.user_id == user_id if user_id is not None else None,
        AuditLog.action == action if action else None,
        AuditLog.entity_type == entity_type if entity_type else None,
        AuditLog.entity_id == entity_id if entity_id else None,
        date_from(date_from_, AuditLog.created_at),
        date_to(date_to_, AuditLog.created_at),
    )
    total, rows = await paginate(db, stmt, limit, offset, (AuditLog.created_at.desc(), AuditLog.id.desc()))
    return page(total, [AuditLogOut.model_validate(r) for r in rows])