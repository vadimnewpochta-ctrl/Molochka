# -*- coding: utf-8 -*-
"""Создаёт резервную копию базы (pg_dump custom format) в папку backups."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.backups import create_backup


def main() -> int:
    ok, message = asyncio.run(create_backup())
    print(message)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
