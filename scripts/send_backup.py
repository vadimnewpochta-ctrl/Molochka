"""Ежедневная резервная копия базы с отправкой на почту.

Запускается планировщиком Windows (задача MilkBackupEmail) или вручную:
    python scripts/send_backup.py
"""
from __future__ import annotations

import asyncio
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app.services import notify as notify_service  # noqa: E402
from app.services.backups import create_backup, send_backup_email  # noqa: E402


async def main() -> int:
    ok, message = await create_backup()
    print(message)
    if not ok:
        return 1

    ok_mail, message_mail = await send_backup_email()
    print(message_mail)
    return 0 if ok_mail else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
