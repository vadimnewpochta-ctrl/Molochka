"""Маршруты версионированных норм качества (СТБ 1598-2006)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select

from app.audit import client_ip
from app.models import QualityNorms
from app.routers.deps import Db, Limit, Offset, page, paginate
from app.schemas.misc import NormsIn, NormsOut, NormsUpdate
from app.schemas.common import Page
from app.security import require_permission
from app.services import registry as svc
from typing import Annotated

router = APIRouter(prefix="/api/norms", tags=["Нормы качества"])

Reader = Annotated[object, Depends(require_permission("norms:read"))]
Writer = Annotated[object, Depends(require_permission("norms:write"))]


@router.get("", response_model=Page[NormsOut], summary="Список версий норм")
async def list_norms(db: Db, user: Reader, limit: Limit = 50, offset: Offset = 0):
    stmt = select(QualityNorms)
    total, rows = await paginate(db, stmt, limit, offset, (QualityNorms.effective_from.desc(), QualityNorms.id.desc()))
    return page(total, [NormsOut.model_validate(r) for r in rows])


@router.post("", response_model=NormsOut, status_code=201, summary="Создать версию норм")
async def create_norms(request: Request, db: Db, user: Writer, data: NormsIn):
    norms = await svc.create_norms(db, data, user, client_ip(request))
    return NormsOut.model_validate(norms)


@router.get("/active", response_model=NormsOut, summary="Действующая версия норм")
async def active_norms(db: Db, user: Reader):
    from datetime import date
    stmt = (
        select(QualityNorms)
        .where(QualityNorms.is_active.is_(True))
        .order_by(QualityNorms.effective_from.desc())
    )
    norms = await db.scalar(stmt)
    if norms is None:
        raise HTTPException(status_code=404, detail="Действующая версия норм не найдена")
    return NormsOut.model_validate(norms)


@router.get("/{norms_id}", response_model=NormsOut, summary="Версия норм")
async def get_norms(db: Db, user: Reader, norms_id: int):
    norms = await db.get(QualityNorms, norms_id)
    if norms is None:
        raise HTTPException(status_code=404, detail="Версия норм не найдена")
    return NormsOut.model_validate(norms)


@router.put("/{norms_id}", response_model=NormsOut, summary="Изменить версию норм")
async def put_norms(request: Request, db: Db, user: Writer, norms_id: int, data: NormsUpdate):
    norms = await db.get(QualityNorms, norms_id)
    if norms is None:
        raise HTTPException(status_code=404, detail="Версия норм не найдена")
    norms = await svc.update_norms(db, norms, data, user, client_ip(request))
    return NormsOut.model_validate(norms)