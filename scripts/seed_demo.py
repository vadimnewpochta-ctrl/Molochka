# -*- coding: utf-8 -*-
"""Полное реалистичное наполнение сайта за 60 дней.

Идемпотентно: если поставщики уже есть — ничего не добавляет.
Запускается автоматически при первом старте через ЗАПУСТИТЬ_САЙТ.bat.
"""
from __future__ import annotations

import asyncio
import random
import sys
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select

from app.config import settings
from app.db import session_scope
from app.models import (
    Acceptance, AuditLog, BatchDraft, DiscrepancyAct, IntegrationLog, IntakePlan, LoginEvent,
    NotificationFeed, PasswordReset, ProductBatch, QualityIndicator, RawBatch,
    RawBatchProductBatch, Receipt, RegistrationRequest, Settlement, Shift, Supplier, User,
    UserNotification, UserSession,
)
from app.models.enums import BatchStatus, UserRole
from app.security import hash_password

RND = random.Random(20261214)

USERS = [
    ("admin", "Кравцов Игорь Петрович", UserRole.admin, "Milk-DTmVxRYA"),
    ("receiver", "Жукова Елена Викторовна", UserRole.receiver, "Recv-vsGJiA9p"),
    ("lab", "Сидорович Ольга Николаевна", UserRole.lab, "Lab-g6Tx9HeV"),
    ("economist", "Мельник Андрей Игоревич", UserRole.economist, "Econ-S5ue2COc"),
    ("accountant", "Лис Марина Александровна", UserRole.accountant, "Acc-ENkhUg3y"),
    ("manager", "Гончаров Виктор Павлович", UserRole.manager, "Mgr-GHYGYA5B"),
]

SUPPLIERS = [
    ("КФХ «Заря» Сморгонский", "190123456", "Д-14/2026", "Сморгонский", "farm", "3,60", "3,10", "1,02"),
    ("ОАО «Сморгонь-Агро»", "190234567", "Д-15/2026", "Сморгонский", "farm", "3,55", "3,05", "0,98"),
    ("КФХ «Рассвет» Ошмянский", "190345678", "Д-16/2026", "Ошмянский", "farm", "3,65", "3,15", "1,05"),
    ("УП «Молоко-Плюс»", "190456789", "Д-17/2026", "Сморгонский", "private", "3,50", "3,00", "0,95"),
    ("КФХ «Нива» Ивьевский", "190567890", "Д-18/2026", "Ивьевский", "farm", "3,70", "3,20", "1,08"),
    ("СПК «Молодечненский»", "190678901", "Д-19/2026", "Молодечненский", "farm", "3,58", "3,08", "1,00"),
    ("ОАО «Вилейка-Агро»", "190789012", "Д-20/2026", "Вилейский", "farm", "3,62", "3,12", "1,03"),
    ("КФХ «Луговое»", "190890123", "Д-21/2026", "Сморгонский", "private", "3,52", "3,02", "0,96"),
    ("КФХ «Бережок»", "190901234", "Д-22/2026", "Ошмянский", "farm", "3,66", "3,16", "1,06"),
    ("УП «Сморгонь-Молоко»", "190012345", "Д-23/2026", "Сморгонский", "farm", "3,60", "3,10", "1,01"),
    ("КФХ «Полесское»", "190135792", "Д-24/2026", "Ивьевский", "farm", "3,57", "3,07", "0,99"),
    ("ОАО «Залесье»", "190246813", "Д-25/2026", "Молодечненский", "farm", "3,64", "3,14", "1,04"),
]

DRIVERS = ["Ковальчук А. И.", "Петров С. М.", "Борисов Д. А.", "Савчук В. П.", "Мороз И. В.",
           "Лебедев К. О.", "Гриневич О. Н.", "Козлов Р. Е.", "Шевчук П. А.", "Данилов М. Ю."]
MACHINES = ["А123ВЕ-7", "В456ОР-7", "Е789КХ-7", "К321МН-7", "М654ТР-7", "Н987УС-7", "О147АВ-7",
            "Р258ВС-7", "Т369ЕК-7", "У741МН-7", "Х852ОР-7", "С963ТХ-7", "В174ММ-7", "К285НН-7"]
PRODUCTS = [
    ("Молоко пастеризованное 3,2%", "Линия №1"),
    ("Молоко пастеризованное 2,5%", "Линия №1"),
    ("Кефир 2,5%", "Линия №2"),
    ("Сметана 15%", "Линия №2"),
    ("Творог 5%", "Линия №3"),
]
DISCREPANCY_REASONS = [
    ("quantity", "Недолив по сравнению с ТТН"),
    ("quantity", "Расхождение веса при повторном взвешивании"),
    ("quality", "Кислотность выше нормы"),
    ("quality", "Соматические клетки выше нормы"),
    ("quality", "Посторонний запах"),
    ("quality", "Сниженная плотность"),
]


def d(value: str) -> Decimal:
    return Decimal(value.replace(",", "."))


def grade_for(fat: Decimal, acidity: Decimal, density: Decimal, somatic: int) -> str:
    if fat >= Decimal("3.6") and acidity <= Decimal("18") and density >= Decimal("1028") and somatic <= 500:
        return "1"
    if fat >= Decimal("3.4") and acidity <= Decimal("20") and density >= Decimal("1027") and somatic <= 1000:
        return "2"
    return "3"


async def main() -> None:
    async with session_scope() as db:
        existing = await db.scalar(select(func.count()).select_from(Supplier))
        if existing:
            print(f"Данные уже есть (поставщиков: {existing}) — пропускаю.")
            return

        # ---------- пользователи с реальными именами ----------
        users: dict[str, User] = {}
        for login, full_name, role, password in USERS:
            user = await db.scalar(select(User).where(User.login == login))
            if user is None:
                user = User(login=login, full_name=full_name, role=role,
                            password_hash=hash_password(password), is_active=True)
                db.add(user)
            else:
                user.full_name = full_name
            await db.flush()
            users[login] = user

        # ---------- поставщики ----------
        suppliers: list[Supplier] = []
        for name, unp, contract, region, kind, fat, protein, price in SUPPLIERS:
            supplier = Supplier(
                name=name, unp=unp, contract_number=contract,
                contract_date=date.today() - timedelta(days=RND.randint(60, 200)),
                region=region, supplier_type=kind, base_fat_percent=d(fat),
                base_protein_percent=d(protein), base_price_per_kg=d(price), is_active=True,
                grade_prices={"1": str(d(price)), "2": str(d(price) - Decimal("0.08")),
                              "3": str(d(price) - Decimal("0.15"))},
                surcharge_rates={"cooling": "0.03", "population": "0.05"},
                contacts={"phone": "+375 29 " + f"{RND.randint(100,999)}-{RND.randint(10,99)}-{RND.randint(10,99)}"},
            )
            db.add(supplier)
            suppliers.append(supplier)
        await db.flush()

        # ---------- смены за 30 дней + текущая ----------
        for day_offset in range(30, 0, -1):
            day = date.today() - timedelta(days=day_offset)
            db.add(Shift(
                opened_at=datetime.combine(day, time(6, 0), tzinfo=settings.tz),
                closed_at=datetime.combine(day, time(18, 0), tzinfo=settings.tz),
                opened_by=users["receiver"].id, closed_by=users["receiver"].id,
                is_open=False, note="Смена приёмки",
            ))
        db.add(Shift(
            opened_at=datetime.combine(date.today(), time(6, 0), tzinfo=settings.tz),
            opened_by=users["receiver"].id, is_open=True, note="Текущая смена",
        ))

        # ---------- партии за 60 дней ----------
        batches: list[RawBatch] = []
        today = date.today()
        counter = 0
        for day_offset in range(59, -1, -1):
            day = today - timedelta(days=day_offset)
            count = 2 + (1 if RND.random() < 0.55 else 0) + (1 if day.weekday() < 5 and RND.random() < 0.25 else 0)
            for k in range(count):
                counter += 1
                supplier = RND.choice(suppliers)
                hour = RND.choice([6, 7, 8, 9, 10, 11, 13, 14, 15, 16])
                arrival = datetime.combine(day, time(hour, RND.randint(0, 55)), tzinfo=settings.tz)
                physical = d(str(RND.randrange(4200, 9200, 20)))
                fat = d(f"{RND.randint(34, 43) / 10:.1f}")
                protein = d(f"{RND.randint(285, 335) / 100:.2f}")
                acidity = d(f"{RND.randint(156, 205) / 10:.1f}")
                density = d(str(RND.randint(1026, 1033)))
                somatic = RND.randint(160, 780)
                grade = grade_for(fat, acidity, density, somatic)

                if day_offset == 0 and k >= count - 2:
                    status = BatchStatus.lab_control
                elif day_offset == 1 and k == 0:
                    status = BatchStatus.lab_control
                elif grade == "3" or RND.random() < 0.04:
                    status = BatchStatus.accepted_with_discrepancy
                else:
                    status = BatchStatus.accepted

                credited = (physical * fat / supplier.base_fat_percent).quantize(Decimal("0.01"))
                batch = RawBatch(
                    supplier_id=supplier.id, batch_no=f"СМ-{day.year}-{counter:04d}",
                    external_id=f"TTN-{counter:05d}", external_system="1c",
                    arrival_datetime=arrival, machine_number=RND.choice(MACHINES),
                    driver_name=RND.choice(DRIVERS), declared_weight_kg=physical,
                    physical_weight_kg=physical, weight_source="manual",
                    fat_percent=fat, protein_percent=protein, density=density,
                    acidity=acidity, temperature=d(f"{RND.randint(3, 6)}.0"),
                    purity_group=1 if RND.random() < 0.8 else 2, somatic_cells=somatic,
                    kmafanm=RND.randint(20, 90), organoleptic="чистый, без посторонних запахов",
                    quality_recorded_at=arrival + timedelta(minutes=RND.randint(20, 70)),
                    grade=grade, credited_weight_kg=credited,
                    fat_kg=(credited * fat / 100).quantize(Decimal("0.01")),
                    protein_kg=(credited * protein / 100).quantize(Decimal("0.01")),
                    status=status, is_cooled=True, is_delivered=True,
                    created_by=users["receiver"].id,
                )
                db.add(batch)
                batches.append(batch)
        await db.flush()

        # ---------- показатели качества ----------
        for batch in batches:
            now = batch.quality_recorded_at or datetime.now(settings.tz)
            items = [
                ("Жир", batch.fat_percent, "%"),
                ("Белок", batch.protein_percent, "%"),
                ("Кислотность", batch.acidity, "°Т"),
                ("Плотность", batch.density, "кг/м³"),
                ("Соматические клетки", Decimal(batch.somatic_cells), "тыс/см³"),
                ("Группа чистоты", Decimal(batch.purity_group or 1), "гр."),
            ]
            for name, value, unit in items:
                db.add(QualityIndicator(batch_id=batch.id, name=name, value=value, unit=unit,
                                        recorded_at=now, recorded_by=users["lab"].id, source="lab"))

        # ---------- акты и квитанции ----------
        accepted = [b for b in batches if b.status in (BatchStatus.accepted,
                                                      BatchStatus.accepted_with_discrepancy)]
        acceptances: list[Acceptance] = []
        for index, batch in enumerate(accepted, start=1):
            supplier = next(s for s in suppliers if s.id == batch.supplier_id)
            price = supplier.base_price_per_kg
            amount = (batch.credited_weight_kg * price).quantize(Decimal("0.01"))
            surcharge = (amount * Decimal("0.03")).quantize(Decimal("0.01"))
            confirmed = batch.arrival_datetime < datetime.now(settings.tz) - timedelta(hours=3)
            acceptance = Acceptance(
                doc_number=f"АП-{batch.arrival_datetime.year}-{index:04d}", batch_id=batch.id,
                supplier_id=supplier.id, acceptance_date=batch.arrival_datetime.date(),
                lab_results={"fat": str(batch.fat_percent), "protein": str(batch.protein_percent),
                             "acidity": str(batch.acidity), "grade": batch.grade},
                grade=batch.grade, physical_weight_kg=batch.physical_weight_kg,
                credited_weight_kg=batch.credited_weight_kg, fat_kg=batch.fat_kg,
                protein_kg=batch.protein_kg, price_per_kg=price, base_amount=amount,
                surcharges={"cooling": str(surcharge), "total": str(surcharge)},
                manual_adjustment=Decimal("0"), total_amount=amount + surcharge,
                calculation_details={"base_fat": str(supplier.base_fat_percent),
                                     "formula": "зачёт = физический вес × жир / базовый жир"},
                is_confirmed=confirmed, confirmed_by=users["economist"].id if confirmed else None,
                confirmed_at=batch.arrival_datetime + timedelta(minutes=90) if confirmed else None,
                created_by=users["economist"].id,
            )
            db.add(acceptance)
            acceptances.append(acceptance)
        await db.flush()

        for index, acceptance in enumerate(acceptances, start=1):
            db.add(Receipt(number=f"КВ-{acceptance.acceptance_date.year}-{index:04d}",
                           receipt_date=acceptance.acceptance_date,
                           batch_id=acceptance.batch_id, supplier_id=acceptance.supplier_id,
                           acceptance_id=acceptance.id, amount=acceptance.total_amount))

        # ---------- взаиморасчёты по месяцам ----------
        months = []
        first = today.replace(day=1)
        for back in range(0, 4):
            year = first.year
            month = first.month - back
            while month <= 0:
                month += 12
                year -= 1
            months.append(f"{year}-{month:02d}")
        for period in months:
            for supplier in suppliers:
                month_sum = sum((a.total_amount for a in acceptances
                                 if a.supplier_id == supplier.id
                                 and a.acceptance_date.strftime("%Y-%m") == period), Decimal("0"))
                accrued = (month_sum + Decimal(RND.randrange(0, 15000, 500))).quantize(Decimal("0.01"))
                if accrued == 0:
                    continue
                if period == months[0]:
                    paid = (accrued * Decimal("0.45")).quantize(Decimal("0.01"))
                else:
                    paid = (accrued * Decimal(RND.choice(["1.0", "1.0", "0.9", "0.75"]))).quantize(Decimal("0.01"))
                db.add(Settlement(
                    supplier_id=supplier.id, period=period,
                    payment_date=datetime.strptime(period + "-25", "%Y-%m-%d").date(),
                    doc_number=f"ПЛ-{period}-{suppliers.index(supplier) + 1:02d}",
                    accrued_amount=accrued, paid_amount=paid,
                    debt_amount=(accrued - paid).quantize(Decimal("0.01")),
                    note="Оплата по договору", created_by=users["accountant"].id,
                ))

        # ---------- расхождения ----------
        pick = RND.sample(batches, 16)
        for index, batch in enumerate(pick, start=1):
            kind, reason = RND.choice(DISCREPANCY_REASONS)
            closed = RND.random() < 0.6
            db.add(DiscrepancyAct(
                act_number=f"РАС-{batch.arrival_datetime.year}-{index:04d}", batch_id=batch.id,
                kind=kind, reason=reason,
                declared_value=str(batch.physical_weight_kg) if kind == "quantity" else "по ТТН",
                actual_value=str(batch.physical_weight_kg - Decimal("40")) if kind == "quantity" else "по анализу",
                decision="Снижена цена на 5%" if closed else None,
                penalty_amount=Decimal(str(RND.choice([0, 120, 150, 200]))) if closed else Decimal("0"),
                penalty_reason="По условиям договора" if closed else None,
                status="closed" if closed else "open",
                resolved_at=batch.arrival_datetime + timedelta(days=2) if closed else None,
                created_by=users["receiver"].id,
            ))

        # ---------- продукция и прослеживаемость ----------
        products: list[ProductBatch] = []
        for index in range(1, 21):
            name, line = RND.choice(PRODUCTS)
            day = today - timedelta(days=RND.randint(0, 20))
            product = ProductBatch(
                batch_number=f"ПР-{today.year}-{index:04d}", product_name=name,
                production_date=day, line=line, quantity_kg=d(str(RND.randrange(1500, 12000, 100))),
                extra={"fat": "3.2" if "3,2" in name else "2.5"},
            )
            db.add(product)
            products.append(product)
        await db.flush()
        for product in products:
            candidates = [b for b in accepted if b.arrival_datetime.date() <= product.production_date]
            for batch in RND.sample(candidates[-30:] or accepted[-10:], min(3, len(candidates[-30:] or accepted[-10:]))):
                db.add(RawBatchProductBatch(raw_batch_id=batch.id, product_batch_id=product.id))

        # ---------- планы приёмки на 7 дней ----------
        for offset in range(1, 8):
            day = today + timedelta(days=offset)
            for supplier in RND.sample(suppliers, 6):
                db.add(IntakePlan(plan_date=day, supplier_id=supplier.id,
                                  planned_weight_kg=d(str(RND.randrange(3000, 8000, 500))),
                                  note="План поставки", created_by=users["economist"].id))

        # ---------- интеграции ----------
        for index in range(40):
            batch = RND.choice(batches)
            system = RND.choice(["1c", "counters", "lab", "warehouse"])
            status = RND.choice(["ok", "ok", "ok", "ok", "skipped", "error"])
            db.add(IntegrationLog(
                system=system, direction="out", operation="sync_batch",
                entity_type="raw_batch", entity_id=str(batch.id), status=status,
                request_payload={"batch_no": batch.batch_no},
                response_payload={"result": "accepted"} if status == "ok" else {"reason": "нет адреса"},
                error="timeout" if status == "error" else None,
                idempotency_key=f"sync-{system}-{batch.id}", attempt_count=1,
                processed_at=batch.arrival_datetime + timedelta(minutes=RND.randint(5, 40)),
            ))

        # ---------- уведомления-лента ----------
        subjects = [
            ("discrepancies", "Новое расхождение по партии"),
            ("debts", "Задолженность поставщика выше нормы"),
            ("quality", "Показатели качества ниже нормы"),
            ("requests", "Новая заявка на доступ"),
            ("stuck", "Партия долго находится в лаборатории"),
            ("returns", "Оформлен возврат партии"),
        ]
        for index in range(24):
            event, subject = subjects[index % len(subjects)]
            db.add(NotificationFeed(user_id=RND.choice([users["admin"].id, users["manager"].id]),
                                    event=event, subject=subject,
                                    body=f"Событие от {(today - timedelta(days=index % 14)).strftime('%d.%m.%Y')}."))

        # ---------- заявки ----------
        requests = [
            ("Анна Ковалёва", "Приёмщик сырья", "a.kovaleva@example.by", "+375 29 123-45-67", "receiver",
             "Смена №2, направлена начальником участка", "pending", None),
            ("Сергей Жук", "Лаборант", "s.zhuk@example.by", "+375 33 765-43-21", "lab",
             "Требуется доступ к журналу лаборатории", "pending", None),
            ("Марина Лис", "Бухгалтер", "m.lis@example.by", "+375 44 111-22-33", "accountant",
             "Замена на период отпуска", "approved", "Доступ выдан, учётная запись создана"),
            ("Павел Дорош", "Экономист", "p.dorosh@example.by", "+375 29 555-44-33", "economist",
             "Новый сотрудник планово-экономического отдела", "approved", "Доступ выдан"),
            ("Ирина Волк", "Руководитель", "i.volk@example.by", "+375 33 222-11-00", "manager",
             "Просмотр отчётов и аналитики", "rejected", "Не указано обоснование"),
            ("Дмитрий Кот", "Приёмщик сырья", "d.kot@example.by", "+375 44 777-66-55", "receiver",
             "Прошу доступ к приёмке", "pending", None),
        ]
        for name, position, email, phone, role, note, status, comment in requests:
            db.add(RegistrationRequest(
                full_name=name, position=position, email=email, phone=phone,
                desired_role=role, note=note, status=status, admin_comment=comment,
                processed_at=datetime.now(settings.tz) if status != "pending" else None,
                processed_by=users["admin"].id if status != "pending" else None,
            ))

        # ---------- аудит ----------
        actions = [
            ("batch.create", "raw_batches"), ("quality.record", "raw_batches"),
            ("acceptance.confirm", "acceptances"), ("receipt.create", "receipts"),
            ("settlement.create", "settlements"), ("user.login", "users"),
            ("role.permissions", "role_permissions"), ("supplier.update", "suppliers"),
        ]
        for index in range(60):
            action, entity = RND.choice(actions)
            actor = RND.choice([users["admin"], users["receiver"], users["lab"],
                                users["economist"], users["accountant"]])
            when = datetime.now(settings.tz) - timedelta(days=RND.randint(0, 45), hours=RND.randint(0, 20))
            db.add(AuditLog(
                user_id=actor.id, user_login=actor.login, action=action, entity_type=entity,
                entity_id=str(RND.randint(1, 100)), old_value={}, new_value={"status": "ok"},
                ip_address=f"192.168.1.{RND.randint(10, 60)}", created_at=when,
            ))

        # ---------- входы и сессии ----------
        for index in range(60):
            login = RND.choice([u.login for u in users.values()])
            success = RND.random() > 0.06
            db.add(LoginEvent(
                login=login, user_id=users[login].id if success else None, success=success,
                ip_address=f"192.168.1.{RND.randint(10, 60)}",
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131",
                created_at=datetime.now(settings.tz) - timedelta(days=RND.randint(0, 40), hours=RND.randint(0, 23)),
            ))
        for index, user in enumerate(list(users.values()) * 3):
            expired = index % 4 == 0
            db.add(UserSession(
                jti=f"session-{user.login}-{index:03d}", user_id=user.id,
                ip_address=f"192.168.1.{RND.randint(10, 60)}",
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
                expires_at=datetime.now(settings.tz) + timedelta(days=RND.randint(1, 14)),
                revoked_at=datetime.now(settings.tz) if expired else None,
                revoked_by=users["admin"].id if expired else None,
            ))

        # ---------- личные уведомления ----------
        db.add(UserNotification(user_id=users["admin"].id, email="molochkasmp@mail.ru",
                                events={"discrepancies": True, "returns": True, "debts": True},
                                digest_minutes=15, is_active=True))
        db.add(UserNotification(user_id=users["receiver"].id, telegram_chat_id="8564210010",
                                events={"discrepancies": True, "quality": True},
                                digest_minutes=0, is_active=True))
        db.add(UserNotification(user_id=users["economist"].id, email="economist@example.by",
                                events={"discrepancies": True, "debts": True, "stuck": True},
                                digest_minutes=60, is_active=True))
        db.add(UserNotification(user_id=users["accountant"].id, email="accountant@example.by",
                                events={"debts": True, "returns": True},
                                digest_minutes=60, is_active=True))

        # ---------- черновики и сбросы пароля ----------
        for key in ("receiver-draft-1", "receiver-draft-2"):
            db.add(BatchDraft(user_id=users["receiver"].id, draft_key=key,
                              payload={"supplier_id": suppliers[0].id, "weight": 5200}))
        for user in (users["admin"], users["receiver"]):
            db.add(PasswordReset(user_id=user.id, token_hash=f"{user.id:064d}",
                                 expires_at=datetime.now(settings.tz) - timedelta(days=2),
                                 used_at=datetime.now(settings.tz) - timedelta(days=2, hours=1)))

        await db.flush()

    print("Данные добавлены:")
    print(f"  поставщиков: {len(SUPPLIERS)}, партий: {len(batches)}, показателей: {len(batches) * 6}")
    print(f"  актов: {len(acceptances)}, квитанций: {len(acceptances)}")
    print("  взаиморасчёты: 4 месяца, продукция: 20, планы: 42, уведомления: 24")
    print("  заявки: 6, аудит: 60, входы: 60, сессии: 18, интеграции: 40")
    print("  Пользователи (логин / пароль):")
    for login, _, _, password in USERS:
        print(f"    {login:10} {password}")


if __name__ == "__main__":
    asyncio.run(main())
