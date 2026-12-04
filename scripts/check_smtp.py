"""Проверка SMTP на сервере: подключение, вход, отправка тестового письма.

    python scripts/check_smtp.py

Печатает параметры (без пароля), результат проверки и подсказки при ошибке.
"""
from __future__ import annotations

import smtplib
import ssl
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402


def main() -> int:
    print("SMTP_HOST:", settings.smtp_host or "— не задан")
    print("SMTP_PORT:", settings.smtp_port)
    print("SMTP_USER:", settings.smtp_user or "— не задан")
    print("SMTP_PASSWORD:", "задан" if settings.smtp_password else "— НЕ ЗАДАН")
    print("NOTIFY_EMAIL_TO:", settings.notify_email_to or "— не задан")

    if not (settings.smtp_host and settings.smtp_user and settings.smtp_password):
        print("\nОШИБКА: заполните SMTP_HOST, SMTP_USER, SMTP_PASSWORD в .env")
        return 1
    if not settings.notify_email_to:
        print("\nОШИБКА: не задан NOTIFY_EMAIL_TO")
        return 1

    from email.message import EmailMessage

    message = EmailMessage()
    message["From"] = settings.smtp_user
    message["To"] = settings.notify_email_to
    message["Subject"] = "Проверка SMTP — Учёт поставок сырья"
    message.set_content("Если вы видите это письмо, почта на сервере настроена правильно.")

    try:
        context = ssl.create_default_context()
        if settings.smtp_port == 465:
            with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, context=context, timeout=20) as server:
                server.login(settings.smtp_user, settings.smtp_password)
                server.send_message(message)
        else:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as server:
                server.starttls(context=context)
                server.login(settings.smtp_user, settings.smtp_password)
                server.send_message(message)
    except smtplib.SMTPAuthenticationError:
        print("\nОШИБКА 535: неверный логин или пароль приложения (обычный пароль не подойдёт).")
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"\nОШИБКА: {type(exc).__name__}: {exc}")
        print("Проверьте порт (465/587), доступ к исходящей почте и настройки провайдера.")
        return 3

    print(f"\nOK: письмо отправлено на {settings.notify_email_to}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
