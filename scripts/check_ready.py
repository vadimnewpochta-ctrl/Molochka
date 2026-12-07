# -*- coding: utf-8 -*-
"""Проверяет готовность окружения: зависимости Python и подключение к PostgreSQL."""
from __future__ import annotations

import asyncio
import socket
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parents[1]


def load_env() -> dict[str, str]:
    values: dict[str, str] = {}
    path = ROOT / ".env"
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def hint_database(error: Exception, database: str) -> str:
    name = type(error).__name__
    text = str(error).lower()
    if "password" in text or "authentication" in name.lower() or "invalidpassword" in name.lower():
        return (
            "PostgreSQL доступен, но пароль роли milk_app не подходит.\n"
            "Выполните один раз от имени администратора PostgreSQL:\n"
            '  psql -U postgres -h localhost -f init_db.sql\n'
            "и проверьте пароль в .env (строка DATABASE_URL)."
        )
    if "does not exist" in text or "invalidcatalog" in name.lower():
        return (
            f"База «{database}» не создана.\n"
            "Выполните один раз от имени администратора PostgreSQL:\n"
            '  psql -U postgres -h localhost -f init_db.sql\n'
            "или запустите файл ПОДГОТОВИТЬ_БАЗУ.bat."
        )
    if "connect" in text or "refused" in text or isinstance(error, (ConnectionError, socket.gaierror)):
        return (
            "Не удаётся подключиться к PostgreSQL на localhost:5432.\n"
            "1) Установите PostgreSQL (https://www.postgresql.org/download/windows/).\n"
            "2) Запустите службу postgresql (services.msc).\n"
            "3) Затем запустите ПОДГОТОВИТЬ_БАЗУ.bat и повторите запуск."
        )
    return f"Ошибка подключения к базе ({name}): {error}"


async def check_database(url: str) -> tuple[bool, str]:
    import asyncpg

    parsed = urlparse(url.replace("postgresql+asyncpg", "postgresql"))
    host = parsed.hostname or "localhost"
    port = parsed.port or 5432
    user = unquote(parsed.username or "milk_app")
    password = unquote(parsed.password or "")
    database = (parsed.path or "/milk_supply").lstrip("/")
    try:
        connection = await asyncpg.connect(host=host, port=port, user=user,
                                           password=password, database=database, timeout=6)
        await connection.execute("SELECT 1")
        await connection.close()
        return True, f"База доступна: {host}:{port}/{database} (роль {user})"
    except Exception as exc:  # noqa: BLE001
        return False, hint_database(exc, database)


def main() -> int:
    print("Проверка окружения…")
    print(f"Python: {sys.version.split()[0]}")

    missing = []
    for module, package in [("fastapi", "fastapi"), ("sqlalchemy", "sqlalchemy"),
                            ("asyncpg", "asyncpg"), ("alembic", "alembic"),
                            ("uvicorn", "uvicorn")]:
        try:
            __import__(module)
        except Exception:  # noqa: BLE001
            missing.append(package)
    if missing:
        print("Не установлены зависимости: " + ", ".join(missing))
        print("Выполните: .venv\\Scripts\\python.exe -m pip install -r requirements.txt")
        return 2

    env = load_env()
    url = env.get("DATABASE_URL", "")
    if not url:
        print("В .env не найдена строка DATABASE_URL.")
        return 3

    ok, message = asyncio.run(check_database(url))
    print(("OK  " if ok else "ОШИБКА ") + message)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
