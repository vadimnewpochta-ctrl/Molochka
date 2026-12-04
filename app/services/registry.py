"""Сервисы справочников: поставщики, пользователи, версии норм качества.

Все изменения сопровождаются записью в журнал аудита (старое/новое значение)."""
from __future__ import annotations

from typing import Any

from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import diff_values, write_audit
from app.models import QualityNorms, RolePermission, Supplier, User
from app.models.enums import UserRole
from app.schemas import NormsIn, NormsUpdate, SupplierCreate, SupplierUpdate, UserCreate, UserUpdate
from app.security import hash_password

from .batches import snapshot

__all__ = [
    "create_supplier",
    "update_supplier",
    "get_supplier",
    "create_user",
    "update_user",
    "set_role_permissions",
    "create_norms",
    "update_norms",
]


# ---------- Поставщики ----------
async def get_supplier(session: AsyncSession, supplier_id: int) -> Supplier:
    supplier = await session.get(Supplier, supplier_id)
    if supplier is None:
        raise HTTPException(status_code=404, detail="Поставщик не найден")
    return supplier


def _supplier_integrity_error(exc: IntegrityError) -> HTTPException:
    return HTTPException(status_code=409, detail="Поставщик с таким УНП уже зарегистрирован")


async def create_supplier(session: AsyncSession, data: SupplierCreate, user: User, ip: str | None = None) -> Supplier:
    supplier = Supplier(
        name=data.name.strip(),
        unp=data.unp,
        contract_number=data.contract_number,
        contract_date=data.contract_date,
        region=data.region,
        supplier_type=data.supplier_type,
        base_fat_percent=data.base_fat_percent,
        base_protein_percent=data.base_protein_percent,
        base_price_per_kg=data.base_price_per_kg,
        grade_prices=data.grade_prices,
        surcharge_rates=data.surcharge_rates,
        contacts=data.contacts,
        is_active=data.is_active,
        note=data.note,
    )
    session.add(supplier)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise _supplier_integrity_error(exc) from exc
    await write_audit(session, user=user, action="supplier.create", entity_type="suppliers", entity_id=supplier.id,
                      new_value=snapshot(supplier), ip_address=ip)
    return supplier


async def update_supplier(session: AsyncSession, supplier: Supplier, data: SupplierUpdate, user: User, ip: str | None = None) -> Supplier:
    old = snapshot(supplier)
    changes = data.model_dump(exclude_unset=True, exclude_none=True)
    for field, value in changes.items():
        setattr(supplier, field, value)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise _supplier_integrity_error(exc) from exc
    await write_audit(session, user=user, action="supplier.update", entity_type="suppliers", entity_id=supplier.id,
                      old_value=old, new_value=diff_values(old, snapshot(supplier)), ip_address=ip)
    return supplier


# ---------- Пользователи и права ----------
async def create_user(session: AsyncSession, data: UserCreate, user: User, ip: str | None = None) -> User:
    created = User(
        login=data.login.strip(),
        password_hash=hash_password(data.password),
        full_name=data.full_name.strip(),
        role=data.role,
        is_active=data.is_active,
    )
    session.add(created)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail="Пользователь с таким логином уже существует") from exc
    await write_audit(session, user=user, action="user.create", entity_type="users", entity_id=created.id,
                      new_value={"login": created.login, "full_name": created.full_name, "role": created.role.value}, ip_address=ip)
    return created


async def update_user(session: AsyncSession, target: User, data: UserUpdate, user: User, ip: str | None = None) -> User:
    if target.id == user.id and data.role is not None and data.role != target.role:
        raise HTTPException(status_code=409, detail="Нельзя изменить роль собственной учётной записи")
    if target.id == user.id and data.is_active is False:
        raise HTTPException(status_code=409, detail="Нельзя деактивировать собственную учётную запись")
    old = {"full_name": target.full_name, "role": target.role, "is_active": target.is_active, "password": "***"}
    changes = data.model_dump(exclude_unset=True, exclude_none=True)
    password_changed = bool(changes.get("password"))
    if password_changed:
        target.password_hash = hash_password(changes.pop("password"))
    for field, value in changes.items():
        setattr(target, field, value)
    await session.flush()
    await write_audit(session, user=user, action="user.update", entity_type="users", entity_id=target.id,
                      old_value=old, new_value={"full_name": target.full_name, "role": target.role, "is_active": target.is_active,
                                                "password_changed": password_changed}, ip_address=ip)
    return target


async def set_role_permissions(session: AsyncSession, role: str, permissions: list[str], user: User, ip: str | None = None) -> None:
    """Заменяет набор разрешений роли (кроме «admin» — у администратора полный доступ)."""
    if role not in {r.value for r in UserRole}:
        raise HTTPException(status_code=404, detail="Роль не найдена")
    if role == UserRole.admin.value:
        raise HTTPException(status_code=409, detail="У администратора полный доступ, состав разрешений не изменяется")
    existing = {p.permission for p in (await session.scalars(select(RolePermission).where(RolePermission.role == role))).all()}
    old = sorted(existing)
    for permission in sorted(set(permissions) - existing):
        session.add(RolePermission(role=role, permission=permission))
    for permission in sorted(existing - set(permissions)):
        await session.execute(delete(RolePermission).where(RolePermission.role == role, RolePermission.permission == permission))
    await session.flush()
    await write_audit(session, user=user, action="role.permissions", entity_type="role_permissions", entity_id=role,
                      old_value={"permissions": old}, new_value={"permissions": sorted(set(permissions))}, ip_address=ip)


# ---------- Версии норм качества ----------
async def create_norms(session: AsyncSession, data: NormsIn, user: User, ip: str | None = None) -> QualityNorms:
    norms = QualityNorms(name=data.name, document=data.document, effective_from=data.effective_from,
                         effective_to=data.effective_to, is_active=True, norms=data.norms)
    session.add(norms)
    await session.flush()
    await write_audit(session, user=user, action="norms.create", entity_type="quality_norms", entity_id=norms.id,
                      new_value={"name": norms.name, "document": norms.document, "effective_from": norms.effective_from.isoformat()}, ip_address=ip)
    return norms


async def update_norms(session: AsyncSession, norms: QualityNorms, data: NormsUpdate, user: User, ip: str | None = None) -> QualityNorms:
    old = {"name": norms.name, "effective_from": norms.effective_from, "effective_to": norms.effective_to, "is_active": norms.is_active, "norms": norms.norms}
    changes: dict[str, Any] = data.model_dump(exclude_unset=True, exclude_none=True)
    for field, value in changes.items():
        setattr(norms, field, value)
    await session.flush()
    await write_audit(session, user=user, action="norms.update", entity_type="quality_norms", entity_id=norms.id,
                      old_value=old, new_value=changes, ip_address=ip)
    return norms
