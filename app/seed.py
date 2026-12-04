"""Первичное заполнение: нормы качества, матрица прав, администратор.

Функция идемпотентна — вызывается при старте приложения (lifespan) и в миграции Alembic.
"""
from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import QualityNorms, RolePermission, User
from app.reference_data import ROLE_PERMISSIONS, STB_1598_NORMS
from app.security import hash_password


async def ensure_reference_data(session: AsyncSession) -> None:
    """Создаёт недостающие справочные записи (нормы, права, администратор)."""
    # 1. Нормы СТБ 1598-2006 — только если ни одной версии ещё нет
    norms = await session.scalar(select(QualityNorms).limit(1))
    if norms is None:
        session.add(
            QualityNorms(
                name="СТБ 1598-2006 Молоко коровье сырое. Технические условия",
                document="СТБ 1598-2006",
                effective_from=date(2006, 1, 1),
                is_active=True,
                norms=STB_1598_NORMS,
            )
        )
        await session.flush()

    # 2. Матрица прав: добавляем отсутствующие пары роль-право (лишние не удаляем — их мог настроить администратор)
    existing = set(
        (r, p) for r, p in (await session.execute(select(RolePermission.role, RolePermission.permission))).all()
    )
    for role, perms in ROLE_PERMISSIONS.items():
        if role == "admin":
            continue
        for perm in perms:
            if (role, perm) not in existing:
                session.add(RolePermission(role=role, permission=perm))
    await session.flush()

    # 3. Администратор по умолчанию — только если пользователей нет вообще
    has_users = await session.scalar(select(User.id).limit(1))
    if has_users is None:
        session.add(
            User(
                login=settings.admin_login,
                password_hash=hash_password(settings.admin_password),
                full_name=settings.admin_full_name,
                role="admin",
                is_active=True,
            )
        )
        await session.flush()
