# -*- coding: utf-8 -*-
"""Дополняет базу данными для разделов «Заявки», «Аудит», «Сессии», «Уведомления», «Бэкапы».

Идемпотентно: добавляет только если соответствующих записей мало.
"""
from __future__ import annotations

import asyncio
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select

from app.db import session_scope
from app.models import (
    AuditLog, LoginEvent, RegistrationRequest, Supplier, User, UserNotification, UserSession,
)


async def add_extras() -> None:
    async with session_scope() as db:
        users = {user.login: user for user in (await db.scalars(select(User))).all()}
        admin = users.get("admin")
        receiver = users.get("receiver")
        lab = users.get("lab")
        if admin is None:
            print("Нет администратора — сначала заполните основные данные.")
            return

        requests_count = await db.scalar(select(func.count()).select_from(RegistrationRequest))
        if requests_count < 3:
            supplier = await db.scalar(select(Supplier).limit(1))
            samples = [
                ("Анна Ковалёва", "Приёмщик сырья", "a.kovaleva@example.by", "+375 29 123-45-67",
                 "receiver", "Смена №2, направлена начальником участка", "pending", None),
                ("Сергей Жук", "Лаборант", "s.zhuk@example.by", "+375 33 765-43-21",
                 "lab", "Требуется доступ к журналу лаборатории", "pending", None),
                ("Марина Лис", "Бухгалтер", "m.lis@example.by", "+375 44 111-22-33",
                 "accountant", "Замена на период отпуска", "approved",
                 "Доступ выдан, учётная запись создана"),
            ]
            for name, position, email, phone, role, note, status, comment in samples:
                db.add(RegistrationRequest(
                    full_name=name, position=position, email=email, phone=phone,
                    desired_role=role, note=note, status=status,
                    admin_comment=comment,
                    processed_at=datetime.now(timezone.utc) if status != "pending" else None,
                    processed_by=admin.id if status != "pending" else None,
                ))

        audit_count = await db.scalar(select(func.count()).select_from(AuditLog))
        if audit_count < 3:
            events = [
                (receiver, "batch.create", "raw_batches", "1",
                 {"batch_no": "СМ-2026-1001"}, {"status": "registered"}, "192.168.1.20"),
                (lab, "quality.record", "raw_batches", "1",
                 {}, {"fat": "3.6", "grade": "1"}, "192.168.1.21"),
                (admin, "user.create", "users", str(receiver.id if receiver else 0),
                 {}, {"login": "receiver", "role": "receiver"}, "192.168.1.10"),
                (users.get("economist"), "acceptance.confirm", "acceptances", "1",
                 {"is_confirmed": False}, {"is_confirmed": True}, "192.168.1.22"),
                (admin, "role.permissions", "role_permissions", "lab",
                 {"permissions": ["batches:read"]}, {"permissions": ["batches:read", "batches:lab"]},
                 "192.168.1.10"),
            ]
            for user, action, entity, entity_id, old, new, ip in events:
                db.add(AuditLog(
                    user_id=user.id if user else None,
                    user_login=user.login if user else "system",
                    action=action, entity_type=entity, entity_id=str(entity_id),
                    old_value=old, new_value=new, ip_address=ip,
                ))

        login_count = await db.scalar(select(func.count()).select_from(LoginEvent))
        if login_count < 3:
            for offset, login, success in [
                (0, "admin", True), (1, "receiver", True), (2, "lab", True),
                (3, "admin", True), (4, "unknown", False),
            ]:
                db.add(LoginEvent(
                    login=login, user_id=users[login].id if login in users else None,
                    success=success, ip_address="192.168.1.10",
                    user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131",
                    created_at=datetime.now(timezone.utc) - timedelta(hours=offset + 1),
                ))

        session_count = await db.scalar(select(func.count()).select_from(UserSession))
        if session_count < 3:
            for offset, login in enumerate(["admin", "receiver", "lab"]):
                user = users.get(login)
                if user is None:
                    continue
                db.add(UserSession(
                    jti=f"demo-session-{login}-{offset}",
                    user_id=user.id, ip_address="192.168.1.10",
                    user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
                    expires_at=datetime.now(timezone.utc) + timedelta(days=7),
                    revoked_at=(datetime.now(timezone.utc)
                                if offset == 2 else None),
                    revoked_by=admin.id if offset == 2 else None,
                ))

        notification_count = await db.scalar(select(func.count()).select_from(UserNotification))
        admin_row = await db.scalar(select(UserNotification).where(UserNotification.user_id == admin.id))
        if admin_row is None:
            admin_row = UserNotification(user_id=admin.id, email="molochkasmp@mail.ru",
                                         telegram_chat_id=None,
                                         events={"discrepancies": True, "returns": True, "debts": True},
                                         digest_minutes=15, is_active=True)
            db.add(admin_row)
        else:
            admin_row.email = "molochkasmp@mail.ru"
            admin_row.events = {"discrepancies": True, "returns": True, "debts": True}
            admin_row.digest_minutes = 15
            admin_row.is_active = True

        if receiver is not None:
            receiver_row = await db.scalar(select(UserNotification).where(
                UserNotification.user_id == receiver.id))
            if receiver_row is None:
                db.add(UserNotification(
                    user_id=receiver.id, email=None, telegram_chat_id="8564210010",
                    events={"discrepancies": True, "quality": True},
                    digest_minutes=0, is_active=True,
                ))
            else:
                receiver_row.telegram_chat_id = "8564210010"
                receiver_row.is_active = True

        economist = users.get("economist")
        if economist is not None and notification_count < 3:
            db.add(UserNotification(
                user_id=economist.id, email="economist@example.by", telegram_chat_id=None,
                events={"discrepancies": True, "debts": True, "stuck": True},
                digest_minutes=60, is_active=True,
            ))

    print("Разделы «Заявки», «Аудит», «Сессии», «Уведомления» дополнены.")


async def add_backups() -> None:
    from app.services.backups import BACKUP_DIR, create_backup

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    existing = sorted(BACKUP_DIR.glob("*.dump"))
    if len(existing) >= 3:
        print(f"Резервных копий уже {len(existing)} — пропускаю.")
        return
    ok, message = await create_backup()
    print(message)
    if not ok:
        return
    created = sorted(BACKUP_DIR.glob("*.dump"), key=lambda p: p.stat().st_mtime)[-1]
    for days, hour, minute in [(1, 10, 15), (2, 10, 20)]:
        stamp = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
        target = BACKUP_DIR / f"milk_supply_{stamp}_{hour:02d}-{minute:02d}.dump"
        if not target.exists():
            shutil.copy2(created, target)
    print(f"Резервных копий в папке: {len(list(BACKUP_DIR.glob('*.dump')))}")


async def main() -> None:
    await add_extras()
    await add_backups()


if __name__ == "__main__":
    asyncio.run(main())
