"""Производственные партии и прослеживаемость «сырьё → продукция»."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import func, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, UniqueConstraint, text
from app.models.types import JSONType as JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin


class ProductBatch(TimestampMixin, Base):
    """Партия готовой продукции (вырабатывается из нескольких партий сырья)."""

    __tablename__ = "products_batches"

    id: Mapped[int] = mapped_column(primary_key=True)
    batch_number: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    product_name: Mapped[str] = mapped_column(String(255), nullable=False, comment="Например: Молоко пастеризованное 3,2 %")
    production_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    line: Mapped[str | None] = mapped_column(String(64), comment="Линия розлива/цех")
    quantity_kg: Mapped[float | None] = mapped_column(Numeric(12, 3))
    external_id: Mapped[str | None] = mapped_column(String(64), unique=True, comment="GUID в 1С")
    extra: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    raw_batches = relationship("RawBatchProductBatch", back_populates="product_batch", cascade="all, delete-orphan")


class RawBatchProductBatch(Base):
    """Связь «партия сырья → партия продукции» (сколько сырья ушло в продукцию)."""

    __tablename__ = "raw_batch_product_batch"

    id: Mapped[int] = mapped_column(primary_key=True)
    raw_batch_id: Mapped[int] = mapped_column(
        ForeignKey("raw_batches.id", ondelete="CASCADE"), nullable=False, index=True
    )
    product_batch_id: Mapped[int] = mapped_column(
        ForeignKey("products_batches.id", ondelete="CASCADE"), nullable=False, index=True
    )
    quantity_kg: Mapped[float | None] = mapped_column(Numeric(12, 3))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    product_batch = relationship("ProductBatch", back_populates="raw_batches")
    raw_batch = relationship("RawBatch")

    __table_args__ = (
        UniqueConstraint("raw_batch_id", "product_batch_id", name="uq_raw_batch_product_batch_ids"),
        Index("ix_raw_batch_product_batch_product", "product_batch_id", "raw_batch_id"),
    )
