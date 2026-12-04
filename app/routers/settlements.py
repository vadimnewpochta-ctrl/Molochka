"""Маршруты взаиморасчётов с поставщиками: платежи, сальдо, отчёт-сверка."""
from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import select

from app.audit import client_ip, write_audit
from app.models import Settlement
from app.routers.deps import Db, Limit, Offset, apply_filters, date_from, date_to, export_response, page, paginate
from app.schemas.misc import ReportFilters, SettlementCreate, SettlementOut, SettlementSummaryRow, SettlementUpdate
from app.schemas.common import Message, Page
from app.reports.queries import build_report
from app.reports.render import render_excel, render_pdf, report_json
from app.security import require_permission
from app.services import batches as bsvc

router = APIRouter(prefix="/api/settlements", tags=["Взаиморасчёты"])

Reader = Annotated[object, Depends(require_permission("settlements:read"))]
Writer = Annotated[object, Depends(require_permission("settlements:write"))]


@router.get("", response_model=Page[SettlementOut], summary="Список платежей")
async def list_settlements(
    db: Db,
    user: Reader,
    supplier_id: int | None = Query(default=None),
    period: str | None = Query(default=None, description="YYYY-MM"),
    date_from_: date | None = Query(default=None, alias="date_from"),
    date_to_: date | None = Query(default=None, alias="date_to"),
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[SettlementOut]:
    stmt = select(Settlement)
    stmt = apply_filters(
        stmt,
        Settlement.supplier_id == supplier_id if supplier_id is not None else None,
        Settlement.period == period if period else None,
        date_from(date_from_, Settlement.payment_date),
        date_to(date_to_, Settlement.payment_date),
    )
    total, rows = await paginate(db, stmt, limit, offset, (Settlement.payment_date.desc(), Settlement.id.desc()))
    return page(total, [SettlementOut.model_validate(r) for r in rows])


@router.post("", response_model=SettlementOut, status_code=201, summary="Регистрация платежа")
async def create_settlement(request: Request, db: Db, user: Writer, data: SettlementCreate):
    st = await bsvc.settle_upsert(db, data, user, client_ip(request))
    return SettlementOut.model_validate(st)


@router.put("/{settlement_id}", response_model=SettlementOut, summary="Изменение платежа")
async def update_settlement(request: Request, db: Db, user: Writer, settlement_id: int, data: SettlementUpdate):
    from app.services.batches import snapshot
    st = await db.get(Settlement, settlement_id)
    if st is None:
        raise HTTPException(status_code=404, detail="Запись взаиморасчёта не найдена")
    old = snapshot(st)
    changes = data.model_dump(exclude_unset=True)
    for key, value in changes.items():
        if value is not None:
            setattr(st, key, value)
    if "paid_amount" in changes or "accrued_amount" in changes:
        st.debt_amount = (st.accrued_amount or 0) - (st.paid_amount or 0)
    await db.flush()
    await write_audit(db, user=user, action="settlement.update", entity_type="settlements", entity_id=st.id,
                      old_value=old, new_value=snapshot(st), ip_address=client_ip(request))
    return SettlementOut.model_validate(st)


@router.delete("/{settlement_id}", response_model=Message, summary="Удаление платежа")
async def delete_settlement(request: Request, db: Db, user: Writer, settlement_id: int):
    from app.services.batches import snapshot
    st = await db.get(Settlement, settlement_id)
    if st is None:
        raise HTTPException(status_code=404, detail="Запись взаиморасчёта не найдена")
    old = snapshot(st)
    await db.delete(st)
    await db.flush()
    await write_audit(db, user=user, action="settlement.delete", entity_type="settlements", entity_id=settlement_id,
                      old_value=old, ip_address=client_ip(request))
    return Message(message="Запись взаиморасчёта удалена", id=settlement_id)


@router.get("/summary", response_model=list[SettlementSummaryRow], summary="Сальдо по поставщикам")
async def settlements_summary(
    db: Db,
    user: Reader,
    supplier_id: int | None = Query(default=None),
    period: str | None = Query(default=None, description="YYYY-MM"),
):
    rows = await bsvc.supplier_balances(db, supplier_id=supplier_id, period=period)
    return [SettlementSummaryRow(**r) for r in rows]


@router.get("/summary/report", response_class=Response, summary="Отчёт-сверка (JSON/Excel/PDF)")
async def settlements_report(
    db: Db,
    user: Reader,
    format: str = Query(default="json", pattern=r"^(json|excel|pdf)$"),
    supplier_id: int | None = Query(default=None),
    period: str | None = Query(default=None),
    date_from_: date | None = Query(default=None, alias="date_from"),
    date_to_: date | None = Query(default=None, alias="date_to"),
):
    filters = ReportFilters(supplier_id=supplier_id, period=period, date_from=date_from_, date_to=date_to_)
    data = await build_report(db, "settlements", filters)
    if format == "json":
        return report_json(data)
    if format == "excel":
        return export_response(render_excel(data), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                               f"settlements_{date.today().isoformat()}.xlsx")
    return export_response(render_pdf(data), "application/pdf", f"settlements_{date.today().isoformat()}.pdf")