"""Маршруты продукции и прослеживаемости: партии готовой продукции, связь с сырьём."""
from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import joinedload

from app.audit import client_ip
from app.models import ProductBatch, RawBatch, RawBatchProductBatch
from app.routers.deps import Db, export_response, page
from app.schemas.misc import ProductBatchCreate, ProductBatchOut, RawBatchLinkIn, ReportFilters
from app.schemas.common import Message, Page
from app.security import require_permission
from app.services import batches as bsvc

router = APIRouter(prefix="/api/products-batches", tags=["Продукция и прослеживаемость"])

Reader = Annotated[object, Depends(require_permission("production:read"))]
Writer = Annotated[object, Depends(require_permission("production:write"))]


@router.get("", response_model=Page[ProductBatchOut], summary="Список партий готовой продукции")
async def list_product_batches(
    db: Db,
    user: Reader,
    production_date_from: date | None = Query(default=None, alias="date_from"),
    production_date_to: date | None = Query(default=None, alias="date_to"),
    q: str | None = Query(default=None, max_length=100),
    limit: int = 50,
    offset: int = 0,
) -> Page[ProductBatchOut]:
    limit = max(1, min(int(limit), 1000))
    offset = max(0, int(offset))
    stmt = select(ProductBatch)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(ProductBatch.batch_number.ilike(like) | ProductBatch.product_name.ilike(like))
    if production_date_from:
        stmt = stmt.where(ProductBatch.production_date >= production_date_from)
    if production_date_to:
        stmt = stmt.where(ProductBatch.production_date <= production_date_to)
    from sqlalchemy import func
    total = int(await db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = list((await db.scalars(stmt.order_by(ProductBatch.production_date.desc(), ProductBatch.id.desc()).offset(offset).limit(limit))).all())
    return page(total, [ProductBatchOut.model_validate(r) for r in rows])


@router.post("", response_model=ProductBatchOut, status_code=201, summary="Регистрация партии готовой продукции")
async def create_product_batch(request: Request, db: Db, user: Writer, data: ProductBatchCreate):
    pb = await bsvc.product_batch_create(db, data, user, client_ip(request))
    return ProductBatchOut.model_validate(pb)


@router.get("/{product_batch_id}", response_model=ProductBatchOut, summary="Партия готовой продукции")
async def get_product_batch(db: Db, user: Reader, product_batch_id: int):
    pb = await db.get(ProductBatch, product_batch_id)
    if pb is None:
        raise HTTPException(status_code=404, detail="Партия продукции не найдена")
    return ProductBatchOut.model_validate(pb)


@router.post("/{product_batch_id}/raw-batches", response_model=Message, summary="Привязка сырьевых партий")
async def link_raw_batches(request: Request, db: Db, user: Writer, product_batch_id: int, data: list[RawBatchLinkIn]):
    pb = await db.get(ProductBatch, product_batch_id)
    if pb is None:
        raise HTTPException(status_code=404, detail="Партия продукции не найдена")
    for item in data:
        rb = await db.get(RawBatch, item.raw_batch_id)
        if rb is None:
            raise HTTPException(status_code=404, detail=f"Сырьевая партия {item.raw_batch_id} не найдена")
        existing = await db.scalar(
            select(RawBatchProductBatch)
            .where(RawBatchProductBatch.raw_batch_id == item.raw_batch_id, RawBatchProductBatch.product_batch_id == product_batch_id)
        )
        if existing is None:
            db.add(RawBatchProductBatch(raw_batch_id=item.raw_batch_id, product_batch_id=product_batch_id))
    await db.flush()
    return Message(message="Сырьевые партии привязаны", id=product_batch_id)


@router.get("/traceability/{raw_batch_id}", summary="Прослеживаемость: сырьё → продукция")
async def traceability_endpoint(
    db: Db,
    user: Reader,
    raw_batch_id: int,
    format: str = Query(default="json", pattern=r"^(json|pdf|excel)$"),
):
    """Отчёт прослеживаемости: по сырьевой партии — все партии продукции, куда она ушла."""
    result = await bsvc.traceability(db, raw_batch_id)
    if format == "json":
        return JSONResponse(content=result)
    from app.reports.queries import build_report
    from app.reports.render import render_excel, render_pdf
    data = await build_report(db, "traceability", ReportFilters())
    if format == "excel":
        return export_response(render_excel(data), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                               f"traceability_{raw_batch_id}.xlsx")
    return export_response(render_pdf(data), "application/pdf", f"traceability_{raw_batch_id}.pdf")