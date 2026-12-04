"""Конфигурация Alembic: асинхронный движок asyncpg, метаданные из app.models.

URL БД берётся из app.config.settings (DATABASE_URL); для тестов используется
TEST_DATABASE_URL при наличии переменной окружения TESTING=1.
"""
from __future__ import annotations

import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config, create_async_engine
from sqlalchemy import pool

# Импортируем настройки и метаданные всех моделей
from app.config import settings
from app.models.base import Base
import app.models  # noqa: F401 — регистрирует все таблицы в Base.metadata

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

# URL для миграций: основная БД; можно переопределить через ALEMBIC_DATABASE_URL
import os

db_url = os.environ.get("ALEMBIC_DATABASE_URL") or str(settings.database_url)
if db_url.startswith("postgresql://"):
    db_url = db_url.replace("postgresql://", "postgresql+asyncpg://", 1)


def run_migrations_offline() -> None:
    """Offline-режим: SQL в stdout без подключения к БД."""
    context.configure(
        url=db_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    """Выполняет миграции в синхронной транзакции."""
    context.configure(connection=connection, target_metadata=target_metadata,
                      compare_type=True, compare_server_default=True)
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    """Online-режим: асинхронный движок asyncpg."""
    connectable = create_async_engine(db_url, poolclass=pool.NullPool, echo=False)
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())