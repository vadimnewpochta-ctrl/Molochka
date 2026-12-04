"""Базовый класс моделей и примесь временных меток."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, MetaData, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Единая система имён ограничений — Alembic корректно сравнивает модель и миграции.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)
    # Серверные значения (created_at/updated_at через now(), в т.ч. onupdate) возвращаются из БД
    # сразу в INSERT/UPDATE (RETURNING) — атрибуты не «протухают» после flush, что критично для async.
    __mapper_args__ = {"eager_defaults": True}


class TimestampMixin:
    """created_at / updated_at с серверными значениями по умолчанию."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
