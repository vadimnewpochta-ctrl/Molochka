"""Схемы поставщиков."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import OrmModel


class SupplierBase(BaseModel):
    name: str = Field(min_length=1, max_length=255, description="Наименование поставщика")
    unp: str | None = Field(default=None, max_length=9, pattern=r"^\d{1,9}$", description="УНП")
    contract_number: str | None = Field(default=None, max_length=64)
    contract_date: date | None = None
    region: str = Field(default="Сморгонский", max_length=64)
    supplier_type: str = Field(default="farm", pattern=r"^(farm|population)$")
    base_fat_percent: Decimal = Field(default=Decimal("3.4"), gt=0, le=10, description="Базисная жирность, %")
    base_protein_percent: Decimal = Field(default=Decimal("3.0"), gt=0, le=10, description="Базисный белок, %")
    base_price_per_kg: Decimal = Field(default=Decimal("0"), ge=0, description="Базовая цена, BYN/кг зачётного веса")
    grade_prices: dict[str, Decimal] | None = Field(default=None, description="Цена по сортам: {экстра: 1.2, высший: 1.1, первый: 1.0}")
    surcharge_rates: dict[str, Decimal] | None = Field(default=None, description="Ставки доплат (protein_per_pct, cooling_per_kg, delivery_per_kg, population_per_kg)")
    contacts: dict[str, Any] | None = None
    is_active: bool = True
    note: str | None = None

    @field_validator("grade_prices", "surcharge_rates", mode="before")
    @classmethod
    def _empty_dicts(cls, v):
        return v or None


class SupplierCreate(SupplierBase):
    pass


class SupplierUpdate(SupplierBase):
    pass


class SupplierOut(OrmModel):
    id: int
    name: str
    unp: str | None
    contract_number: str | None
    contract_date: date | None
    region: str
    supplier_type: str
    base_fat_percent: Decimal
    base_protein_percent: Decimal
    base_price_per_kg: Decimal
    grade_prices: dict[str, Any] | None
    surcharge_rates: dict[str, Any] | None
    contacts: dict[str, Any] | None
    is_active: bool
    note: str | None


class SupplierBalanceOut(OrmModel):
    """Сальдо поставщика: начислено, оплачено, долг."""

    supplier_id: int
    supplier_name: str
    accrued_amount: Decimal
    paid_amount: Decimal
    debt_amount: Decimal
