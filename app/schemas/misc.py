"""Схемы: взаиморасчёты, интеграции, аудит, нормы, продукция, отчёты."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import OrmModel


# ---------- Взаиморасчёты ----------
class SettlementCreate(BaseModel):
    supplier_id: int
    period: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$", description="Период YYYY-MM")
    payment_date: date
    doc_number: str = Field(min_length=1, max_length=64, description="Номер платёжного документа")
    accrued_amount: Decimal = Field(ge=0)
    paid_amount: Decimal = Field(default=Decimal(0), ge=0)
    note: str | None = None


class SettlementUpdate(BaseModel):
    payment_date: date | None = None
    doc_number: str | None = Field(default=None, min_length=1, max_length=64)
    accrued_amount: Decimal | None = Field(default=None, ge=0)
    paid_amount: Decimal | None = Field(default=None, ge=0)
    note: str | None = None


class SettlementOut(OrmModel):
    id: int
    supplier_id: int
    period: str
    payment_date: date
    doc_number: str
    accrued_amount: Decimal
    paid_amount: Decimal
    debt_amount: Decimal
    note: str | None
    created_at: datetime


class SettlementSummaryRow(OrmModel):
    supplier_id: int
    supplier_name: str
    period: str = ""
    accrued_amount: Decimal
    paid_amount: Decimal
    debt_amount: Decimal


# ---------- Интеграции ----------
class IntegrationLogOut(OrmModel):
    id: int
    system: str
    direction: str
    operation: str
    entity_type: str | None
    entity_id: str | None
    status: str
    status_code: int | None
    error: str | None
    idempotency_key: str | None
    attempt_count: int
    request_payload: dict[str, Any] | None
    response_payload: dict[str, Any] | None
    created_at: datetime
    processed_at: datetime | None
    next_retry_at: datetime | None


class OneCInbound(BaseModel):
    """Входящий документ из 1С «ЮИ:Молокозавод → Заготовка молока»."""

    type: str = Field(pattern=r"^(batch|acceptance|supplier|settlement|product_batch)$")
    external_id: str = Field(min_length=1, max_length=64, description="GUID документа в 1С")
    data: dict[str, Any]
    key: str | None = Field(default=None, description="Ключ идемпотентности (если не задан заголовок Idempotency-Key)")


class OneCSendOut(OrmModel):
    """Результат передачи документа во внешнюю систему (читается из журнала интеграции)."""

    id: int
    system: str
    status: str
    status_code: int | None
    error: str | None
    attempt_count: int
    response_payload: dict[str, Any] | None


# ---------- Аудит ----------
class AuditLogOut(OrmModel):
    id: int
    user_id: int | None
    user_login: str | None
    action: str
    entity_type: str
    entity_id: str
    old_value: dict[str, Any] | None
    new_value: dict[str, Any] | None
    ip_address: str | None
    created_at: datetime


# ---------- Нормы ----------
class NormsIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    document: str = Field(default="СТБ 1598-2006", max_length=64)
    effective_from: date
    effective_to: date | None = None
    norms: dict[str, Any] = Field(description="{'grades': [...], 'criteria': {сорт: {критерий: предел}}, 'mandatory': {...}}")


class NormsUpdate(BaseModel):
    name: str | None = None
    document: str | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    is_active: bool | None = None
    norms: dict[str, Any] | None = None


class NormsOut(OrmModel):
    id: int
    name: str
    document: str
    effective_from: date
    effective_to: date | None
    is_active: bool
    norms: dict[str, Any]


# ---------- Продукция (прослеживаемость) ----------
class ProductBatchCreate(BaseModel):
    batch_number: str = Field(min_length=1, max_length=64)
    product_name: str = Field(min_length=1, max_length=255)
    production_date: date
    line: str | None = Field(default=None, max_length=64)
    quantity_kg: Decimal = Field(gt=0)
    external_id: str | None = None
    extra: dict[str, Any] | None = None
    raw_batch_ids: list[int] = Field(default_factory=list, description="Сырьевые партии, из которых выработана продукция")


class ProductBatchOut(OrmModel):
    id: int
    batch_number: str
    product_name: str
    production_date: date
    line: str | None
    quantity_kg: Decimal
    external_id: str | None
    extra: dict[str, Any] | None
    raw_batch_ids: list[int] = []
    created_at: datetime


class RawBatchLinkIn(BaseModel):
    raw_batch_id: int
    quantity_kg: Decimal | None = Field(default=None, gt=0)


# ---------- Отчёты ----------
class ReportFilters(BaseModel):
    date_from: date | None = None
    date_to: date | None = None
    supplier_id: int | None = None
    grade: str | None = None
    region: str | None = None
    period: str | None = Field(default=None, description="YYYY-MM для взаиморасчётов")


__all__ = [
    "SettlementCreate",
    "SettlementUpdate",
    "SettlementOut",
    "SettlementSummaryRow",
    "IntegrationLogOut",
    "OneCInbound",
    "OneCSendOut",
    "AuditLogOut",
    "NormsIn",
    "NormsUpdate",
    "NormsOut",
    "ProductBatchCreate",
    "ProductBatchOut",
    "RawBatchLinkIn",
    "ReportFilters",
]
