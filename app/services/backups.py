"""Резервное копирование PostgreSQL из интерфейса."""
from __future__ import annotations

import io

import asyncio
import os
import re
from datetime import datetime
from pathlib import Path

from app.config import settings

BACKUP_DIR = Path(os.getenv("BACKUP_DIR", r"C:\moloko\backups"))
NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+\.dump$")


def _pg_dump() -> str:
    """Путь к pg_dump: из env или стандартной установки PostgreSQL."""
    explicit = os.getenv("PG_DUMP", "")
    if explicit and Path(explicit).exists():
        return explicit
    candidates = [
        r"C:\Program Files\PostgreSQL\19\bin\pg_dump.exe",
        r"C:\Program Files\PostgreSQL\18\bin\pg_dump.exe",
        r"C:\Program Files\PostgreSQL\17\bin\pg_dump.exe",
    ]
    for path in candidates:
        if Path(path).exists():
            return path
    return "pg_dump"


def _dsn() -> str:
    """DSN для pg_dump: убираем диалект SQLAlchemy."""
    return settings.database_url.replace("postgresql+asyncpg://", "postgresql://")


async def create_backup() -> tuple[bool, str]:
    """Создаёт дамп базы. Возвращает (успех, сообщение)."""
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M")
    target = BACKUP_DIR / f"milk_supply_{stamp}.dump"

    cmd = [_pg_dump(), "-Fc", "-f", str(target), "--no-owner", "--no-privileges", _dsn()]
    try:
        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await process.communicate()
    except FileNotFoundError:
        return False, "Не найден pg_dump. Укажите путь в переменной PG_DUMP"
    except Exception as exc:  # noqa: BLE001
        return False, f"Ошибка запуска pg_dump: {exc}"

    if process.returncode != 0:
        return False, f"pg_dump завершился с ошибкой: {stderr.decode('utf-8', 'replace')[:300]}"
    size = target.stat().st_size
    return True, f"Создана копия {target.name} ({size / 1024:.0f} КБ)"


def list_backups(limit: int = 30) -> list[dict]:
    """Список копий, новые сверху."""
    if not BACKUP_DIR.exists():
        return []
    items = []
    for path in sorted(BACKUP_DIR.glob("*.dump"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit]:
        stat = path.stat()
        items.append({
            "name": path.name,
            "size_kb": round(stat.st_size / 1024),
            "created_at": datetime.fromtimestamp(stat.st_mtime),
        })
    return items


def backup_path(name: str) -> Path | None:
    """Безопасный путь к файлу копии (защита от обхода каталога)."""
    if not NAME_RE.match(name):
        return None
    path = BACKUP_DIR / name
    return path if path.exists() and path.is_file() else None


def _pg_dump_binary() -> str | None:
    """Ищет pg_dump: настройка, стандартные каталоги PostgreSQL, PATH."""
    import glob
    import os
    import shutil

    from app.config import settings

    candidates = []
    if settings.pg_dump_path:
        candidates.append(settings.pg_dump_path)
    candidates += sorted(glob.glob(r"C:\Program Files\PostgreSQL\*\bin\pg_dump.exe"), reverse=True)
    found = shutil.which("pg_dump")
    if found:
        candidates.append(found)
    for candidate in candidates:
        if candidate and os.path.exists(candidate):
            return candidate
    return None


def _dsn_for_pg_dump() -> str:
    """postgresql+asyncpg://... -> postgresql://... (для pg_dump)."""
    from app.config import settings

    return settings.database_url.replace("postgresql+asyncpg://", "postgresql://")


def _plain_sql_dump() -> bytes | None:
    """Обычный SQL-дамп (текст), который можно открыть Блокнотом."""
    import subprocess

    from app.config import settings

    pg_dump = _pg_dump_binary()
    if pg_dump is None:
        return None
    try:
        result = subprocess.run(
            [pg_dump, "-Fp", "--no-owner", "--no-privileges", _dsn_for_pg_dump()],
            capture_output=True, timeout=300,
        )
        if result.returncode == 0 and result.stdout:
            return result.stdout
    except Exception:  # noqa: BLE001
        pass
    return None


def _backup_zip() -> tuple[str, bytes] | None:
    """ZIP с читаемым SQL (при сбое — с бинарным .dump)."""
    import zipfile
    from datetime import datetime
    from pathlib import Path

    from app.config import settings

    sql = _plain_sql_dump()
    buffer = io.BytesIO()
    if sql:
        name = f"milk_supply_{datetime.now():%Y-%m-%d}.sql"
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(name, sql)
            archive.writestr(
                "как_восстановить.txt",
                "Файл milk_supply.sql — обычный текст, открывается Блокнотом.\r\n"
                "Восстановление базы:\r\n"
                "  createdb milk_supply_restore\r\n"
                "  psql -d milk_supply_restore -f milk_supply.sql\r\n",
            )
        return f"backup_{datetime.now():%Y-%m-%d_%H-%M}.zip", buffer.getvalue()

    backups_dir = Path(settings.backup_dir)
    dumps = sorted(backups_dir.glob("*.dump"), key=lambda item: item.stat().st_mtime, reverse=True) \
        if backups_dir.exists() else []
    if not dumps:
        return None
    newest = dumps[0]
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.write(newest, arcname=newest.name)
    return f"backup_{datetime.now():%Y-%m-%d_%H-%M}.zip", buffer.getvalue()


async def send_backup_email() -> tuple[bool, str]:
    """Отправляет ZIP с SQL-дампом на общий адрес уведомлений."""
    from app.services import notify as notify_service

    from app.config import settings

    if not (settings.smtp_host and settings.notify_email_to):
        return False, "Почта не настроена: заполните SMTP_* и NOTIFY_EMAIL_TO"

    archive = _backup_zip()
    if archive is None:
        return False, "Резервных копий ещё нет"
    filename, content = archive

    ok = await notify_service.send_file_email(
        settings.notify_email_to,
        "Резервная копия базы — Учёт поставок сырья",
        "Во вложении архив с резервной копией базы (milk_supply.sql — обычный текст, "
        "открывается Блокнотом, внутри же инструкция по восстановлению).",
        filename,
        content,
        subtype="zip",
    )
    if ok:
        return True, f"Архив {filename} отправлен на {settings.notify_email_to}"
    return False, "Не удалось отправить копию. Проверьте настройки почты"
