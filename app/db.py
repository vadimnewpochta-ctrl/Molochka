"""Подключение к PostgreSQL (асинхронный драйвер asyncpg, пул соединений)."""
from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import settings


def _json_dumps(value):
    """Сериализатор JSON с ensure_ascii=False — asyncpg не поддерживает \\u-эскейпы в JSONB."""
    return json.dumps(value, ensure_ascii=False, default=str)

def _make_engine():
    """Создаёт асинхронный движок под выбранную БД (SQLite по умолчанию или PostgreSQL)."""
    url = str(settings.database_url)
    common = dict(echo=settings.db_echo, future=True)
    if url.startswith("sqlite"):
        # SQLite: один файл, без пула соединений; aiosqlite поддерживает async.
        return create_async_engine(
            url,
            connect_args={"check_same_thread": False},
            json_serializer=_json_dumps,
            **common,
        )
    # PostgreSQL: пул asyncpg, проверка соединения, UTF8 для кириллицы в JSONB.
    return create_async_engine(
        url,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_pre_ping=True,
        json_serializer=_json_dumps,
        connect_args={"server_settings": {"client_encoding": "UTF8"}},
        **common,
    )


engine = _make_engine()

# Фабрика сессий; expire_on_commit=False — объекты доступны после commit без повторных запросов.
SessionFactory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)


async def get_db() -> AsyncIterator[AsyncSession]:
    """Зависимость FastAPI: одна сессия на запрос с откатом при ошибке."""
    async with SessionFactory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    """Контекстный менеджер сессии для фоновых задач и скриптов."""
    async with SessionFactory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def ping() -> bool:
    """Проверка доступности базы (используется в /health)."""
    from sqlalchemy import text

    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception:  # noqa: BLE001
        return False


async def make_db_url_for(database: str) -> str:
    """Возвращает DATABASE_URL с заменой имени базы (для тестовой базы)."""
    return str(settings.database_url).rsplit("/", 1)[0] + "/" + database


def period_equals(column, period: str):
    """Условие «дата попадает в период YYYY-MM» с учётом диалекта (PostgreSQL / SQLite)."""
    from sqlalchemy import func

    if settings.is_sqlite:
        return func.strftime("%Y-%m", column) == period
    return func.to_char(column, "YYYY-MM") == period


__all__ = ["engine", "SessionFactory", "get_db", "session_scope", "ping", "make_db_url_for", "DeclarativeBase"]
