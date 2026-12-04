"""Общие элементы схем: пагинация, даты/время в часовом поясе предприятия, Decimal."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Annotated, Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator

from app.config import settings

T = TypeVar("T")


def to_utc(value: datetime) -> datetime:
    """Naive-значения считаются местным временем предприятия (UTC+3), приводятся к UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=settings.tz).astimezone(timezone.utc)
    return value.astimezone(timezone.utc)


class LocalTimeMixin(BaseModel):
    """Подмешивается в схемы ввода с полями datetime."""

    @field_validator("*", mode="after")
    @classmethod
    def _utc_datetimes(cls, v: Any) -> Any:
        if isinstance(v, datetime):
            return to_utc(v)
        return v


def _jsonable(value: Any) -> Any:
    """Приводит значения к «чистому» JSON: Decimal → число, aware-datetime → пояс предприятия."""
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        # В БД время хранится в UTC; наружу отдаём в поясе предприятия (+03:00)
        return value.astimezone(settings.tz) if value.tzinfo is not None else value
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v) for v in value]
    return value


# Публичный алиас для роутеров и интеграций.
def to_jsonable(value: Any) -> Any:
    """Публичная обёртка над _jsonable: приводит объекты к JSON-сериализуемому виду."""
    return _jsonable(value)


class OrmModel(BaseModel):
    """Базовая выходная схема: чтение атрибутов ORM + «числовой» JSON.

    Pydantic по умолчанию сериализует Decimal строкой ("12.345"); по контракту API
    веса и суммы должны быть числами, поэтому все выходные модели наследуют этот
    сериализатор (в python-режиме Decimal остаётся Decimal).
    """

    model_config = ConfigDict(from_attributes=True)

    @field_serializer("*", mode="plain", when_used="json")
    def _to_jsonable(self, value: Any) -> Any:
        return _jsonable(value)


class Page(BaseModel, Generic[T]):
    """Страница списка с общим количеством."""

    total: int
    items: list[T]


class Message(BaseModel):
    message: str
    id: int | None = None
