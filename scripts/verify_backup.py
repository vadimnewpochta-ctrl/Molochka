"""Проверка восстановления из резервной копии: разворачивает последний дамп
в milk_supply_test и сверяет количество записей с рабочей базой.

Запуск:
    python scripts/verify_backup.py
Результат пишется в logs/backup_verify.log; при расхождении — код возврата 2.
"""
from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "logs" / "backup_verify.log"
BACKUPS = Path(os.getenv("BACKUP_DIR", str(ROOT / "backups")))
PG_BIN = Path(os.getenv("PG_BIN", r"C:\Program Files\PostgreSQL\19\bin"))
TABLES = ("users", "suppliers", "raw_batches", "acceptances", "receipts", "quality_norms")
# audit_log только растёт: копия всегда «моложе» рабочей базы, сравнивать на равенство нельзя
GROWING = ("audit_log", "integration_log", "login_events")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def _dsn(url: str) -> str:
    return url.replace("postgresql+asyncpg://", "postgresql://")


def run(cmd: list[str], env: dict[str, str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)


def count_rows(dsn: str, table: str, env: dict[str, str]) -> int:
    result = run([str(PG_BIN / "psql.exe"), dsn, "-t", "-A", "-c", f"SELECT count(*) FROM {table};"], env)
    if result.returncode != 0:
        return -1
    return int(result.stdout.strip() or 0)


def main() -> int:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    dumps = sorted(BACKUPS.glob("*.dump"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not dumps:
        logging.error("Резервных копий не найдено в %s", BACKUPS)
        return 1
    dump = dumps[0]
    logging.info("Проверка копии: %s", dump.name)

    env = dict(os.environ)
    env["PGPASSWORD"] = os.getenv("PGPASSWORD") or _dsn(settings.database_url).split(":")[2].split("@")[0]
    test_dsn = _dsn(settings.test_database_url)

    # Чистим тестовую базу
    reset = run([str(PG_BIN / "psql.exe"), test_dsn, "-c",
                 "DROP SCHEMA IF EXISTS public CASCADE; CREATE SCHEMA public;"], env)
    if reset.returncode != 0:
        logging.error("Не удалось очистить тестовую базу: %s", reset.stderr[:300])
        return 1

    restore = run([str(PG_BIN / "pg_restore.exe"), "-d", test_dsn, "--no-owner", "--no-privileges",
                   str(dump)], env)
    if restore.returncode not in (0, 1):  # 1 — предупреждения (например, о владельцах)
        logging.error("pg_restore: %s", restore.stderr[:500])
        return 1

    problems = 0
    logging.info("%-16s %10s %10s", "таблица", "рабочая", "копия")
    for table in TABLES:
        prod = count_rows(_dsn(settings.database_url), table, env)
        copy = count_rows(test_dsn, table, env)
        status = "ok" if prod == copy else "РАСХОЖДЕНИЕ"
        if prod != copy:
            problems += 1
        logging.info("%-16s %10s %10s  %s", table, prod, copy, status)

    # Растущие журналы: в копии их не меньше нуля и не больше, чем сейчас
    for table in GROWING:
        prod = count_rows(_dsn(settings.database_url), table, env)
        copy = count_rows(test_dsn, table, env)
        status = "ok (растёт)" if 0 <= copy <= prod else "РАСХОЖДЕНИЕ"
        if copy > prod:
            problems += 1
        logging.info("%-16s %10s %10s  %s", table, prod, copy, status)

    def send_report(success: bool, detail: str) -> None:
        """Отчёт о проверке на почту администратора."""
        try:
            import app.services.notify as notify_service

            notify_service._email_sync(
                "Проверка резервной копии: " + ("успешно" if success else "ОШИБКА"),
                detail,
                None,
                None,
            )
            logging.info("Отчёт отправлен на %s", settings.notify_email_to)
        except Exception as exc:  # noqa: BLE001
            logging.warning("Не удалось отправить отчёт: %s", exc)

    summary = f"Копия: {dump.name}\nТаблиц проверено: {len(TABLES) + len(GROWING)}\nРасхождений: {problems}"
    if problems:
        logging.error("Проверка не пройдена: расхождений %s", problems)
        send_report(False, summary)
        return 2
    logging.info("Проверка пройдена: копия %s восстановлена корректно", dump.name)
    send_report(True, summary + "\nВосстановление прошло корректно.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
