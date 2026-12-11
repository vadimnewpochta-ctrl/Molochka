# -*- coding: utf-8 -*-
"""Демонстрационные данные: поставщики, партии, лаборатория, акты, платежи, расхождения,
смены, продукция, планы, интеграции, уведомления и все роли пользователей.

Скрипт идемпотентен: если в базе уже есть поставщики, повторно ничего не добавляет.
Запускается автоматически при первом старте через ЗАПУСТИТЬ_САЙТ.bat.
"""
from __future__ import annotations

import asyncio
import json
import sys
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select

from app.db import session_scope
from app.models import (
    Acceptance, DiscrepancyAct, IntegrationLog, IntakePlan, NotificationFeed, ProductBatch,
    QualityIndicator, RawBatch, RawBatchProductBatch, Receipt, Settlement, Shift, Supplier, User,
)
from app.models.enums import BatchStatus, DiscrepancyKind, UserRole
from app.security import hash_password

DEMO_USERS = [
    ("receiver", "Приёмщик Демо", UserRole.receiver, "Recv-vsGJiA9p"),
    ("lab", "Лаборант Демо", UserRole.lab, "Lab-g6Tx9HeV"),
    ("economist", "Экономист Демо", UserRole.economist, "Econ-S5ue2COc"),
    ("accountant", "Бухгалтер Демо", UserRole.accountant, "Acc-ENkhUg3y"),
    ("manager", "Руководитель Демо", UserRole.manager, "Mgr-GHYGYA5B"),
]

SUPPLIERS = [
    ("КФХ «Заря» Сморгонский", "190123456", "Д-14/2026", "Сморгонский", "farm", "3,60", "3,10", "1,02"),
    ("ОАО «Сморгонь-Агро»", "190234567", "Д-15/2026", "Сморгонский", "farm", "3,55", "3,05", "0,98"),
    ("КФХ «Рассвет» Ошмянский", "190345678", "Д-16/2026", "Ошмянский", "farm", "3,65", "3,15", "1,05"),
    ("УП «Молоко-Плюс»", "190456789", "Д-17/2026", "Сморгонский", "private", "3,50", "3,00", "0,95"),
    ("КФХ «Нива» Ивьевский", "190567890", "Д-18/2026", "Ивьевский", "farm", "3,70", "3,20", "1,08"),
]

PRODUCTS = [
    ("Молоко пастеризованное 3,2%", 12000, "Линия №1"),
    ("Молоко пастеризованное 2,5%", 9000, "Линия №1"),
    ("Кефир 2,5%", 6000, "Линия №2"),
    ("Сметана 15%", 3500, "Линия №2"),
    ("Творог 5%", 4200, "Линия №3"),
]


def d(value: str) -> Decimal:
    return Decimal(value.replace(",", "."))


async def main() -> None:
    async with session_scope() as db:
        existing = await db.scalar(select(func.count()).select_from(Supplier))
        if existing:
            print(f"Демо-данные уже есть (поставщиков: {existing}) — пропускаю.")
            return

        # ---------- пользователи ----------
        users: dict[str, User] = {}
        admin = await db.scalar(select(User).where(User.login == "admin"))
        if admin is None:
            admin = User(login="admin", full_name="Администратор", role=UserRole.admin,
                         password_hash=hash_password("admin123"), is_active=True)
            db.add(admin)
            await db.flush()
        users["admin"] = admin
        created_users = []
        for login, name, role, password in DEMO_USERS:
            user = await db.scalar(select(User).where(User.login == login))
            if user is None:
                user = User(login=login, full_name=name, role=role,
                            password_hash=hash_password(password), is_active=True)
                db.add(user)
                await db.flush()
                created_users.append((login, password))
            users[login] = user

        # ---------- поставщики ----------
        suppliers = []
        for name, unp, contract, region, kind, fat, protein, price in SUPPLIERS:
            supplier = Supplier(
                name=name, unp=unp, contract_number=contract, contract_date=date.today() - timedelta(days=40),
                region=region, supplier_type=kind, base_fat_percent=d(fat), base_protein_percent=d(protein),
                base_price_per_kg=d(price), is_active=True,
                grade_prices={"1": str(d(price)), "2": str(d(price) - Decimal("0.08")),
                              "3": str(d(price) - Decimal("0.15"))},
                surcharge_rates={"cooling": "0.03", "population": "0.05"},
                contacts={"phone": "+375 29 000-00-0" + str(len(suppliers) + 1)},
            )
            db.add(supplier)
            suppliers.append(supplier)
        await db.flush()

        # ---------- смены ----------
        base_day = date.today()
        shifts = []
        for day_offset in range(5, 0, -1):
            day = base_day - timedelta(days=day_offset)
            opened = datetime.combine(day, time(6, 0), tzinfo=timezone.utc)
            closed = datetime.combine(day, time(18, 0), tzinfo=timezone.utc)
            shift = Shift(opened_at=opened, closed_at=closed, opened_by=users["receiver"].id,
                          closed_by=users["receiver"].id, is_open=False, note="Смена приёмки")
            db.add(shift)
            shifts.append(shift)
        today_shift = Shift(opened_at=datetime.combine(base_day, time(6, 0), tzinfo=timezone.utc),
                            opened_by=users["receiver"].id, is_open=True, note="Текущая смена")
        db.add(today_shift)
        await db.flush()

        # ---------- партии, качество, акты, квитанции ----------
        batches = []
        for index in range(6):
            supplier = suppliers[index % len(suppliers)]
            day = base_day - timedelta(days=min(index, 4))
            arrival = datetime.combine(day, time(7, 30 + (index % 4) * 7), tzinfo=timezone.utc)
            physical = d(str(6200 + index * 380))
            fat = d(f"3.{5 + index % 4}") if index < 4 else d("3.4")
            protein = d(f"3.{0 + index % 3}")
            credited = (physical * fat / supplier.base_fat_percent).quantize(Decimal("0.01"))
            grade = "1" if fat >= Decimal("3.6") and index % 3 != 1 else "2"
            status = (BatchStatus.accepted if index < 4 else
                      BatchStatus.accepted_with_discrepancy if index == 4 else BatchStatus.lab_control)
            batch = RawBatch(
                supplier_id=supplier.id, batch_no=f"СМ-{base_day.year}-{1001 + index}",
                arrival_datetime=arrival, machine_number=f"А{100 + index * 7}ВЕ-7",
                driver_name=f"Водитель {index + 1}", declared_weight_kg=physical,
                physical_weight_kg=physical, weight_source="manual",
                fat_percent=fat, protein_percent=protein, density=d("1028"),
                acidity=d("17"), temperature=d("4"), purity_group=1,
                somatic_cells=280, kmafanm=45, organoleptic="чистый, без посторонних запахов",
                quality_recorded_at=arrival + timedelta(minutes=40), grade=grade,
                credited_weight_kg=credited, fat_kg=(credited * fat / 100).quantize(Decimal("0.01")),
                protein_kg=(credited * protein / 100).quantize(Decimal("0.01")),
                status=status, is_cooled=True, is_delivered=True,
                created_by=users["receiver"].id,
            )
            db.add(batch)
            batches.append(batch)
        await db.flush()

        for batch in batches:
            for name, value, unit in [
                ("Жир", batch.fat_percent, "%"),
                ("Белок", batch.protein_percent, "%"),
                ("Кислотность", batch.acidity, "°Т"),
                ("Плотность", batch.density, "кг/м³"),
                ("Соматические клетки", Decimal("280"), "тыс/см³"),
            ]:
                db.add(QualityIndicator(batch_id=batch.id, name=name, value=value, unit=unit,
                                        recorded_at=datetime.now(timezone.utc),
                                        recorded_by=users["lab"].id, source="lab"))

        acceptances = []
        for index, batch in enumerate(batches[:5]):
            supplier = suppliers[index % len(suppliers)]
            price = supplier.base_price_per_kg
            amount = (batch.credited_weight_kg * price).quantize(Decimal("0.01"))
            surcharge = (amount * Decimal("0.03")).quantize(Decimal("0.01"))
            acceptance = Acceptance(
                doc_number=f"АП-{base_day.year}-{2001 + index}", batch_id=batch.id,
                supplier_id=supplier.id, acceptance_date=batch.arrival_datetime.date(),
                lab_results={"fat": str(batch.fat_percent), "protein": str(batch.protein_percent),
                             "acidity": "17", "grade": batch.grade},
                grade=batch.grade, physical_weight_kg=batch.physical_weight_kg,
                credited_weight_kg=batch.credited_weight_kg, fat_kg=batch.fat_kg,
                protein_kg=batch.protein_kg, price_per_kg=price, base_amount=amount,
                surcharges={"cooling": str(surcharge), "total": str(surcharge)},
                manual_adjustment=Decimal("0"), total_amount=amount + surcharge,
                calculation_details={"base_fat": str(supplier.base_fat_percent),
                                     "formula": "зачёт = физический вес × жир / базовый жир"},
                is_confirmed=True, confirmed_by=users["economist"].id,
                confirmed_at=datetime.now(timezone.utc), created_by=users["economist"].id,
            )
            db.add(acceptance)
            acceptances.append(acceptance)
        await db.flush()

        for index, acceptance in enumerate(acceptances):
            db.add(Receipt(number=f"КВ-{base_day.year}-{3001 + index}",
                           receipt_date=acceptance.acceptance_date,
                           batch_id=acceptance.batch_id, supplier_id=acceptance.supplier_id,
                           acceptance_id=acceptance.id, amount=acceptance.total_amount))

        # ---------- взаиморасчёты ----------
        for index, supplier in enumerate(suppliers):
            for period_index in range(2):
                month = (base_day.replace(day=1) - timedelta(days=1 + 30 * period_index))
                period = month.strftime("%Y-%m")
                accrued = d(str(18000 + index * 2500 + period_index * 3000))
                paid = (accrued - d(str(2500 + index * 400))).quantize(Decimal("0.01"))
                db.add(Settlement(
                    supplier_id=supplier.id, period=period,
                    payment_date=base_day - timedelta(days=5 + index),
                    doc_number=f"ПЛ-{period}-{index + 1}", accrued_amount=accrued,
                    paid_amount=paid, debt_amount=accrued - paid, note="Оплата по договору",
                    created_by=users["accountant"].id,
                ))

        # ---------- расхождения ----------
        reasons = [
            ("quantity", "Недолив по сравнению с ТТН", "4100", "4020", "open"),
            ("quality", "Кислотность выше нормы", "18", "21", "closed"),
            ("quality", "Соматические клетки выше нормы", "280", "420", "open"),
            ("quantity", "Расхождение веса при повторном взвешивании", "5600", "5520", "closed"),
            ("quality", "Посторонний запах", "чистый", "кислый", "open"),
        ]
        for index, (kind, reason, declared, actual, status) in enumerate(reasons):
            db.add(DiscrepancyAct(
                act_number=f"РАС-{base_day.year}-{4001 + index}",
                batch_id=batches[index].id, kind=kind, reason=reason,
                declared_value=declared, actual_value=actual,
                decision="Снижена цена на 5%" if status == "closed" else None,
                penalty_amount=d("150.00") if status == "closed" else Decimal("0"),
                penalty_reason="По условиям договора" if status == "closed" else None,
                status=status,
                resolved_at=datetime.now(timezone.utc) if status == "closed" else None,
                created_by=users["receiver"].id,
            ))

        # ---------- продукция и прослеживаемость ----------
        products = []
        for index, (name, quantity, line) in enumerate(PRODUCTS):
            product = ProductBatch(
                batch_number=f"ПР-{base_day.year}-{5001 + index}", product_name=name,
                production_date=base_day - timedelta(days=index % 3), line=line,
                quantity_kg=d(str(quantity)), extra={"fat": "3.2" if index == 0 else "2.5"},
            )
            db.add(product)
            products.append(product)
        await db.flush()
        for product in products:
            for batch in batches[:3]:
                db.add(RawBatchProductBatch(raw_batch_id=batch.id, product_batch_id=product.id))

        # ---------- планы приёмки ----------
        for index, supplier in enumerate(suppliers):
            db.add(IntakePlan(plan_date=base_day + timedelta(days=1), supplier_id=supplier.id,
                              planned_weight_kg=d(str(5000 + index * 500)),
                              note="План на завтра", created_by=users["economist"].id))

        # ---------- интеграции ----------
        for index, system in enumerate(["1c", "counters", "lab", "warehouse", "1c"]):
            db.add(IntegrationLog(
                system=system, direction="out", operation="sync_batch",
                entity_type="raw_batch", entity_id=str(batches[index].id),
                status="ok" if index != 3 else "skipped",
                request_payload={"batch_no": batches[index].batch_no},
                response_payload={"result": "accepted"} if index != 3 else {"reason": "нет адреса"},
                idempotency_key=f"demo-{system}-{index}", attempt_count=1,
                processed_at=datetime.now(timezone.utc),
            ))

        # ---------- уведомления ----------
        for index, (event, subject) in enumerate([
            ("discrepancies", "Новое расхождение по партии"),
            ("debts", "Задолженность поставщика"),
            ("quality", "Показатели качества ниже нормы"),
            ("requests", "Новая заявка на доступ"),
            ("stuck", "Партия долго в лаборатории"),
        ]):
            db.add(NotificationFeed(user_id=users["admin"].id, event=event, subject=subject,
                                    body="Демонстрационное уведомление для проверки журнала."))

        await db.flush()

    print("Демо-данные добавлены:")
    print("  поставщиков: 5, партий: 6, качество: 30 показателей, актов: 5, квитанций: 5")
    print("  взаиморасчётов: 10, расхождений: 5, смен: 6, продукции: 5, планов: 5")
    print("  интеграций: 5, уведомлений: 5")
    if created_users:
        print("Созданы пользователи:")
        for login, password in created_users:
            print(f"  {login} / {password}")


if __name__ == "__main__":
    asyncio.run(main())
