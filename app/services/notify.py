"""Уведомления: Telegram, электронная почта, лента для браузера.

Глобальные каналы задаются в .env:
    TELEGRAM_BOT_TOKEN=...  TELEGRAM_CHAT_ID=...
    SMTP_HOST/SMTP_PORT/SMTP_USER/SMTP_PASSWORD/NOTIFY_EMAIL_TO
    NOTIFY_DIGEST_MINUTES=15   # 0 — каждое событие сразу

Каждый пользователь в «Моих уведомлениях» выбирает почту, Telegram chat_id,
события и частоту: сразу / 15 минут / час. Срочные письма (доступ, сброс пароля)
уходят немедленно и в сводку не попадают.
"""
from __future__ import annotations

import asyncio
import logging
import smtplib
import ssl
import time
from datetime import datetime, timedelta
from email.message import EmailMessage

import httpx

log = logging.getLogger("app.notify")

# События, которые могут копиться и уходить сводкой
DIGEST_EVENTS = {"discrepancies", "returns", "integrations", "stuck", "quality", "debts", "requests"}

EVENTS = {
    "discrepancies": "Акты расхождений",
    "returns": "Возвраты партий",
    "integrations": "Сбои обмена с 1С и складом",
    "stuck": "Партии зависли на лабораторном контроле",
    "quality": "Ухудшение качества поставщика (тренд)",
    "requests": "Новые заявки на доступ",
    "debts": "Просроченная задолженность поставщикам",
    "shifts": "Закрытие смены (сводка PDF)",
}

_digest_queue: list[dict] = []
_digest_lock = asyncio.Lock()
_user_queues: dict[int, dict] = {}
_user_lock = asyncio.Lock()


def _cfg():
    from app.config import settings

    return settings


def chat_ids() -> list[str]:
    settings = _cfg()
    raw = settings.telegram_chat_id or ""
    return [part.strip() for part in raw.replace(";", ",").split(",") if part.strip()]


def is_configured() -> dict[str, bool]:
    settings = _cfg()
    return {
        "telegram": bool(settings.telegram_bot_token and chat_ids()),
        "email": bool(settings.smtp_host and settings.notify_email_to),
    }


async def _telegram(text: str, chats: list[str] | None = None) -> bool:
    settings = _cfg()
    token = settings.telegram_bot_token
    chats = chats if chats is not None else chat_ids()
    if not (token and chats):
        return False
    delivered = False
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            for chat in chats:
                response = await client.post(
                    f"https://api.telegram.org/bot{token}/sendMessage",
                    json={
                        "chat_id": chat,
                        "text": text,
                        "parse_mode": "HTML",
                        "disable_web_page_preview": True,
                    },
                )
                if response.status_code == 200:
                    delivered = True
                else:
                    log.warning("Telegram chat %s: %s %s", chat, response.status_code, response.text[:200])
    except Exception as exc:  # noqa: BLE001
        log.warning("Telegram недоступен: %s", exc)
    return delivered


def _email_sync(subject: str, text: str, to: str | None = None,
                attachment: tuple[str, bytes] | None = None,
                subtype: str = "pdf") -> bool:
    """Отправка письма; attachment — (имя файла, содержимое)."""
    settings = _cfg()
    recipient = to or settings.notify_email_to
    if not (settings.smtp_host and recipient):
        return False
    message = EmailMessage()
    message["From"] = settings.smtp_user or recipient
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(text)
    if attachment:
        name, content = attachment
        message.add_attachment(content, maintype="application", subtype=subtype, filename=name)
    try:
        context = ssl.create_default_context()
        if settings.smtp_port == 465:
            with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, context=context, timeout=20) as server:
                if settings.smtp_user:
                    server.login(settings.smtp_user, settings.smtp_password)
                server.send_message(message)
        else:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as server:
                server.starttls(context=context)
                if settings.smtp_user:
                    server.login(settings.smtp_user, settings.smtp_password)
                server.send_message(message)
        return True
    except Exception as exc:  # noqa: BLE001
        log.warning("SMTP недоступен (%s): %s", recipient, exc)
        return False


async def _personal_recipients(event: str | None) -> list[dict]:
    """Подписчики события: почта, telegram_chat_id, частота сводки."""
    if not event:
        return []
    from sqlalchemy import select

    from app.db import session_scope
    from app.models import User, UserNotification

    result: list[dict] = []
    try:
        async with session_scope() as db:
            rows = (await db.execute(
                select(UserNotification.user_id, UserNotification.email,
                       UserNotification.telegram_chat_id, UserNotification.events,
                       UserNotification.digest_minutes)
                .join(User, User.id == UserNotification.user_id)
                .where(UserNotification.is_active.is_(True), User.is_active.is_(True))
            )).all()
        for user_id, email, chat_id, events, digest in rows:
            if (email or chat_id) and (events or {}).get(event):
                result.append({"user_id": user_id, "email": email, "chat_id": chat_id,
                               "digest_minutes": digest if digest is not None else 15})
    except Exception as exc:  # noqa: BLE001
        log.warning("Не удалось получить подписчиков: %s", exc)
    return result


def _feed_write(user_id: int | None, event: str | None, subject: str, text: str) -> None:
    """Запись в ленту для браузерных уведомлений (не критично при ошибке)."""
    try:
        from app.db import SessionFactory
        from app.models import NotificationFeed

        async def _write():
            async with SessionFactory() as session:
                session.add(NotificationFeed(user_id=user_id, event=event,
                                             subject=subject[:255], body=text[:2000]))
                await session.commit()

        asyncio.create_task(_write())
    except Exception:  # noqa: BLE001
        pass


async def _send_user(subject: str, text: str, recipient: dict) -> None:
    """Немедленная отправка одному пользователю."""
    if recipient.get("chat_id"):
        try:
            await _telegram(f"<b>{subject}</b>\n{text}", [recipient["chat_id"]])
        except Exception:  # noqa: BLE001
            pass
    email = recipient.get("email")
    settings = _cfg()
    if email and email != settings.notify_email_to:
        try:
            await asyncio.to_thread(_email_sync, subject, f"{subject}\n\n{text}", email, None)
        except Exception:  # noqa: BLE001
            pass


async def notify(subject: str, text: str, event: str | None = None,
                 pdf: bytes | None = None, pdf_name: str = "document.pdf") -> dict[str, bool]:
    """Отправляет уведомление: срочные — сразу, обычные — по частоте подписчика."""
    settings = _cfg()
    urgent = pdf is not None or event not in DIGEST_EVENTS
    results = {"telegram": False, "email": False}

    # --- общие каналы ---
    if urgent or settings.notify_digest_minutes <= 0:
        if pdf:
            results["telegram"] = await send_document(pdf_name, pdf, caption=f"<b>{subject}</b>\n{text}")
        else:
            results["telegram"] = await _telegram(f"<b>{subject}</b>\n{text}")
        if settings.smtp_host and settings.notify_email_to:
            try:
                results["email"] = await asyncio.to_thread(
                    _email_sync, subject, f"{subject}\n\n{text}", None,
                    (pdf_name, pdf) if pdf else None,
                )
            except Exception:  # noqa: BLE001
                pass
    else:
        async with _digest_lock:
            duplicate = any(item["subject"] == subject and item["text"] == text
                            for item in _digest_queue)
            if not duplicate:
                _digest_queue.append({"event": event, "subject": subject, "text": text})
        results["queued"] = True

    # --- личные подписки ---
    for recipient in await _personal_recipients(event):
        _feed_write(recipient["user_id"], event, subject, text)
        if urgent or (recipient["digest_minutes"] or 0) <= 0:
            await _send_user(subject, text, recipient)
        else:
            key = recipient["user_id"]
            async with _user_lock:
                queue = _user_queues.get(key)
                now = time.time()
                if queue is None:
                    _user_queues[key] = {
                        "recipient": recipient,
                        "items": [{"subject": subject, "text": text}],
                        "due": now + recipient["digest_minutes"] * 60,
                    }
                elif not any(item["subject"] == subject and item["text"] == text
                             for item in queue["items"]):
                    queue["items"].append({"subject": subject, "text": text})

    if not any([results["telegram"], results["email"], results.get("queued")]):
        log.info("Уведомление не отправлено (каналы не настроены): %s", subject)
    return results


async def flush_digest() -> dict[str, bool]:
    """Отправляет накопленные общие уведомления одной сводкой."""
    settings = _cfg()
    async with _digest_lock:
        items = list(_digest_queue)
        _digest_queue.clear()
    if not items:
        return {"telegram": False, "email": False}

    subject = f"Сводка уведомлений — {len(items)}"
    body = "\n".join(
        f"• {item['subject']}: {item['text'].replace(chr(10), ' ')[:180]}" for item in items
    )
    results = {"telegram": False, "email": False}
    results["telegram"] = await _telegram(f"<b>{subject}</b>\n{body}")
    if settings.smtp_host and settings.notify_email_to:
        results["email"] = await asyncio.to_thread(
            _email_sync, subject, f"{subject}\n\n{body}", None, None
        )
    log.info("Сводка отправлена: %s уведомлений", len(items))
    return results


async def flush_user_digests() -> None:
    """Отправляет личные сводки тем, у кого подошло время."""
    now = time.time()
    ready: list[tuple[int, dict]] = []
    async with _user_lock:
        for user_id, queue in list(_user_queues.items()):
            if queue["due"] <= now:
                ready.append((user_id, _user_queues.pop(user_id)))
    for _user_id, queue in ready:
        items = queue["items"]
        if not items:
            continue
        subject = f"Сводка уведомлений — {len(items)}"
        body = "\n".join(
            f"• {item['subject']}: {item['text'].replace(chr(10), ' ')[:180]}" for item in items
        )
        await _send_user(subject, body, queue["recipient"])


async def digest_loop() -> None:
    """Раз в минуту проверяет личные сводки и периодически — общую."""
    settings = _cfg()
    global_interval = max(settings.notify_digest_minutes, 0) * 60
    next_global = time.time() + global_interval if global_interval else None
    while True:
        await asyncio.sleep(60)
        try:
            await flush_user_digests()
            if next_global is not None and time.time() >= next_global:
                await flush_digest()
                next_global = time.time() + global_interval
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("Сводки: %s", exc)


async def send_document(filename: str, content: bytes, caption: str = "") -> bool:
    """Отправка вложения (PDF акта, сводки) во все чаты Telegram."""
    settings = _cfg()
    token, chats = settings.telegram_bot_token, chat_ids()
    if not (token and chats):
        return False
    delivered = False
    try:
        async with httpx.AsyncClient(timeout=40) as client:
            for chat in chats:
                response = await client.post(
                    f"https://api.telegram.org/bot{token}/sendDocument",
                    data={"chat_id": chat, "caption": caption[:1000], "parse_mode": "HTML"},
                    files={"document": (filename, content, "application/pdf")},
                )
                if response.status_code == 200:
                    delivered = True
                else:
                    log.warning("Telegram sendDocument %s: %s", chat, response.status_code)
    except Exception as exc:  # noqa: BLE001
        log.warning("Telegram (документ) недоступен: %s", exc)
    return delivered


async def send_email(to: str, subject: str, text: str) -> bool:
    return await asyncio.to_thread(_email_sync, subject, f"{subject}\n\n{text}", to, None)


async def send_file_email(to: str, subject: str, text: str, filename: str,
                          content: bytes, subtype: str = "octet-stream") -> bool:
    return await asyncio.to_thread(
        _email_sync, subject, f"{subject}\n\n{text}", to, (filename, content), subtype
    )


async def send_test() -> dict[str, bool]:
    return await notify(
        "Проверка уведомлений",
        "Если вы видите это сообщение — канал уведомлений настроен правильно.",
        event=None,
    )


async def send_test_email(email: str) -> bool:
    return await asyncio.to_thread(
        _email_sync,
        "Проверка личной почты — Учёт поставок сырья",
        "Это тестовое письмо. Личная почта подключена: уведомления по выбранным событиям будут приходить сюда.",
        email,
        None,
    )


# ---------- Готовые события ----------
async def discrepancy_created(act_number: str, batch_no: str, reason: str, kind: str,
                              pdf: bytes | None = None) -> dict[str, bool]:
    kind_ru = "количество" if kind == "quantity" else "качество"
    subject = f"Расхождение {act_number} по партии {batch_no}"
    text = f"Тип: {kind_ru}. Причина: {reason}. Требуется решение в разделе «Расчёты»."
    return await notify(subject, text, event="discrepancies", pdf=pdf,
                        pdf_name=f"act_{act_number}.pdf")


async def batch_returned(batch_no: str, supplier: str, reason: str) -> dict[str, bool]:
    return await notify(
        f"Возврат партии {batch_no}",
        f"Поставщик: {supplier}. Причина: {reason}.",
        event="returns",
    )


async def integration_failed(system: str, operation: str, error: str) -> dict[str, bool]:
    return await notify(
        f"Сбой обмена с {system}",
        f"Операция: {operation}. Ошибка: {error[:300]}",
        event="integrations",
    )


async def shift_closed(summary: str, pdf: bytes | None = None) -> dict[str, bool]:
    return await notify(
        "Смена закрыта",
        summary,
        event="shifts",
        pdf=pdf,
        pdf_name="shift_summary.pdf",
    )


async def send_test_telegram(chat_id: str) -> tuple[bool, str]:
    """Тестовое сообщение в личный чат; возвращает (успех, причина ошибки)."""
    settings = _cfg()
    token = settings.telegram_bot_token
    if not token:
        return False, "токен бота не задан на сервере"

    cleaned = (chat_id or "").strip()
    for prefix in ("https://t.me/", "http://t.me/", "t.me/", "@"):
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix):]
    cleaned = cleaned.split("?")[0].strip()
    if not cleaned.lstrip("-").isdigit():
        return False, f"chat_id «{chat_id}» должен быть числом, например 7187433194"

    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": cleaned, "parse_mode": "HTML",
                      "text": "<b>Проверка уведомлений</b>\n"
                              "Если вы видите это сообщение — личный Telegram подключён."},
            )
        try:
            data = response.json()
        except Exception:  # noqa: BLE001
            data = {}
        if response.status_code == 200 and data.get("ok"):
            return True, ""
        description = (data.get("description") or "").strip()
        log.warning("Telegram test chat=%s: %s %s", cleaned, response.status_code, response.text[:200])
        if "chat not found" in description.lower():
            return False, "боту запрещено писать первым: откройте @smorgon_milk_bot и нажмите Start"
        return False, description or f"HTTP {response.status_code}"
    except Exception as exc:  # noqa: BLE001
        log.warning("Telegram test chat=%s: %s", cleaned, exc)
        return False, f"{type(exc).__name__}: {exc}".strip()
