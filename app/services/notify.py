"""Уведомления о событиях: Telegram (один или несколько чатов) и электронная почта.

Глобальные каналы задаются в .env:
    TELEGRAM_BOT_TOKEN=123456:AA...
    TELEGRAM_CHAT_ID=-1001234567890            # можно несколько через запятую
    SMTP_HOST=smtp.yandex.ru
    SMTP_PORT=465
    SMTP_USER=milk@example.by
    SMTP_PASSWORD=...
    NOTIFY_EMAIL_TO=chief@example.by

Дополнительно каждый пользователь может указать личную почту и выбрать события
на странице «Мои уведомления» (/ui/profile/notifications). Значения читаются из
app.config.settings (он сам загружает .env), поэтому достаточно перезапустить службу.
"""
from __future__ import annotations

import asyncio
import logging
import smtplib
import ssl
from email.message import EmailMessage

import httpx

log = logging.getLogger("app.notify")

# Ключи событий и подписи для интерфейса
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


# События, которые копятся и уходят сводкой (мгновенно — только пароли и документы)
DIGEST_EVENTS = {"discrepancies", "returns", "integrations", "stuck", "quality", "debts", "requests"}
_digest_queue: list[dict] = []
_digest_lock = asyncio.Lock()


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
    except Exception as exc:  # noqa: BLE001 — уведомление не должно ломать бизнес-операцию
        log.warning("Telegram недоступен: %s", exc)
    return delivered


def _email_sync(subject: str, text: str, to: str | None = None,
                attachment: tuple[str, bytes] | None = None,
                subtype: str = "pdf") -> bool:
    """Отправка письма; attachment — (имя файла, содержимое), обычно PDF."""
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


async def _personal_recipients(event: str | None) -> list[tuple[str | None, str | None]]:
    """(почта, telegram_chat_id) пользователей, подписанных на событие."""
    if not event:
        return []
    from sqlalchemy import select

    from app.db import session_scope
    from app.models import User, UserNotification

    result: list[tuple[str | None, str | None]] = []
    try:
        async with session_scope() as db:
            rows = (await db.execute(
                select(UserNotification.email, UserNotification.telegram_chat_id, UserNotification.events)
                .join(User, User.id == UserNotification.user_id)
                .where(UserNotification.is_active.is_(True), User.is_active.is_(True))
            )).all()
        for email, chat_id, events in rows:
            if (email or chat_id) and (events or {}).get(event):
                result.append((email, chat_id))
    except Exception as exc:  # noqa: BLE001
        log.warning("Не удалось получить подписчиков: %s", exc)
    return result


async def notify(subject: str, text: str, event: str | None = None,
                 pdf: bytes | None = None, pdf_name: str = "document.pdf") -> dict[str, bool]:
    """Отправляет уведомление в общие каналы и личные почты подписчиков события.

    Если включена сводка (NOTIFY_DIGEST_MINUTES > 0) и событие не срочное,
    сообщение попадает в очередь и уходит одним письмом позже.
    """
    settings = _cfg()
    if event in DIGEST_EVENTS and pdf is None and settings.notify_digest_minutes > 0:
        async with _digest_lock:
            duplicate = any(item["subject"] == subject and item["text"] == text
                            for item in _digest_queue)
            if not duplicate:
                _digest_queue.append({"event": event, "subject": subject, "text": text})
        log.info("Уведомление отложено в сводку: %s", subject)
        return {"telegram": False, "email": False, "queued": True}
    results = {"telegram": False, "email": False}

    if pdf:
        caption = f"<b>{subject}</b>\n{text}"
        results["telegram"] = await send_document(pdf_name, pdf, caption=caption)
    else:
        results["telegram"] = await _telegram(f"<b>{subject}</b>\n{text}")

    if settings.smtp_host and settings.notify_email_to:
        attachment = (pdf_name, pdf) if pdf else None
        try:
            results["email"] = await asyncio.to_thread(
                _email_sync, subject, f"{subject}\n\n{text}", None, attachment
            )
        except Exception:  # noqa: BLE001
            pass

    personal = await _personal_recipients(event)
    personal_sent = 0
    for email, chat_id in personal:
        if chat_id:
            try:
                await _telegram(f"<b>{subject}</b>\n{text}", [chat_id])
            except Exception:  # noqa: BLE001
                pass
        if email and email != settings.notify_email_to:
            try:
                ok = await asyncio.to_thread(
                    _email_sync, subject, f"{subject}\n\n{text}", email,
                    (pdf_name, pdf) if pdf else None,
                )
                personal_sent += 1 if ok else 0
            except Exception:  # noqa: BLE001
                continue
    if personal_sent:
        results["email"] = True

    if not any(results.values()):
        log.info("Уведомление не отправлено (каналы не настроены): %s", subject)
    return results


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


async def send_test(to: str | None = None) -> dict[str, bool]:
    """Тестовое сообщение из интерфейса."""
    return await notify(
        "Проверка уведомлений",
        "Если вы видите это сообщение — канал уведомлений настроен правильно.",
        event=None,
    )


async def send_email(to: str, subject: str, text: str) -> bool:
    """Простое письмо на адрес (сброс пароля, служебные сообщения)."""
    return await asyncio.to_thread(_email_sync, subject, f"{subject}\n\n{text}", to, None)


async def send_file_email(to: str, subject: str, text: str, filename: str,
                          content: bytes, subtype: str = "octet-stream") -> bool:
    """Письмо с вложением (резервная копия, отчёты)."""
    return await asyncio.to_thread(
        _email_sync, subject, f"{subject}\n\n{text}", to, (filename, content), subtype
    )


async def send_test_email(email: str) -> bool:
    """Тестовое письмо на личную почту пользователя."""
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
    """Уведомление о расхождении; при наличии PDF акт прикладывается файлом."""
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
    """Сводка закрытой смены; при наличии — с PDF-вложением."""
    return await notify(
        "Смена закрыта",
        summary,
        event="shifts",
        pdf=pdf,
        pdf_name="shift_summary.pdf",
    )


async def flush_digest() -> dict[str, bool]:
    """Отправляет накопленные уведомления одной сводкой."""
    settings = _cfg()
    async with _digest_lock:
        items = list(_digest_queue)
        _digest_queue.clear()
    if not items:
        return {"telegram": False, "email": False}

    subject = f"Сводка уведомлений — {len(items)}"
    lines = []
    for item in items:
        short = item["text"].replace("\n", " ")[:180]
        lines.append(f"• {item['subject']}: {short}")
    body = "\n".join(lines)

    results = {"telegram": False, "email": False}
    results["telegram"] = await _telegram(f"<b>{subject}</b>\n{body}")
    if settings.smtp_host and settings.notify_email_to:
        results["email"] = await asyncio.to_thread(
            _email_sync, subject, f"{subject}\n\n{body}", None, None
        )

    # Личные подписки: каждому — только его события из сводки
    events = {item["event"] for item in items}
    try:
        from sqlalchemy import select

        from app.db import session_scope
        from app.models import User, UserNotification

        async with session_scope() as db:
            rows = (await db.execute(
                select(UserNotification.email, UserNotification.telegram_chat_id, UserNotification.events)
                .join(User, User.id == UserNotification.user_id)
                .where(UserNotification.is_active.is_(True), User.is_active.is_(True))
            )).all()
        for email, chat_id, subscription in rows:
            subscription = subscription or {}
            own = [item for item in items if subscription.get(item["event"])]
            if not own:
                continue
            own_body = "\n".join(
                f"• {item['subject']}: {item['text'].replace(chr(10), ' ')[:180]}" for item in own
            )
            if chat_id:
                try:
                    await _telegram(f"<b>Сводка уведомлений — {len(own)}</b>\n{own_body}", [chat_id])
                except Exception:  # noqa: BLE001
                    pass
            if email and email != settings.notify_email_to:
                try:
                    await asyncio.to_thread(
                        _email_sync, f"Сводка уведомлений — {len(own)}",
                        f"Сводка уведомлений — {len(own)}\n\n{own_body}", email, None,
                    )
                except Exception:  # noqa: BLE001
                    pass
    except Exception as exc:  # noqa: BLE001
        log.warning("Личные сводки: %s", exc)

    log.info("Сводка отправлена: %s уведомлений", len(items))
    return results


async def digest_loop() -> None:
    """Фоновая отправка сводок с заданной периодичностью."""
    settings = _cfg()
    while True:
        await asyncio.sleep(max(settings.notify_digest_minutes, 1) * 60)
        try:
            await flush_digest()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("Сводка уведомлений: %s", exc)
