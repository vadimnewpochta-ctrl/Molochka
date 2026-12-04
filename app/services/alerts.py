"""Фоновые предупреждения: партия слишком долго на лабораторном контроле."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

from sqlalchemy import select

from app.config import settings
from app.db import session_scope
from app.models import BatchStatus, RawBatch

log = logging.getLogger("app.alerts")

_notified: set[int] = set()
THRESHOLD_MIN = 15


async def stuck_watch_loop(interval: int = 300) -> None:
    """Каждые 5 минут проверяет очередь лаборатории и шлёт одно уведомление на партию."""
    from app.services import notify as notify_service

    while True:
        try:
            threshold = datetime.now(settings.tz) - timedelta(minutes=THRESHOLD_MIN)
            async with session_scope() as db:
                rows = list((await db.scalars(
                    select(RawBatch).where(RawBatch.status == BatchStatus.lab_control.value)
                    .where(RawBatch.arrival_datetime <= threshold)
                )).all())
            for batch in rows:
                if batch.id in _notified:
                    continue
                minutes = int((datetime.now(settings.tz) - batch.arrival_datetime).total_seconds() // 60)
                await notify_service.notify(
                    f"Партия {batch.batch_no} ждёт лабораторию",
                    f"Машина {batch.machine_number}, поставщик "
                    f"{batch.supplier.name if batch.supplier else '—'}. Ожидание {minutes} мин.",
                    event="stuck",
                )
                _notified.add(batch.id)
                log.info("Уведомление о зависшей партии %s", batch.batch_no)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("Проверка зависших партий: %s", exc)
        await asyncio.sleep(interval)


_quality_notified: set[str] = set()


async def quality_watch_loop(interval: int = 3600) -> None:
    """Раз в час: падение жира или рост кислотности у поставщика за 5 партий."""
    from sqlalchemy import select as _select

    from app.models import RawBatch
    from app.services import notify as notify_service

    while True:
        try:
            async with session_scope() as db:
                rows = (await db.execute(
                    _select(RawBatch.supplier_id, RawBatch.id,
                            RawBatch.fat_percent, RawBatch.acidity,
                            RawBatch.arrival_datetime)
                    .where(RawBatch.fat_percent.isnot(None) | RawBatch.acidity.isnot(None))
                    .order_by(RawBatch.arrival_datetime.desc()).limit(500)
                )).all()
            per_supplier: dict[int, list] = {}
            for supplier_id, batch_id, fat, acidity, created in rows:
                per_supplier.setdefault(supplier_id, []).append((fat, acidity))
            for supplier_id, values in per_supplier.items():
                last5 = values[:5]
                if len(last5) < 5:
                    continue
                fats = [float(v[0]) for v in last5 if v[0] is not None]
                acids = [float(v[1]) for v in last5 if v[1] is not None]
                alert = None
                if len(fats) >= 5 and fats[0] - fats[-1] >= 0.15:
                    alert = f"жир снижается: {fats[-1]:.2f} → {fats[0]:.2f} % за 5 партий"
                elif len(acids) >= 5 and acids[0] - acids[-1] >= 0.6:
                    alert = f"кислотность растёт: {acids[-1]:.2f} → {acids[0]:.2f} °Т за 5 партий"
                if not alert:
                    continue
                key = f"{supplier_id}:{datetime.now(settings.tz).date()}"
                if key in _quality_notified:
                    continue
                _quality_notified.add(key)
                await notify_service.notify("Качество поставщика ухудшается",
                                            f"Поставщик №{supplier_id}: {alert}. Проверьте последние партии.",
                                            event="quality")
                log.info("Оповещение по качеству поставщика %s", supplier_id)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("Контроль качества: %s", exc)
        await asyncio.sleep(interval)


_debt_notified: dict[int, str] = {}


async def debt_watch_loop(interval: int = 86400) -> None:
    """Раз в сутки: долг поставщику не закрыт дольше DEBT_ALERT_DAYS дней."""
    from sqlalchemy import func as _func
    from sqlalchemy import select as _select

    from app.models import Acceptance, Settlement, Supplier
    from app.services import notify as notify_service

    while True:
        try:
            limit = datetime.now(settings.tz) - timedelta(days=settings.debt_alert_days)
            async with session_scope() as db:
                charged = dict((await db.execute(
                    _select(Acceptance.supplier_id, _func.coalesce(_func.sum(Acceptance.total_amount), 0))
                    .group_by(Acceptance.supplier_id)
                )).all())
                paid_rows = (await db.execute(
                    _select(Settlement.supplier_id,
                            _func.coalesce(_func.sum(Settlement.paid_amount), 0),
                            _func.max(Settlement.created_at))
                    .group_by(Settlement.supplier_id)
                )).all()
                paid = {row[0]: (float(row[1] or 0), row[2]) for row in paid_rows}
                names = dict((await db.execute(_select(Supplier.id, Supplier.name))).all())
            for supplier_id, charged_sum in charged.items():
                paid_sum, last_paid = paid.get(supplier_id, (0.0, None))
                debt = float(charged_sum or 0) - paid_sum
                if debt <= 0:
                    continue
                if last_paid is not None and last_paid > limit:
                    continue
                key = f"{datetime.now(settings.tz).date()}"
                if _debt_notified.get(supplier_id) == key:
                    continue
                _debt_notified[supplier_id] = key
                await notify_service.notify(
                    f"Просроченная задолженность: {names.get(supplier_id, supplier_id)}",
                    f"Долг {debt:.2f} BYN не закрыт более {settings.debt_alert_days} дней. "
                    f"Проверьте взаиморасчёты.",
                    event="debts",
                )
                log.info("Оповещение о долге поставщика %s", supplier_id)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("Контроль задолженности: %s", exc)
        await asyncio.sleep(interval)
