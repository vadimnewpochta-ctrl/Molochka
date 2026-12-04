"""Первичная инициализация базы при старте приложения.

Для SQLite (локальный запуск по умолчанию) таблицы создаются автоматически,
затем добавляются справочники и демонстрационные данные, чтобы интерфейс сразу
был наполнен. Для PostgreSQL схема создаётся миграциями Alembic, а этот модуль
дополняет её справочниками.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import QualityNorms, RawBatch, RolePermission, Supplier, User
from app.models.base import Base
from app.reference_data import ROLE_PERMISSIONS
from app.security import hash_password

logger = logging.getLogger("app.bootstrap")


async def create_schema(engine) -> None:
    """Создаёт таблицы, если их ещё нет (используется для SQLite)."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def seed_reference(session: AsyncSession) -> None:
    """Справочники: нормы СТБ, матрица прав, администратор."""
    from app.seed import ensure_reference_data

    await ensure_reference_data(session)


async def seed_demo(session: AsyncSession) -> bool:
    """Демонстрационные данные: пользователи, поставщики, партии. Возвращает True, если добавил."""
    has_batches = await session.scalar(select(func.count()).select_from(RawBatch))
    if has_batches:
        return False

    # --- Пользователи по ролям (пароль demo12345) ---
    demo_password = hash_password("demo12345")
    demo_users = [
        ("receiver", "Иван Петров", "receiver"),
        ("lab", "Мария Сидорова", "lab"),
        ("economist", "Ольга Ковалёва", "economist"),
        ("accountant", "Пётр Новиков", "accountant"),
        ("manager", "Сергей Лебедев", "manager"),
    ]
    for login, full_name, role in demo_users:
        exists = await session.scalar(select(User).where(User.login == login))
        if exists is None:
            session.add(User(login=login, password_hash=demo_password, full_name=full_name, role=role, is_active=True))
    await session.flush()

    admin = await session.scalar(select(User).where(User.login == settings.admin_login))
    if admin is None:
        admin = await session.scalar(select(User).order_by(User.id).limit(1))
    if admin is None:
        return False

    # --- Поставщики ---
    suppliers = [
        dict(name="КФХ «Заря Сморгони»", unp="590123456", contract_number="2026-001", contract_date=date(2026, 1, 15),
             region="Сморгонский", supplier_type="farm", base_fat_percent=3.5, base_protein_percent=3.0,
             base_price_per_kg=0.90, grade_prices={"экстра": 0.95, "высший": 0.90, "первый": 0.75},
             surcharge_rates={"protein_per_pct": 0.10, "cooling_per_kg": 0.005, "delivery_per_kg": 0.003,
                              "population_per_kg": 0.0},
             contacts={"phone": "+375 29 123-45-67", "address": "г. Сморгонь, ул. Ленина, 5"}),
        dict(name="ФХ «Островецкий»", unp="590654321", contract_number="2026-002", contract_date=date(2026, 1, 20),
             region="Островецкий", supplier_type="farm", base_fat_percent=3.6, base_protein_percent=3.0,
             base_price_per_kg=0.88, grade_prices={"экстра": 0.93, "высший": 0.88, "первый": 0.72},
             surcharge_rates={"protein_per_pct": 0.08, "cooling_per_kg": 0.005, "delivery_per_kg": 0.005,
                              "population_per_kg": 0.0},
             contacts={"phone": "+375 29 765-43-21", "address": "г. Островец, ул. Заводская, 10"}),
        dict(name="Сбор от населения (Сморгонский р-н)", unp=None, contract_number="2026-Н-001",
             contract_date=date(2026, 1, 10), region="Сморгонский", supplier_type="population",
             base_fat_percent=3.4, base_protein_percent=3.0, base_price_per_kg=0.80,
             grade_prices={"экстра": 0.85, "высший": 0.80, "первый": 0.65},
             surcharge_rates={"protein_per_pct": 0.05, "cooling_per_kg": 0.0, "delivery_per_kg": 0.0,
                              "population_per_kg": 0.02},
             contacts={"phone": "+375 29 111-22-33"}),
    ]
    sup_objs: list[Supplier] = []
    for data in suppliers:
        exists = await session.scalar(select(Supplier).where(Supplier.name == data["name"]))
        if exists is None:
            exists = Supplier(**data)
            session.add(exists)
        sup_objs.append(exists)
    await session.flush()

    # --- Партии с качеством (через сервисы: сорт, расчёт, акты, квитанции) ---
    from app.schemas.batches import BatchCreate, QualityIn
    from app.services import batches as bsvc

    samples = [
        (0, "А123ВС", "2026-0001", 5200, True, True,
         dict(fat_percent=3.6, protein_percent=3.1, density=1028, acidity=17, temperature=4, purity_group=1,
              somatic_cells=250000, kmafanm=80000, organoleptic="чистый, без посторонних привкусов")),
        (0, "А456ВМ", "2026-0002", 4800, True, False,
         dict(fat_percent=3.5, protein_percent=3.0, density=1027, acidity=18, temperature=5, purity_group=1,
              somatic_cells=320000, kmafanm=150000, organoleptic="чистый, нормальный")),
        (1, "В789КМ", "2026-0003", 3500, True, True,
         dict(fat_percent=3.7, protein_percent=3.2, density=1029, acidity=16, temperature=3, purity_group=1,
              somatic_cells=200000, kmafanm=60000, organoleptic="чистый, сладковатый")),
        (2, "Н001СБ", "2026-0004", 800, False, False,
         dict(fat_percent=3.4, protein_percent=2.9, density=1026, acidity=19, temperature=6, purity_group=2,
              somatic_cells=450000, kmafanm=250000, organoleptic="нормальный")),
        (1, "В234КМ", "2026-0005", 4200, True, True,
         dict(fat_percent=3.8, protein_percent=3.3, density=1030, acidity=15, temperature=2, purity_group=1,
              somatic_cells=180000, kmafanm=50000, organoleptic="чистый, свежий")),
    ]
    now = datetime.now(settings.tz)
    for idx, (si, machine, batch_no, weight, cooled, delivered, quality) in enumerate(samples):
        data = BatchCreate(
            supplier_id=sup_objs[si].id,
            machine_number=machine,
            batch_no=batch_no,
            arrival_datetime=now - timedelta(hours=5 - idx, minutes=idx * 7),
            declared_weight_kg=weight,
            physical_weight_kg=weight,
            driver_name=f"Водитель {idx + 1}",
            is_cooled=cooled,
            is_delivered=delivered,
            is_population_milk=(si == 2),
        )
        batch = await bsvc.create_batch(session, data, admin)
        try:
            await bsvc.apply_quality(session, batch, QualityIn(**quality), admin)
        except Exception:  # noqa: BLE001 — демо-данные не должны ломать запуск
            logger.exception("Не удалось рассчитать демо-партию %s", batch_no)

    # Партия ожидает лабораторного анализа: вес известен, качество ещё не введено.
    await bsvc.create_batch(session, BatchCreate(
        supplier_id=sup_objs[0].id,
        machine_number="А777АА",
        batch_no="2026-0006",
        arrival_datetime=now - timedelta(minutes=45),
        declared_weight_kg=5400,
        physical_weight_kg=5380,
        driver_name="Сидоров А.А.",
        is_cooled=True,
        is_delivered=True,
    ), admin)

    # Партия ожидает взвешивания: физический вес не введён (статус «зарегистрирована»).
    await bsvc.create_batch(session, BatchCreate(
        supplier_id=sup_objs[1].id,
        machine_number="В555ВВ",
        batch_no="2026-0007",
        arrival_datetime=now - timedelta(minutes=15),
        declared_weight_kg=4600,
        physical_weight_kg=None,
        driver_name="Козлов В.В.",
        is_cooled=False,
        is_delivered=True,
    ), admin)

    logger.info("Демонстрационные данные добавлены")
    return True


async def bootstrap(engine) -> None:
    """Полная инициализация: схема, справочники, демонстрационные данные.

    Схема создаётся через create_all (checkfirst), если таблиц ещё нет — это делает
    приложение устойчивым к запуску и на PostgreSQL, и на SQLite. Для PostgreSQL
    штатный путь — миграции Alembic (`alembic upgrade head`); create_all лишь
    страхует от запуска на пустой базе.
    """
    from app.db import SessionFactory

    await create_schema(engine)
    async with SessionFactory() as session:
        await seed_reference(session)
        await session.flush()
        if settings.seed_demo_data:
            await seed_demo(session)
        else:
            logger.info("Демонстрационные данные отключены (SEED_DEMO=false)")
        await session.commit()
