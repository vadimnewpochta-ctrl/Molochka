"""Акты приёмки (с расчётом), акты расхождений и квитанции поставщика."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import func, Boolean, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, text
from app.models.types import JSONType as JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin


class Acceptance(TimestampMixin, Base):
    """Акт приёмки партии с расчётом стоимости (JSONB lab_results / surcharges)."""

    __tablename__ = "acceptances"

    id: Mapped[int] = mapped_column(primary_key=True)
    doc_number: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    batch_id: Mapped[int] = mapped_column(ForeignKey("raw_batches.id", ondelete="RESTRICT"), nullable=False, unique=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id", ondelete="RESTRICT"), nullable=False, index=True)
    acceptance_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    # Результаты лаборатории на момент приёмки (снимок)
    lab_results: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    norms_id: Mapped[int | None] = mapped_column(ForeignKey("quality_norms.id", ondelete="SET NULL"))
    grade: Mapped[str | None] = mapped_column(String(16), index=True)
    physical_weight_kg: Mapped[float] = mapped_column(Numeric(12, 3), nullable=False)
    credited_weight_kg: Mapped[float] = mapped_column(Numeric(12, 3), nullable=False)
    fat_kg: Mapped[float] = mapped_column(Numeric(12, 3), nullable=False)
    protein_kg: Mapped[float] = mapped_column(Numeric(12, 3), nullable=False)
    price_per_kg: Mapped[float] = mapped_column(Numeric(10, 4), nullable=False)
    base_amount: Mapped[float] = mapped_column(Numeric(14, 2), nullable=False)
    surcharges: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    manual_adjustment: Mapped[float] = mapped_column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    manual_adjustment_reason: Mapped[str | None] = mapped_column(Text)
    total_amount: Mapped[float] = mapped_column(Numeric(14, 2), nullable=False)
    calculation_details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    is_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    confirmed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # GUID документа в 1С после успешной передачи
    external_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    batch = relationship("RawBatch", back_populates="acceptance", lazy="joined")
    supplier = relationship("Supplier", lazy="joined")
    # selectin — квитанция подгружается сразу вместе с актом (в async нельзя лениво).
    receipt = relationship("Receipt", back_populates="acceptance", uselist=False, lazy="selectin")

    __table_args__ = (
        Index("ix_acceptances_batch_id", "batch_id"),
        Index("ix_acceptances_supplier_date", "supplier_id", "acceptance_date"),
        Index("ix_acceptances_surcharges_gin", "surcharges", postgresql_using="gin"),
        Index("ix_acceptances_lab_results_gin", "lab_results", postgresql_using="gin"),
    )


class DiscrepancyAct(TimestampMixin, Base):
    """Акт расхождений (вес или качество) между заявкой/ТТН и фактом."""

    __tablename__ = "discrepancy_acts"

    id: Mapped[int] = mapped_column(primary_key=True)
    act_number: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    batch_id: Mapped[int] = mapped_column(ForeignKey("raw_batches.id", ondelete="RESTRICT"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False, default="quantity", comment="quality | quantity")
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    declared_value: Mapped[str | None] = mapped_column(String(64))
    actual_value: Mapped[str | None] = mapped_column(String(64))
    decision: Mapped[str | None] = mapped_column(String(255))
    # Удержание (штраф) по расхождению: сумма и основание
    penalty_amount: Mapped[float] = mapped_column(Numeric(14, 2), nullable=False, default=0, server_default="0")
    penalty_reason: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open", server_default="open", comment="open | resolved")
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    batch = relationship("RawBatch", lazy="joined")


class Receipt(TimestampMixin, Base):
    """Квитанция поставщику за принятое молоко (PDF/Excel)."""

    __tablename__ = "receipts"

    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    receipt_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("raw_batches.id", ondelete="RESTRICT"), nullable=False, unique=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id", ondelete="RESTRICT"), nullable=False, index=True)
    acceptance_id: Mapped[int | None] = mapped_column(ForeignKey("acceptances.id", ondelete="SET NULL"))
    amount: Mapped[float] = mapped_column(Numeric(14, 2), nullable=False)

    acceptance = relationship("Acceptance", back_populates="receipt", lazy="joined")
