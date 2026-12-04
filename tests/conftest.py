"""Конфигурация pytest: тестовая база PostgreSQL, HTTP-клиент, аутентификация.

Тесты работают с отдельной базой (по умолчанию TEST_DATABASE_URL из .env или
milk_supply_test на локальном сервере). Перед каждым тестом схема пересоздаётся.
"""
from __future__ import annotations

import os

# В тестах документация и метрики доступны локальному клиенту
os.environ["DOCS_ALLOWED_IPS"] = "127.0.0.1,::1,testclient"

import json
from typing import AsyncIterator

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text as sa_text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import settings
from app.db import get_db
from app.models.base import Base
import app.models  # noqa: F401 — регистрирует все таблицы


def _json_dumps(value):
    """JSON без \\u-эскейпов (требование asyncpg для JSONB)."""
    return json.dumps(value, ensure_ascii=False, default=str)


TEST_URL = str(settings.test_database_url or settings.database_url)

test_engine = create_async_engine(
    TEST_URL,
    echo=False,
    poolclass=NullPool,
    json_serializer=_json_dumps,
    connect_args={"server_settings": {"client_encoding": "UTF8"}},
)
TestSessionFactory = async_sessionmaker(test_engine, class_=AsyncSession,
                                        expire_on_commit=False, autoflush=False)


async def _reset_schema() -> None:
    """Пересоздаёт схему public тестовой базы."""
    async with test_engine.begin() as conn:
        await conn.execute(sa_text("DROP SCHEMA IF EXISTS public CASCADE"))
        await conn.execute(sa_text("CREATE SCHEMA public"))
        await conn.run_sync(Base.metadata.create_all)


@pytest_asyncio.fixture(autouse=True)
async def _setup_db() -> AsyncIterator[None]:
    """Перед каждым тестом — чистая схема и справочники, после — удаление схемы."""
    await _reset_schema()
    from app.seed import ensure_reference_data

    async with TestSessionFactory() as session:
        await ensure_reference_data(session)
        await session.commit()
    yield
    async with test_engine.begin() as conn:
        await conn.execute(sa_text("DROP SCHEMA IF EXISTS public CASCADE"))
        await conn.execute(sa_text("CREATE SCHEMA public"))


@pytest_asyncio.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    """Сессия БД для прямых проверок."""
    async with TestSessionFactory() as session:
        yield session


async def _get_test_db() -> AsyncIterator[AsyncSession]:
    """Зависимость get_db, перенаправленная на тестовую базу."""
    async with TestSessionFactory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


@pytest_asyncio.fixture
async def client() -> AsyncIterator[AsyncClient]:
    """HTTP-клиент с подменённой зависимостью БД."""
    from app.main import app

    app.dependency_overrides[get_db] = _get_test_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def admin_token(client: AsyncClient) -> str:
    """JWT-токен администратора."""
    resp = await client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


@pytest_asyncio.fixture
async def auth_headers(admin_token: str) -> dict[str, str]:
    """Заголовки авторизации администратора."""
    return {"Authorization": f"Bearer {admin_token}"}


@pytest_asyncio.fixture
async def supplier_id(auth_headers, client) -> int:
    """Поставщик для тестов приёмки."""
    resp = await client.post("/api/suppliers", headers=auth_headers, json={
        "name": "КФХ «Тестовое»", "unp": "590000001", "contract_number": "TEST-001",
        "base_fat_percent": "3.5", "base_protein_percent": "3.0", "base_price_per_kg": "0.90",
        "region": "Сморгонский", "supplier_type": "farm",
    })
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]
