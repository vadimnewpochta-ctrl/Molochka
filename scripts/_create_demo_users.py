"""Создание демо-пользователей по ролям с паролями (только для чата)."""
import asyncio
import secrets
import string
import sys

sys.path.insert(0, r"C:\moloko")

from sqlalchemy import select

from app.db import session_scope
from app.models import User
from app.security import hash_password

ROLES = [
    ("receiver", "Приёмщик Демо", "receiver", "Recv"),
    ("lab", "Лаборант Демо", "lab", "Lab"),
    ("economist", "Экономист Демо", "economist", "Econ"),
    ("accountant", "Бухгалтер Демо", "accountant", "Acc"),
    ("manager", "Руководитель Демо", "manager", "Mgr"),
]

alphabet = string.ascii_letters + string.digits


async def main():
    created = []
    async with session_scope() as db:
        for login, name, role, prefix in ROLES:
            existing = await db.scalar(select(User).where(User.login == login))
            password = prefix + "-" + "".join(secrets.choice(alphabet) for _ in range(8))
            if existing is None:
                db.add(User(login=login, full_name=name, role=role,
                            password_hash=hash_password(password), is_active=True))
            else:
                existing.password_hash = hash_password(password)
                existing.full_name = name
                existing.role = role
                existing.is_active = True
            created.append((login, password, role, name))
        await db.flush()
    for login, password, role, name in created:
        print(f"{login:12} {password:16} {role:10} {name}")


asyncio.run(main())
