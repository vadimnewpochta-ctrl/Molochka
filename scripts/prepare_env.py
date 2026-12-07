# -*- coding: utf-8 -*-
"""Создаёт .env из .env.example: генерирует SECRET_KEY и пароль администратора."""
from __future__ import annotations

import argparse
import secrets
import string
from pathlib import Path


def generate_password(length: int = 12) -> str:
    alphabet = string.ascii_letters + string.digits
    return "Milk-" + "".join(secrets.choice(alphabet) for _ in range(length - 5))


def find_credentials_file(root: Path) -> Path:
    return root / "ДОСТУП_АДМИНИСТРАТОРА.txt"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", default=None, help="каталог с .env.example")
    args = parser.parse_args()

    root = Path(args.dir) if args.dir else Path(__file__).resolve().parents[1]
    example = root / ".env.example"
    target = root / ".env"
    if not example.exists():
        print(f"Не найден {example}")
        return 1
    if target.exists():
        print(".env уже существует — оставляю без изменений")
        return 0

    text = example.read_text(encoding="utf-8")
    secret = secrets.token_urlsafe(48)
    password = generate_password()

    lines = []
    for line in text.splitlines():
        if line.startswith("SECRET_KEY="):
            line = f"SECRET_KEY={secret}"
        elif line.startswith("ADMIN_PASSWORD="):
            line = f"ADMIN_PASSWORD={password}"
        lines.append(line)
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")

    login = "admin"
    for line in lines:
        if line.startswith("ADMIN_LOGIN="):
            login = line.split("=", 1)[1].strip() or "admin"

    creds = find_credentials_file(root)
    creds.write_text(
        "Доступ администратора сайта «Учёт поставок сырья»\n"
        "=================================================\n\n"
        f"Логин:  {login}\n"
        f"Пароль: {password}\n\n"
        "Смените пароль после первого входа: аватар → Профиль → Смена пароля.\n"
        "Файл создан автоматически при первом запуске. Удалите его после смены пароля.\n",
        encoding="utf-8",
    )

    print("Создан .env со случайными SECRET_KEY и паролем администратора.")
    print(f"Логин: {login}")
    print(f"Пароль: {password}")
    print(f"Данные также сохранены в: {creds.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
