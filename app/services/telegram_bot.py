"""Входящие команды Telegram-бота: /today, /debt, /plan, /help.

Бот работает в режиме long polling (публичный HTTPS не требуется).
Отвечает только в настроенный чат (TELEGRAM_CHAT_ID) — посторонние не получат данные.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, time, timedelta

import httpx
from sqlalchemy import desc, func, select

from app.config import settings
from app.db import session_scope
from app.models import Acceptance, RawBatch, Settlement, Supplier

log = logging.getLogger("app.telegram_bot")

API = "https://api.telegram.org/bot{token}/{method}"
HELP = (
    "Доступные команды:\n"
    "/today — приёмка за сегодня (тонны, партии, жир/белок)\n"
    "/quality — качество за сегодня (жир, белок, сортность)\n"
    "/discrepancies — открытые акты расхождений\n"
    "/debt — задолженность перед поставщиками\n"
    "/plan — план приёмки на сегодня\n"
    "/help — эта справка"
)


async def _send(client: httpx.AsyncClient, token: str, chat_id: str, text: str) -> None:
    await client.post(API.format(token=token, method="sendMessage"), json={
        "chat_id": chat_id, "text": text, "parse_mode": "HTML",
        "disable_web_page_preview": True,
    })


async def _today() -> str:
    from app.config import settings as cfg

    start = datetime.combine(datetime.now(cfg.tz).date(), time.min).replace(tzinfo=cfg.tz)
    end = start + timedelta(days=1)
    async with session_scope() as db:
        batches = list((await db.scalars(
            select(RawBatch).where(RawBatch.arrival_datetime >= start, RawBatch.arrival_datetime < end)
        )).all())
        if not batches:
            return "Сегодня приёмки ещё не было."
        weight = sum(float(b.physical_weight_kg or 0) for b in batches)
        fats = [float(b.fat_percent) for b in batches if b.fat_percent is not None]
        proteins = [float(b.protein_percent) for b in batches if b.protein_percent is not None]
        accepted = sum(1 for b in batches if b.status in ("accepted", "accepted_with_discrepancy"))
        return (
            f"<b>Приёмка за сегодня</b>\n"
            f"Партий: {len(batches)} (принято {accepted})\n"
            f"Вес: {weight / 1000:.1f} т\n"
            f"Жир: {sum(fats) / len(fats):.2f} %" if fats else f"Вес: {weight / 1000:.1f} т"
        ) + (f"\nБелок: {sum(proteins) / len(proteins):.2f} %" if proteins else "")


async def _debt() -> str:
    async with session_scope() as db:
        rows = (await db.execute(
            select(Supplier.name,
                   func.coalesce(func.sum(Acceptance.total_amount), 0) - func.coalesce(func.sum(Settlement.paid_amount), 0))
            .join(Acceptance, Acceptance.supplier_id == Supplier.id, isouter=True)
            .join(Settlement, Settlement.supplier_id == Supplier.id, isouter=True)
            .group_by(Supplier.name)
            .order_by(desc(func.coalesce(func.sum(Acceptance.total_amount), 0)))
            .limit(5)
        )).all()
    total = 0.0
    lines = []
    for name, value in rows:
        amount = float(value or 0)
        total += amount
        lines.append(f"• {name}: {amount:,.2f} BYN")
    if not lines:
        return "Данных по взаиморасчётам нет."
    return "<b>Задолженность перед поставщиками</b>\n" + "\n".join(lines) + f"\n<b>Итого: {total:,.2f} BYN</b>"


async def _plan() -> str:
    from app.models import IntakePlan

    async with session_scope() as db:
        today = datetime.now(settings.tz).date()
        plans = list((await db.scalars(
            select(IntakePlan).where(IntakePlan.plan_date == today)
        )).all())
    if not plans:
        return "План на сегодня не задан."
    planned = sum(float(p.planned_weight_kg) for p in plans)
    return f"<b>План на сегодня</b>\nСтрок: {len(plans)}\nПлановый вес: {planned / 1000:.1f} т"




async def _quality() -> str:
    """Качество за сегодня: средние показатели и распределение по сортам."""
    from app.config import settings as cfg

    start = datetime.combine(datetime.now(cfg.tz).date(), time.min).replace(tzinfo=cfg.tz)
    end = start + timedelta(days=1)
    async with session_scope() as db:
        batches = list((await db.scalars(
            select(RawBatch).where(RawBatch.arrival_datetime >= start, RawBatch.arrival_datetime < end)
        )).all())
    if not batches:
        return "Сегодня данных по качеству нет."
    fats = [float(b.fat_percent) for b in batches if b.fat_percent is not None]
    proteins = [float(b.protein_percent) for b in batches if b.protein_percent is not None]
    grades: dict[str, int] = {}
    for b in batches:
        key = b.grade or "не определён"
        grades[key] = grades.get(key, 0) + 1
    lines = ["<b>Качество за сегодня</b>"]
    if fats:
        lines.append(f"Жир: средний {sum(fats) / len(fats):.2f} %, мин {min(fats):.2f}, макс {max(fats):.2f}")
    if proteins:
        lines.append(f"Белок: средний {sum(proteins) / len(proteins):.2f} %, мин {min(proteins):.2f}, макс {max(proteins):.2f}")
    lines.append("Сортность:")
    for grade, count in sorted(grades.items(), key=lambda kv: -kv[1]):
        lines.append(f"• {grade}: {count}")
    return "\n".join(lines)


async def _discrepancies() -> str:
    """Открытые акты расхождений."""
    from app.models import DiscrepancyAct

    async with session_scope() as db:
        acts = list((await db.scalars(
            select(DiscrepancyAct).where(DiscrepancyAct.status == "open")
            .order_by(desc(DiscrepancyAct.created_at)).limit(10)
        )).all())
    if not acts:
        return "Открытых расхождений нет."
    lines = [f"<b>Открытые расхождения: {len(acts)}</b>"]
    for act in acts:
        lines.append(f"• {act.act_number} · партия {act.batch.batch_no if act.batch else act.batch_id} · "
                     f"{act.reason[:60]}")
    return "\n".join(lines)


async def _handle(text: str) -> str:
    command = text.strip().split()[0].lower().split("@")[0]
    if command in ("/start", "/help"):
        return HELP
    if command == "/today":
        return await _today()
    if command == "/debt":
        return await _debt()
    if command == "/plan":
        return await _plan()
    if command == "/quality":
        return await _quality()
    if command == "/discrepancies":
        return await _discrepancies()
    return "Неизвестная команда.\n\n" + HELP


async def polling_loop() -> None:
    """Long polling Telegram: обрабатывает команды, пока приложение работает."""
    from app.services.notify import chat_ids

    token = settings.telegram_bot_token
    allowed = set(chat_ids())
    if not (token and allowed):
        return

    offset = 0
    log.info("Telegram-бот: команды включены")
    async with httpx.AsyncClient(timeout=40) as client:
        while True:
            try:
                response = await client.get(
                    API.format(token=token, method="getUpdates"),
                    params={"offset": offset, "timeout": 25, "allowed_updates": '["message"]'},
                )
                data = response.json()
                for update in data.get("result", []):
                    offset = update["update_id"] + 1
                    message = update.get("message") or {}
                    chat = (message.get("chat") or {}).get("id")
                    text = message.get("text") or ""
                    # /start и /id — из любого чата: человеку нужен его chat_id
                    if text.startswith("/start") or text.startswith("/id"):
                        await _send(
                            client, token, str(chat),
                            f"Ваш chat_id: <code>{chat}</code>\n\n"
                            "Скопируйте его и вставьте в разделе «Мои уведомления» → "
                            "«Telegram chat_id». После сохранения нажмите «Отправить тестовое уведомление».\n\n"
                            + HELP,
                        )
                        continue
                    # Остальные команды — только в настроенных чатах
                    if str(chat) not in allowed or not text.startswith("/"):
                        continue
                    try:
                        answer = await _handle(text)
                    except Exception as exc:  # noqa: BLE001
                        log.warning("Команда %s не выполнена: %s", text[:30], exc)
                        answer = "Не удалось выполнить команду, попробуйте позже."
                    await _send(client, token, str(chat), answer)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 — сеть/Telegram недоступны
                log.warning("Telegram polling: %s", exc)
                await asyncio.sleep(10)
