"""Справочник поставщиков: реквизиты, договор, базисные условия и ставки доплат."""
from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import Boolean, Date, ForeignKey, Numeric, String, Text
from app.models.types import JSONType as JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin


class Supplier(TimestampMixin, Base):
    __tablename__ = "suppliers"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    # УНП — учётный номер плательщика (9 цифр, Республика Беларусь)
    unp: Mapped[str | None] = mapped_column(String(9), unique=True)
    contract_number: Mapped[str | None] = mapped_column(String(64))
    contract_date: Mapped[date | None] = mapped_column(Date)
    # Район сырьевой зоны: Сморгонский / Островецкий
    region: Mapped[str] = mapped_column(String(64), nullable=False, default="Сморгонский", index=True)
    supplier_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="farm", comment="farm — сельхозорганизация, population — сбор от населения"
    )

    # --- Базисные условия расчёта (по договору) ---
    base_fat_percent: Mapped[float] = mapped_column(Numeric(4, 2), nullable=False, default=3.4)
    base_protein_percent: Mapped[float] = mapped_column(Numeric(4, 2), nullable=False, default=3.0)
    # Базисная цена за 1 кг зачётного веса (для сорта «высший», если нет grade_prices)
    base_price_per_kg: Mapped[float] = mapped_column(Numeric(10, 4), nullable=False, default=0)
    # Цены по сортам за 1 кг зачётного веса: {"экстра": 0.95, "высший": 0.85, "первый": 0.70}
    grade_prices: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Ставки доплат (BYN): {"protein_per_pct": 0.10, "cooling_per_kg": 0.00, "delivery_per_kg": 0.00, "population_per_kg": 0.00}
    surcharge_rates: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    contacts: Mapped[dict[str, Any] | None] = mapped_column(JSONB, comment="phone, address, email, bank_details")

    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    note: Mapped[str | None] = mapped_column(Text)

    # batches = relationship("RawBatch", back_populates="supplier")  — объявлено в batch.py

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Supplier id={self.id} {self.name!r}>"
