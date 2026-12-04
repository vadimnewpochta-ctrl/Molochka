"""Маршруты интеграций: 1С (двусторонний обмен), счётчики, лаборатория, склад, журнал."""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import client_ip
from app.config import settings
from app.db import get_db
from app.integrations.base import (
    ensure_sent,
    retry_integration,
)
from app.integrations.counters import fetch_counter_weights
from app.integrations.lab import receive_lab_results
from app.integrations.one_c import receive_from_1c, send_acceptance_to_1c, send_batch_to_1c, send_supplier_to_1c, system_user
from app.integrations.warehouse import send_to_warehouse
from app.models import IntegrationLog, Supplier, User
from app.models.enums import IntegrationDirection
from app.routers.deps import Db, Limit, Offset, idempotency_key, page, paginate
from app.schemas.misc import IntegrationLogOut, OneCInbound, OneCSendOut
from app.schemas.common import Page
from app.security import get_current_user, has_permission, require_permission
from app.services import batches as bsvc

router = APIRouter(prefix="/api/integrations", tags=["Интеграции"])
log_router = APIRouter(prefix="/api/integration-log", tags=["Журнал интеграции"], include_in_schema=False)

_integration_bearer = HTTPBearer(auto_error=False)


async def integration_actor(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_integration_bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Авторизация обмена: Bearer JWT, cookie-сессия пользователя (право integrations:write)
    или заголовок X-Integration-Token для машинного обмена."""
    if credentials and credentials.scheme.lower() == "bearer":
        user = await get_current_user(request, credentials, db)
        if not await has_permission(db, user.role, "integrations:write"):
            raise HTTPException(status_code=403, detail="Недостаточно прав: требуется 'integrations:write'")
        return user

    # Cookie-сессия веб-интерфейса (кнопки «Отправить в 1С» / «Передать на склад»).
    from app.security import SESSION_COOKIE, _load_user_by_token

    cookie_token = request.cookies.get(SESSION_COOKIE)
    if cookie_token:
        cookie_user = await _load_user_by_token(db, cookie_token)
        if cookie_user is not None:
            if not await has_permission(db, cookie_user.role, "integrations:write"):
                raise HTTPException(status_code=403, detail="Недостаточно прав: требуется 'integrations:write'")
            return cookie_user

    token = request.headers.get("X-Integration-Token", "").strip()
    if settings.integration_token and token == settings.integration_token:
        actor = await system_user(db)
        if actor is None:
            raise HTTPException(status_code=500, detail="Нет активного пользователя для интеграции")
        return actor
    raise HTTPException(
        status_code=401,
        detail="Требуется Bearer JWT с правом 'integrations:write', вход в интерфейсе или заголовок X-Integration-Token",
        headers={"WWW-Authenticate": "Bearer"},
    )


Actor = Annotated[User, Depends(integration_actor)]
Reader = Annotated[object, Depends(require_permission("integrations:read"))]


# ---------- 1С: исходящие ----------
@router.post("/1c/send/{batch_id}", response_model=OneCSendOut, summary="Отправить партию в 1С")
async def send_batch_1c(request: Request, db: Db, user: Actor, batch_id: int):
    batch = await bsvc.get_batch(db, batch_id)
    key = idempotency_key(request)
    entry = await send_batch_to_1c(db, batch, user=user, ip=client_ip(request), idempotency_key=key)
    ensure_sent(entry)
    return OneCSendOut.model_validate(entry)


@router.post("/1c/send/acceptance/{batch_id}", response_model=OneCSendOut, summary="Отправить акт приёмки в 1С")
async def send_acceptance_1c(request: Request, db: Db, user: Actor, batch_id: int):
    batch = await bsvc.get_batch(db, batch_id)
    if batch.acceptance is None:
        raise HTTPException(status_code=409, detail="У партии нет акта приёмки")
    key = idempotency_key(request)
    entry = await send_acceptance_to_1c(db, batch.acceptance, user=user, ip=client_ip(request), idempotency_key=key)
    ensure_sent(entry)
    return OneCSendOut.model_validate(entry)


@router.post("/1c/send/supplier/{supplier_id}", response_model=OneCSendOut, summary="Синхронизировать поставщика с 1С")
async def send_supplier_1c(request: Request, db: Db, user: Actor, supplier_id: int):
    supplier = await db.get(Supplier, supplier_id)
    if supplier is None:
        raise HTTPException(status_code=404, detail="Поставщик не найден")
    key = idempotency_key(request)
    entry = await send_supplier_to_1c(db, supplier, user=user, ip=client_ip(request), idempotency_key=key)
    ensure_sent(entry)
    return OneCSendOut.model_validate(entry)


# ---------- 1С: входящие ----------
@router.post("/1c/receive", summary="Принять документ из 1С")
async def receive_1c(request: Request, db: Db, user: Actor, doc: OneCInbound):
    key = idempotency_key(request)
    entry, result = await receive_from_1c(db, doc, user=user, ip=client_ip(request), idempotency_key=key)
    return {"result": result, "integration_log_id": entry.id, "replayed": result.get("replayed", False)}


# ---------- Счётчики ----------
@router.post("/counters/fetch", summary="Импорт весов со счётчиков")
async def counters_fetch(request: Request, db: Db, user: Actor):
    key = idempotency_key(request)
    return await fetch_counter_weights(db, user=user, ip=client_ip(request), idempotency_key=key)


# ---------- Лабораторное оборудование ----------
@router.post("/lab/results", summary="Приём результатов лаборатории")
async def lab_results(request: Request, db: Db, user: Actor, payload: dict):
    key = idempotency_key(request)
    entry, result, replayed = await receive_lab_results(db, payload, user=user, ip=client_ip(request), idempotency_key=key)
    return {"result": result, "integration_log_id": entry.id, "replayed": replayed}


# ---------- Склад ----------
@router.post("/warehouse/send/{batch_id}", response_model=OneCSendOut, summary="Передать партию на склад")
async def warehouse_send(request: Request, db: Db, user: Actor, batch_id: int):
    batch = await bsvc.get_batch(db, batch_id)
    key = idempotency_key(request)
    entry = await send_to_warehouse(db, batch, user=user, ip=client_ip(request), idempotency_key=key)
    ensure_sent(entry)
    return OneCSendOut.model_validate(entry)


# ---------- Статус интеграций ----------
@router.get("/status", summary="Статус и настройки интеграций")
async def integrations_status(db: Db, user: Reader):
    """Текущие URL и количество ошибочных обменов (без раскрытия токенов)."""
    from sqlalchemy import func
    failed_count_stmt = select(IntegrationLog).where(
        IntegrationLog.direction == IntegrationDirection.outbound.value,
        IntegrationLog.status == "failed",
    )
    failed_count = int(await db.scalar(select(func.count()).select_from(failed_count_stmt.subquery())) or 0)
    return {
        "1c": {"url": settings.one_c_url, "failed_count": failed_count},
        "counters": {"url": settings.counters_url},
        "warehouse": {"url": settings.warehouse_url},
        "lab": {"url": None},
    }


# ---------- Журнал интеграции ----------
@log_router.get("", response_model=Page[IntegrationLogOut], summary="Журнал интеграций")
async def list_integration_log(
    db: Db,
    user: Reader,
    system: str | None = Query(default=None),
    direction: str | None = Query(default=None),
    status_: str | None = Query(default=None, alias="status"),
    entity_type: str | None = Query(default=None),
    date_from_: date | None = Query(default=None, alias="date_from"),
    date_to_: date | None = Query(default=None, alias="date_to"),
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[IntegrationLogOut]:
    from sqlalchemy import or_
    stmt = select(IntegrationLog)
    if system:
        stmt = stmt.where(IntegrationLog.system == system)
    if direction:
        stmt = stmt.where(IntegrationLog.direction == direction)
    if status_:
        stmt = stmt.where(IntegrationLog.status == status_)
    if entity_type:
        stmt = stmt.where(IntegrationLog.entity_type == entity_type)
    if date_from_:
        stmt = stmt.where(IntegrationLog.created_at >= datetime.combine(date_from_, datetime.min.time(), tzinfo=settings.tz))
    if date_to_:
        stmt = stmt.where(IntegrationLog.created_at <= datetime.combine(date_to_, datetime.max.time(), tzinfo=settings.tz))
    total, rows = await paginate(db, stmt, limit, offset, (IntegrationLog.created_at.desc(), IntegrationLog.id.desc()))
    return page(total, [IntegrationLogOut.model_validate(r) for r in rows])


@log_router.get("/{log_id}", response_model=IntegrationLogOut, summary="Запись журнала")
async def get_integration_log(db: Db, user: Reader, log_id: int):
    entry = await db.get(IntegrationLog, log_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Запись журнала не найдена")
    return IntegrationLogOut.model_validate(entry)


@log_router.post("/{log_id}/resend", response_model=IntegrationLogOut, summary="Ручной повтор обмена")
async def resend_integration(request: Request, db: Db, user: Actor, log_id: int):
    entry = await db.get(IntegrationLog, log_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Запись журнала не найдена")
    entry = await retry_integration(db, entry, user=user, ip=client_ip(request))
    return IntegrationLogOut.model_validate(entry)