"""Планы приёмки сырья по поставщикам на сутки."""
from __future__ import annotations

from datetime import date
from typing import Optional

from sqlalchemy import Date, ForeignKey, Index, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin


class IntakePlan(TimestampMixin, Base):
    """Плановый объём приёмки от поставщика на дату."""

    __tablename__ = "intake_plans"

    id: Mapped[int] = mapped_column(primary_key=True)
    plan_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    supplier_id: Mapped[int] = mapped_column(
        ForeignKey("suppliers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    planned_weight_kg: Mapped[float] = mapped_column(Numeric(12, 3), nullable=False)
    note: Mapped[Optional[str]] = mapped_column(Text)
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    supplier = relationship("Supplier", lazy="joined")

    __table_args__ = (
        Index("ix_intake_plans_date_supplier", "plan_date", "supplier_id", unique=True),
    )
