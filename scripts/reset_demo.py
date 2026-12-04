"""Сброс демонстрационной базы: удаляет все таблицы приложения и создаёт их заново
с демонстрационными данными.

Работает и с PostgreSQL, и с SQLite. Служебная таблица Alembic (alembic_version)
не затрагивается — история миграций сохраняется.

Запуск (сервер приложения лучше остановить):
    python scripts/reset_demo.py
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import settings  # noqa: E402


async def main() -> None:
    from app.db import SessionFactory, engine
    from app.models.base import Base
    import app.models  # noqa: F401 — регистрирует таблицы

    print(f"База данных: {settings.database_url}")

    # Удаляем только таблицы приложения (alembic_version остаётся).
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)

    from app.bootstrap import seed_demo, seed_reference

    async with SessionFactory() as session:
        await seed_reference(session)
        await session.flush()
        await seed_demo(session)
        await session.commit()

    await engine.dispose()
    print("База создана заново с демонстрационными данными.")
    print("Вход: admin / admin123, остальные роли — пароль demo12345.")


if __name__ == "__main__":
    asyncio.run(main())
