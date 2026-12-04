"""Загрузка демо-данных: поставщики, партии, качество, акты.

Запуск:
    python -m scripts.seed_demo
или:
    python scripts/seed_demo.py

Создаёт 3 поставщиков, 5 партий с качеством и актами приёмки для демонстрации UI.
"""
from __future__ import annotations

import asyncio
import sys
from datetime import datetime, timedelta
from pathlib import Path

# Добавляем корень проекта в sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import SessionFactory
from app.models import Supplier, RawBatch, QualityNorms, User
from app.models.enums import BatchStatus
from app.schemas.batches import BatchCreate, QualityIn
from app.schemas.suppliers import SupplierCreate
from app.security import hash_password
from app.services import batches as bsvc
from app.services import registry as rsvc
from sqlalchemy import select


async def seed_demo():
    """Создаёт демо-поставщиков, партии и пользователей."""
    async with SessionFactory() as session:
        # 1. Проверяем — есть ли уже данные
        existing = await session.scalar(select(Supplier).limit(1))
        if existing is not None:
            print("Демо-данные уже загружены — пропускаем.")
            return

        # 2. Пользователи
        from app.models import RolePermission
        from app.reference_data import ROLE_PERMISSIONS
        from app.models.enums import UserRole

        users_data = [
            ("receiver", "Приёмщик Иван Петров", "receiver"),
            ("lab", "Лаборант Мария Сидорова", "lab"),
            ("economist", "Экономист Ольга Ковалёва", "economist"),
            ("accountant", "Бухгалтер Пётр Новиков", "accountant"),
            ("manager", "Руководитель Сергей Лебедев", "manager"),
        ]
        for login, full_name, role in users_data:
            u = await session.scalar(select(User).where(User.login == login))
            if u is None:
                session.add(User(
                    login=login,
                    password_hash=hash_password("demo12345"),
                    full_name=full_name,
                    role=role,
                    is_active=True,
                ))
        # Права ролей
        for role, perms in ROLE_PERMISSIONS.items():
            for perm in perms:
                if perm == "*":
                    continue
                existing_perm = await session.scalar(
                    select(RolePermission).where(RolePermission.role == role, RolePermission.permission == perm)
                )
                if existing_perm is None:
                    session.add(RolePermission(role=role, permission=perm))
        await session.flush()
        print("Пользователи и права созданы.")

        # 3. Поставщики
        suppliers = [
            SupplierCreate(name="КФХ «Заря Сморгони»", unp="590123456",
                contract_number="2026-001", contract_date=__import__("datetime").date(2026, 1, 15),
                region="Сморгонский", supplier_type="farm",
                base_fat_percent=3.5, base_protein_percent=3.0, base_price_per_kg=0.90,
                grade_prices={"экстра": 0.95, "высший": 0.90, "первый": 0.75},
                surcharge_rates={"protein_per_pct": 0.10, "cooling_per_kg": 0.005, "delivery_per_kg": 0.003, "population_per_kg": 0.0},
                contacts={"phone": "+375291234567", "address": "г. Сморгонь, ул. Ленина, 5"},
                note="Основной поставщик, Сморгонский район"),
            SupplierCreate(name="ФХ «Островецкий»", unp="590654321",
                contract_number="2026-002", contract_date=__import__("datetime").date(2026, 1, 20),
                region="Островецкий", supplier_type="farm",
                base_fat_percent=3.6, base_protein_percent=3.0, base_price_per_kg=0.88,
                grade_prices={"экстра": 0.93, "высший": 0.88, "первый": 0.72},
                surcharge_rates={"protein_per_pct": 0.08, "cooling_per_kg": 0.005, "delivery_per_kg": 0.005, "population_per_kg": 0.0},
                contacts={"phone": "+375297654321", "address": "г. Островец, ул. Заводская, 10"},
                note="Островецкий район"),
            SupplierCreate(name="Население — сбор от населения", unp=None,
                contract_number="2026-Н-001", contract_date=__import__("datetime").date(2026, 1, 10),
                region="Сморгонский", supplier_type="population",
                base_fat_percent=3.4, base_protein_percent=3.0, base_price_per_kg=0.80,
                grade_prices={"экстра": 0.85, "высший": 0.80, "первый": 0.65},
                surcharge_rates={"protein_per_pct": 0.05, "cooling_per_kg": 0.0, "delivery_per_kg": 0.0, "population_per_kg": 0.02},
                contacts={"phone": "+375291111222"},
                note="Сбор молока от населения"),
        ]
        supplier_ids = []
        admin = await session.scalar(select(User).where(User.login == "admin"))
        for s in suppliers:
            sup = await rsvc.create_supplier(session, s, admin)
            supplier_ids.append(sup.id)
            print(f"  Поставщик: {sup.name} (id={sup.id})")

        # 4. Партии с качеством
        now = datetime.now(__import__("app.config", fromlist=["settings"]).settings.tz)
        batches_data = [
            # (supplier_idx, machine, batch_no, weight, quality, is_cooled, is_delivered, is_population)
            (0, "А123ВС", "2026-0001", 5200,
             {"fat_percent": 3.6, "protein_percent": 3.1, "density": 1028, "acidity": 17,
              "temperature": 4, "purity_group": 1, "somatic_cells": 250000, "kmafanm": 80000,
              "organoleptic": "чистый, без посторонних привкусов"},
             True, True, False),
            (0, "А456ВМ", "2026-0002", 4800,
             {"fat_percent": 3.5, "protein_percent": 3.0, "density": 1027, "acidity": 18,
              "temperature": 5, "purity_group": 1, "somatic_cells": 320000, "kmafanm": 150000,
              "organoleptic": "чистый, нормальный"},
             True, False, False),
            (1, "В789КМ", "2026-0003", 3500,
             {"fat_percent": 3.7, "protein_percent": 3.2, "density": 1029, "acidity": 16,
              "temperature": 3, "purity_group": 1, "somatic_cells": 200000, "kmafanm": 60000,
              "organoleptic": "чистый, сладковатый"},
             True, True, False),
            (2, "Н001СБ", "2026-0004", 800,
             {"fat_percent": 3.4, "protein_percent": 2.9, "density": 1026, "acidity": 19,
              "temperature": 6, "purity_group": 2, "somatic_cells": 450000, "kmafanm": 250000,
              "organoleptic": "нормальный"},
             False, False, True),
            (1, "В234КМ", "2026-0005", 4200,
             {"fat_percent": 3.8, "protein_percent": 3.3, "density": 1030, "acidity": 15,
              "temperature": 2, "purity_group": 1, "somatic_cells": 180000, "kmafanm": 50000,
              "organoleptic": "чистый, свежий"},
             True, True, False),
        ]

        for idx, (si, machine, batch_no, weight, quality, cooled, delivered, population) in enumerate(batches_data):
            arrival = now - timedelta(hours=5 - idx)
            bdata = BatchCreate(
                supplier_id=supplier_ids[si],
                machine_number=machine,
                batch_no=batch_no,
                arrival_datetime=arrival,
                declared_weight_kg=weight,
                physical_weight_kg=weight,
                driver_name=f"Водитель {idx + 1}",
                is_cooled=cooled,
                is_delivered=delivered,
                is_population_milk=population,
            )
            batch = await bsvc.create_batch(session, bdata, admin)
            # Ввод качества
            qdata = QualityIn(**quality)
            result = await bsvc.apply_quality(session, batch, qdata, admin)
            print(f"  Партия {batch_no}: сорт={result.get('grade')}, зач.вес={result.get('credited_weight_kg')}, сумма={result.get('total_amount')}")

        await session.commit()
        print("\n✅ Демо-данные загружены!")
        print("   Пользователи: admin/admin123, receiver/demo12345, lab/demo12345, economist/demo12345, accountant/demo12345, manager/demo12345")


if __name__ == "__main__":
    asyncio.run(seed_demo())