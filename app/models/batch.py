"""Партии сырья, показатели качества и черновики приёмки (IndexedDB ↔ сервер)."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func, Boolean, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, text
from app.models.types import JSONType as JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin
from app.models.enums import BatchStatus


class RawBatch(TimestampMixin, Base):
    """Партия молока-сырья (машина, поставщик, время прибытия, вес, сорт)."""

    __tablename__ = "raw_batches"

    id: Mapped[int] = mapped_column(primary_key=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id", ondelete="RESTRICT"), nullable=False, index=True)
    batch_no: Mapped[str] = mapped_column(String(64), nullable=False, comment="Номер партии/ттн по журналу приёмки")
    # Идентификатор документа в 1С «Заготовка молока» (GUID), если партия создана/подтверждена из 1С
    external_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    external_system: Mapped[str | None] = mapped_column(String(32), default="1c")

    arrival_datetime: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True, comment="Дата и время прибытия"
    )
    machine_number: Mapped[str] = mapped_column(String(32), nullable=False, comment="Номер автоцистерны/машины")
    driver_name: Mapped[str | None] = mapped_column(String(255))
    # Вес (кг): заявленный (в ТТН) и физический (по счётчику/взвешиванию)
    declared_weight_kg: Mapped[float | None] = mapped_column(Numeric(12, 3))
    physical_weight_kg: Mapped[float | None] = mapped_column(Numeric(12, 3))
    weight_source: Mapped[str | None] = mapped_column(String(32), default="manual", comment="manual, counter, 1c")

    # --- Качество (последние введённые лабораторией значения; история — quality_indicators) ---
    fat_percent: Mapped[float | None] = mapped_column(Numeric(4, 2))
    protein_percent: Mapped[float | None] = mapped_column(Numeric(4, 2))
    density: Mapped[float | None] = mapped_column(Numeric(7, 1), comment="кг/м³ при 20 °C")
    acidity: Mapped[float | None] = mapped_column(Numeric(4, 1), comment="°T")
    temperature: Mapped[float | None] = mapped_column(Numeric(4, 1), comment="°C")
    purity_group: Mapped[int | None] = mapped_column(Integer, comment="Группа чистоты I, II, III")
    somatic_cells: Mapped[int | None] = mapped_column(Integer, comment="тыс./см³")
    kmafanm: Mapped[int | None] = mapped_column(Integer, comment="КОЕ/см³")
    organoleptic: Mapped[str | None] = mapped_column(Text, comment="Органолептические показатели")
    quality_recorded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # --- Сорт ---
    grade: Mapped[str | None] = mapped_column(String(16), index=True)
    grade_manual: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    grade_override_reason: Mapped[str | None] = mapped_column(Text)
    norms_id: Mapped[int | None] = mapped_column(ForeignKey("quality_norms.id", ondelete="SET NULL"))

    # --- Зачётные величины ---
    credited_weight_kg: Mapped[float | None] = mapped_column(Numeric(12, 3))
    fat_kg: Mapped[float | None] = mapped_column(Numeric(12, 3))
    protein_kg: Mapped[float | None] = mapped_column(Numeric(12, 3))

    status: Mapped[BatchStatus] = mapped_column(
        String(32), nullable=False, default=BatchStatus.registered, server_default="registered", index=True
    )
    # Признаки, влияющие на доплаты
    is_population_milk: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    is_cooled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    is_delivered: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))

    note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    supplier = relationship("Supplier", lazy="joined")
    acceptance = relationship("Acceptance", back_populates="batch", uselist=False, lazy="selectin")
    norms = relationship("QualityNorms", lazy="joined")

    __table_args__ = (
        # Уникальность номера партии в рамках поставщика (бизнес-ключ part 1)
        UniqueConstraint("supplier_id", "batch_no", name="uq_raw_batches_supplier_batch_no"),
        # Бизнес-ключ обмена с 1С: поставщик + машина + время прибытия (защита от дублей при повторной загрузке)
        UniqueConstraint("supplier_id", "machine_number", "arrival_datetime", name="uq_raw_batches_business_key"),
        Index("ix_raw_batches_arrival_supplier", "arrival_datetime", "supplier_id"),
    )

    @property
    def supplier_name(self) -> str:
        return self.supplier.name if self.supplier is not None else ""

    @property
    def business_key(self) -> str:
        return f"{self.supplier_id}:{self.machine_number}:{self.arrival_datetime.isoformat()}:{self.batch_no}"


class QualityIndicator(TimestampMixin, Base):
    """Отдельный показатель качества (хранится история всех измерений лаборатории)."""

    __tablename__ = "quality_indicators"

    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("raw_batches.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False, comment="fat, protein, density, acidity, temperature, purity_group, somatic_cells, kmafanm, organoleptic")
    value: Mapped[float | None] = mapped_column(Numeric(14, 4), comment="Числовое значение")
    text_value: Mapped[str | None] = mapped_column(String(255), comment="Текстовое значение (органолептика)")
    unit: Mapped[str | None] = mapped_column(String(32))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    recorded_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    # Источник: лаборатория АТХ, ручной ввод, прибор, файл
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="manual")


class BatchDraft(Base):
    """Серверная копия черновика быстрого ввода (дубль IndexedDB в браузере)."""

    __tablename__ = "batch_drafts"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    draft_key: Mapped[str] = mapped_column(String(64), nullable=False, comment="UUID, сгенерированный в браузере")
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (UniqueConstraint("user_id", "draft_key", name="uq_batch_drafts_user_key"),)
