"""Кроссплатформенные типы: JSONB в PostgreSQL, JSON в SQLite.

Приложение работает и на PostgreSQL (продакшен), и на SQLite (локальный запуск
без установки сервера БД). Тип ``JSONType`` автоматически выбирает нужный
вариант в зависимости от диалекта соединения.
"""
from __future__ import annotations

from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import JSONB as PG_JSONB

#: JSONB на PostgreSQL, обычный JSON на остальных диалектах (SQLite).
JSONType = JSON().with_variant(PG_JSONB(), "postgresql")

__all__ = ["JSONType"]
