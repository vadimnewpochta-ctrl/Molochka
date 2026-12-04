"""Взаиморасчёты с поставщиками (начислено / оплачено / долг)."""
from __future__ import annotations

from datetime import date

from sqlalchemy import Date, ForeignKey, Index, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class Settlement(TimestampMixin, Base):
    """Платёж/выплата поставщику за период. Начисления берутся из актов приёмки."""

    __tablename__ = "settlements"

    id: Mapped[int] = mapped_column(primary_key=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id", ondelete="RESTRICT"), nullable=False, index=True)
    period: Mapped[str] = mapped_column(String(7), nullable=False, comment="Месяц расчёта YYYY-MM")
    payment_date: Mapped[date | None] = mapped_column(Date, index=True)
    doc_number: Mapped[str | None] = mapped_column(String(64))
    accrued_amount: Mapped[float] = mapped_column(Numeric(14, 2), nullable=False, default=0)
    paid_amount: Mapped[float] = mapped_column(Numeric(14, 2), nullable=False, default=0)
    debt_amount: Mapped[float] = mapped_column(Numeric(14, 2), nullable=False, default=0)
    note: Mapped[str | None] = mapped_column(String(255))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    __table_args__ = (
        UniqueConstraint("supplier_id", "period", "doc_number", name="uq_settlements_supplier_period_doc"),
        Index("ix_settlements_supplier_period", "supplier_id", "period"),
    )
