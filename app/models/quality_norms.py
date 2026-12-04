"""Версионированные нормы качества (СТБ 1598-2006 и внутренние регламенты)."""
from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import Boolean, Date, String
from app.models.types import JSONType as JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class QualityNorms(TimestampMixin, Base):
    """Нормы сортности: JSONB позволяет менять критерии без миграций.

    Структура ``norms``::

        {
          "grades": ["экстра", "высший", "первый"],
          "criteria": {
            "экстра":  {"protein_min": 3.0, "somatic_cells_max": 300000, "kmafanm_max": 100000,
                         "acidity_min": 16.0, "acidity_max": 18.0, "density_min": 1028.0,
                         "purity_group_max": 1, "temperature_max": 10.0, "fat_min": null},
            "высший":  {...},
            "первый":  {...}
          }
        }

    Критерий со значением ``null`` не проверяется. Сорт определяется сверху вниз
    (сначала «экстра», затем «высший», затем «первый»), иначе — «несортовое».
    """

    __tablename__ = "quality_norms"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    document: Mapped[str | None] = mapped_column(String(64), comment="Например: СТБ 1598-2006")
    effective_from: Mapped[date | None] = mapped_column(Date)
    effective_to: Mapped[date | None] = mapped_column(Date)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    norms: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
