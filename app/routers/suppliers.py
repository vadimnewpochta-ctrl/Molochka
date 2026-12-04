"""Справочник поставщиков: регистрация, договоры, цены по сортам, история поставок, баланс."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import or_, select

from app.audit import client_ip, write_audit
from app.models import RawBatch, Supplier
from app.schemas.common import Message, Page
from app.schemas.suppliers import SupplierBalanceOut, SupplierCreate, SupplierOut, SupplierUpdate
from app.security import require_permission
from app.services import registry
from app.services.batches import supplier_balances, supplier_raw_history

from .deps import Db, Limit, Offset, page, paginate

router = APIRouter(prefix="/api/suppliers", tags=["Поставщики"])

Reader = Annotated[object, Depends(require_permission("suppliers:read"))]
Writer = Annotated[object, Depends(require_permission("suppliers:write"))]


@router.get("", response_model=Page[SupplierOut], summary="Реестр поставщиков")
async def list_suppliers(db: Db, user: Reader, q: str | None = Query(None, description="Поиск: название, УНП, номер договора"),
                         region: str | None = None, supplier_type: str | None = None, is_active: bool | None = None,
                         limit: Limit = 100, offset: Offset = 0):
    stmt = select(Supplier)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Supplier.name.ilike(like), Supplier.unp.ilike(like), Supplier.contract_number.ilike(like)))
    if region:
        stmt = stmt.where(Supplier.region == region)
    if supplier_type:
        stmt = stmt.where(Supplier.supplier_type == supplier_type)
    if is_active is not None:
        stmt = stmt.where(Supplier.is_active == is_active)
    total, rows = await paginate(db, stmt, limit, offset, [Supplier.is_active.desc(), Supplier.name])
    return page(total, rows)


@router.post("", response_model=SupplierOut, status_code=201, summary="Зарегистрировать поставщика")
async def create_supplier(request: Request, db: Db, data: SupplierCreate, user: Writer):
    return await registry.create_supplier(db, data, user, ip=client_ip(request))


@router.get("/{supplier_id}", response_model=SupplierOut, summary="Карточка поставщика")
async def get_supplier(db: Db, supplier_id: int, user: Reader):
    return await registry.get_supplier(db, supplier_id)


@router.put("/{supplier_id}", response_model=SupplierOut, summary="Изменить карточку (допускается частичное тело)")
async def update_supplier(request: Request, db: Db, supplier_id: int, data: SupplierUpdate, user: Writer):
    """Схема замены: незаполненные поля принимают текущие значения карточки."""
    supplier = await registry.get_supplier(db, supplier_id)
    old = {c: getattr(supplier, c) for c in ("name", "unp", "contract_number", "contract_date", "region", "supplier_type",
                                              "base_fat_percent", "base_protein_percent", "base_price_per_kg",
                                              "grade_prices", "surcharge_rates", "contacts", "is_active", "note")}
    changes = data.model_dump(exclude_unset=True)
    merged = {**old, **changes}
    result = await registry.update_supplier(db, supplier, SupplierUpdate(**merged), user, ip=client_ip(request))
    return result


@router.delete("/{supplier_id}", response_model=Message, summary="Деактивировать поставщика (без удаления истории)")
async def deactivate_supplier(request: Request, db: Db, supplier_id: int, user: Writer):
    supplier = await registry.get_supplier(db, supplier_id)
    if supplier.is_active:
        old = {"is_active": True}
        supplier.is_active = False
        await db.flush()
        await write_audit(session=db, user=user, action="supplier.deactivate", entity_type="suppliers", entity_id=supplier.id,
                          old_value=old, new_value={"is_active": False}, ip_address=client_ip(request))
    return Message(message=f"Поставщик «{supplier.name}» деактивирован", id=supplier.id)


@router.post("/{supplier_id}/restore", response_model=SupplierOut, summary="Снова активировать поставщика")
async def restore_supplier(request: Request, db: Db, supplier_id: int, user: Writer):
    supplier = await registry.get_supplier(db, supplier_id)
    if not supplier.is_active:
        supplier.is_active = True
        await db.flush()
        await write_audit(session=db, user=user, action="supplier.restore", entity_type="suppliers", entity_id=supplier.id,
                          old_value={"is_active": False}, new_value={"is_active": True}, ip_address=client_ip(request))
    return supplier


@router.get("/{supplier_id}/batches", response_model=Page, summary="История поставок поставщика")
async def supplier_batches(db: Db, supplier_id: int, user: Reader, limit: int = Query(50, ge=1, le=500)):
    await registry.get_supplier(db, supplier_id)
    rows = await supplier_raw_history(db, supplier_id, limit=limit)
    from app.schemas.batches import BatchOut
    return page(len(rows), [BatchOut.model_validate(r) for r in rows])


@router.get("/{supplier_id}/balance", response_model=SupplierBalanceOut, summary="Начислено / оплачено / долг поставщика")
async def supplier_balance(db: Db, supplier_id: int, user: Reader):
    await registry.get_supplier(db, supplier_id)
    rows = await supplier_balances(db, supplier_id=supplier_id)
    row = rows[0] if rows else {"supplier_id": supplier_id, "supplier_name": (await registry.get_supplier(db, supplier_id)).name,
                                "accrued_amount": 0, "paid_amount": 0, "debt_amount": 0}
    return SupplierBalanceOut.model_validate(row)
