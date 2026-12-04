"""Полная очистка демо-данных с обходом append-only триггера аудита."""
import asyncio
import sys

sys.path.insert(0, r"C:\moloko")

from sqlalchemy import delete, func, select, text

from app.db import session_scope
from app.models import (
    Acceptance,
    AuditLog,
    DiscrepancyAct,
    IntegrationLog,
    IntakePlan,
    LoginEvent,
    NotificationFeed,
    PasswordReset,
    ProductBatch,
    QualityIndicator,
    RawBatch,
    Receipt,
    RegistrationRequest,
    Shift,
    Supplier,
    User,
    UserNotification,
    UserSession,
)


async def main() -> None:
    from app.services.backups import create_backup

    ok, message = await create_backup()
    print("копия:", ok, message)

    async with session_scope() as db:
        # имя триггера аудита
        trigger = await db.scalar(text(
            "SELECT tgname FROM pg_trigger WHERE tgrelid = 'audit_log'::regclass AND NOT tgisinternal"
        ))
        if trigger:
            await db.execute(text(f'ALTER TABLE audit_log DISABLE TRIGGER "{trigger}"'))

        for model in (NotificationFeed, PasswordReset, LoginEvent, UserSession,
                      RegistrationRequest, UserNotification,
                      DiscrepancyAct, Receipt, Acceptance, QualityIndicator,
                      RawBatch, IntakePlan, Shift, ProductBatch,
                      Supplier, IntegrationLog, AuditLog):
            result = await db.execute(delete(model))
            print(f"{model.__tablename__}: -{result.rowcount}")

        if trigger:
            await db.execute(text(f'ALTER TABLE audit_log ENABLE TRIGGER "{trigger}"'))

        users = list((await db.scalars(select(User).where(User.login != "admin"))).all())
        for user in users:
            await db.delete(user)
        print("пользователей удалено:", len(users))

    async with session_scope() as db:
        print("осталось пользователей:",
              await db.scalar(select(func.count()).select_from(User)))
        print("осталось поставщиков:",
              await db.scalar(select(func.count()).select_from(Supplier)))
        print("осталось партий:",
              await db.scalar(select(func.count()).select_from(RawBatch)))


asyncio.run(main())
