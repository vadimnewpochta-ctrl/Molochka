"""Схемы партий, качества, актов приёмки, расхождений и квитанций."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.enums import BatchStatus
from app.schemas.common import LocalTimeMixin, OrmModel, to_utc

QUALITY_FIELDS = (
    "fat_percent",
    "protein_percent",
    "density",
    "acidity",
    "temperature",
    "purity_group",
    "somatic_cells",
    "kmafanm",
    "organoleptic",
)


# ---------- Партии ----------
class BatchCreate(LocalTimeMixin, BaseModel):
    supplier_id: int
    batch_no: str = Field(min_length=1, max_length=64, description="Номер партии/ТТН")
    arrival_datetime: datetime = Field(description="Дата и время прибытия (ISO 8601)")
    machine_number: str = Field(min_length=1, max_length=32, description="Номер автоцистерны/машины")
    driver_name: str | None = Field(default=None, max_length=255)
    declared_weight_kg: Decimal | None = Field(default=None, ge=0, description="Вес по ТТН, кг")
    physical_weight_kg: Decimal | None = Field(default=None, ge=0, description="Фактический вес, кг")
    weight_source: str = Field(default="manual", pattern=r"^(manual|counter|1c)$")
    external_id: str | None = Field(default=None, max_length=64, description="GUID документа в 1С")
    is_population_milk: bool = False
    is_cooled: bool = False
    is_delivered: bool = False
    note: str | None = None
    quality: dict[str, Any] | None = Field(default=None, description="Показатели качества (ключи = fat_percent, protein_percent, ...)")


class BatchUpdate(LocalTimeMixin, BaseModel):
    batch_no: str | None = Field(default=None, min_length=1, max_length=64)
    arrival_datetime: datetime | None = None
    machine_number: str | None = Field(default=None, min_length=1, max_length=32)
    driver_name: str | None = Field(default=None, max_length=255)
    declared_weight_kg: Decimal | None = Field(default=None, ge=0)
    physical_weight_kg: Decimal | None = Field(default=None, ge=0)
    weight_source: str | None = Field(default=None, pattern=r"^(manual|counter|1c)$")
    is_population_milk: bool | None = None
    is_cooled: bool | None = None
    is_delivered: bool | None = None
    status: BatchStatus | None = None
    note: str | None = None


class BatchWeightsImportItem(LocalTimeMixin, BaseModel):
    machine_number: str = Field(description="Номер машины (для сопоставления с открытой партией)")
    weight_kg: Decimal = Field(gt=0, description="Вес по счётчику, кг")
    measured_at: datetime | None = None
    batch_id: int | None = Field(default=None, description="Необязательно: прямой номер партии")
    counter_id: str | None = None


class BatchWeightsImport(LocalTimeMixin, BaseModel):
    weights: list[BatchWeightsImportItem]


class QualityIn(LocalTimeMixin, BaseModel):
    """Показатели качества: достаточно передать изменённые поля."""

    fat_percent: Decimal | None = Field(default=None, ge=0, le=15, description="Жир, %")
    protein_percent: Decimal | None = Field(default=None, ge=0, le=15, description="Белок, %")
    density: Decimal | None = Field(default=None, ge=900, le=1100, description="Плотность, кг/м³")
    acidity: Decimal | None = Field(default=None, ge=0, le=100, description="Кислотность, °T")
    temperature: Decimal | None = Field(default=None, ge=-50, le=100, description="Температура, °C")
    purity_group: int | None = Field(default=None, ge=1, le=3, description="Группа чистоты (I=1, II=2, III=3)")
    somatic_cells: int | None = Field(default=None, ge=0, description="Соматические клетки, тыс./см³")
    kmafanm: int | None = Field(default=None, ge=0, description="КМАФАнМ, КОЕ/см³")
    organoleptic: str | None = Field(default=None, max_length=2000, description="Органолептика")
    source: str = Field(default="manual", description="manual | lab | device | file")
    norms_id: int | None = Field(default=None, description="Версия норм (по умолчанию — активная)")

    @model_validator(mode="after")
    def _at_least_one(self):
        if all(getattr(self, f) is None for f in QUALITY_FIELDS):
            raise ValueError("Не передан ни один показатель качества")
        return self


class GradeCorrectionIn(BaseModel):
    grade: str = Field(pattern=r"^(экстра|высший|первый|несортовое)$")
    reason: str = Field(min_length=3, max_length=1000, description="Причина ручной корректировки сорта")


class QualityIndicatorOut(OrmModel):
    id: int
    batch_id: int
    name: str
    value: Decimal | None
    text_value: str | None
    unit: str | None
    recorded_at: datetime
    source: str


class BatchOut(OrmModel):
    id: int
    supplier_id: int
    supplier_name: str
    batch_no: str
    external_id: str | None
    arrival_datetime: datetime
    machine_number: str
    driver_name: str | None
    declared_weight_kg: Decimal | None
    physical_weight_kg: Decimal | None
    weight_source: str | None
    fat_percent: Decimal | None
    protein_percent: Decimal | None
    density: Decimal | None
    acidity: Decimal | None
    temperature: Decimal | None
    purity_group: int | None
    somatic_cells: int | None
    kmafanm: int | None
    organoleptic: str | None
    quality_recorded_at: datetime | None
    grade: str | None
    grade_manual: bool
    grade_override_reason: str | None
    credited_weight_kg: Decimal | None
    fat_kg: Decimal | None
    protein_kg: Decimal | None
    status: BatchStatus
    is_population_milk: bool
    is_cooled: bool
    is_delivered: bool
    note: str | None
    created_at: datetime
    business_key: str = Field(description="Бизнес-ключ интеграции: supplier_id:машина:дата_прибытия:batch_no")


# ---------- Акты приёмки ----------
class AcceptanceOut(OrmModel):
    id: int
    doc_number: str
    batch_id: int
    supplier_id: int
    acceptance_date: datetime
    lab_results: dict[str, Any]
    grade: str | None
    physical_weight_kg: Decimal
    credited_weight_kg: Decimal
    fat_kg: Decimal
    protein_kg: Decimal
    price_per_kg: Decimal
    base_amount: Decimal
    surcharges: dict[str, Any]
    manual_adjustment: Decimal
    manual_adjustment_reason: str | None
    total_amount: Decimal
    calculation_details: dict[str, Any]
    is_confirmed: bool
    confirmed_at: datetime | None
    external_id: str | None
    created_at: datetime


class AcceptanceAdjustIn(BaseModel):
    manual_adjustment: Decimal = Field(ge=-1_000_000, le=1_000_000, description="Ручная корректировка суммы, BYN")
    reason: str = Field(min_length=3, max_length=1000)


class AcceptanceConfirmIn(BaseModel):
    confirmed: bool = True


# ---------- Акты расхождений ----------
class DiscrepancyCreate(BaseModel):
    batch_id: int
    kind: str = Field(default="quantity", pattern=r"^(quality|quantity)$")
    reason: str = Field(min_length=3, max_length=2000)
    declared_value: str | None = Field(default=None, max_length=64)
    actual_value: str | None = Field(default=None, max_length=64)
    decision: str | None = Field(default=None, max_length=255)


class DiscrepancyUpdate(BaseModel):
    status: str | None = Field(default=None, pattern=r"^(open|resolved)$")
    decision: str | None = Field(default=None, max_length=255)


class DiscrepancyOut(OrmModel):
    id: int
    act_number: str
    batch_id: int
    kind: str
    reason: str
    declared_value: str | None
    actual_value: str | None
    decision: str | None
    penalty_amount: Decimal = Decimal("0")
    penalty_reason: str | None = None
    status: str
    resolved_at: datetime | None
    created_at: datetime


# ---------- Квитанции ----------
class ReceiptOut(OrmModel):
    id: int
    number: str
    receipt_date: date
    batch_id: int
    supplier_id: int
    acceptance_id: int | None
    amount: Decimal
    created_at: datetime


class QualityResultOut(OrmModel):
    """Ответ на ввод показателей: сорт, расчёт, статус (Decimal сериализуется числом, как во всём API)."""

    batch_id: int
    grade: str | None
    grade_manual: bool
    grade_reason: str
    missing: list[str] = []
    violations: list[dict[str, Any]] = []
    checks: dict[str, Any] = {}
    status: BatchStatus
    credited_weight_kg: Decimal | None
    fat_kg: Decimal | None
    protein_kg: Decimal | None
    price_per_kg: Decimal | None
    surcharges: dict[str, Decimal] | None
    total_amount: Decimal | None
    acceptance_id: int | None
    qr_url: str | None = None


__all__ = [
    "BatchCreate",
    "BatchUpdate",
    "BatchWeightsImport",
    "BatchWeightsImportItem",
    "QualityIn",
    "GradeCorrectionIn",
    "QualityIndicatorOut",
    "BatchOut",
    "AcceptanceOut",
    "AcceptanceAdjustIn",
    "AcceptanceConfirmIn",
    "DiscrepancyCreate",
    "DiscrepancyUpdate",
    "DiscrepancyOut",
    "ReceiptOut",
    "QualityResultOut",
    "QUALITY_FIELDS",
]
