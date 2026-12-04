"""Сброс пароля по e-mail: одноразовые токены (в базе — только хеш)."""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

TOKEN_TTL_MINUTES = 60


def make_token() -> tuple[str, str]:
    """Возвращает (токен для ссылки, его хеш для базы)."""
    raw = secrets.token_urlsafe(32)
    return raw, hashlib.sha256(raw.encode()).hexdigest()


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def expires_at() -> datetime:
    return datetime.now(timezone.utc) + timedelta(minutes=TOKEN_TTL_MINUTES)
