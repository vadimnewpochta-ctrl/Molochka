"""Безопасность: хеширование паролей (Argon2id), JWT, проверка ролей (RBAC), CSRF для веб-интерфейса.

Схема аутентификации:
* API-клиенты передают токен в заголовке ``Authorization: Bearer <token>``;
* браузерный интерфейс получает тот же JWT в HttpOnly-cookie ``milk_session`` и
  защищает POST-запросы двойным cookie-CSRF (``milk_csrf`` + заголовок X-CSRF-Token).
"""
from __future__ import annotations

import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError, InvalidHashError
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import get_db
from app.models import RolePermission, User
from app.models.enums import UserRole

SESSION_COOKIE = "milk_session"
CSRF_COOKIE = "milk_csrf"
SESSION_SINCE_COOKIE = "milk_since"   # момент входа, для таймера сеанса в шапке
CSRF_HEADER = "X-CSRF-Token"
CSRF_FIELD = "csrf_token"

# Ограничение скорости подбора пароля: не более LOGIN_MAX_ATTEMPTS за LOGIN_WINDOW_SECONDS
LOGIN_MAX_ATTEMPTS = 5
LOGIN_WINDOW_SECONDS = 300
_login_attempts: dict[str, list[float]] = {}

_password_hasher = PasswordHasher()  # Argon2id по умолчанию


# ---------- Пароли ----------
def hash_password(password: str) -> str:
    """Хеширование парола Argon2id (соль и параметры внутри хеша)."""
    return _password_hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _password_hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


# ---------- JWT ----------
def create_access_token(user_id: int, role: str, expires_minutes: int | None = None) -> str:
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=expires_minutes or settings.access_token_expire_minutes)).timestamp()),
        "jti": secrets.token_hex(8),
    }
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)


def decode_token(token: str) -> dict[str, Any] | None:
    """Декодирует токен; возвращает None при ошибке, истечении или смене алгоритма."""
    try:
        return jwt.decode(token, settings.secret_key, algorithms=[settings.jwt_algorithm])
    except jwt.PyJWTError:
        return None


async def _load_user_by_token(db: AsyncSession, token: str | None) -> User | None:
    if not token:
        return None
    payload = decode_token(token)
    if not payload:
        return None

    # Отозванная сессия (принудительный выход администратором) — токен недействителен
    jti = payload.get("jti")
    if jti:
        from app.models import UserSession

        session_row = await db.scalar(select(UserSession).where(UserSession.jti == jti))
        if session_row is not None and session_row.revoked_at is not None:
            return None

    try:
        user_id = int(payload.get("sub", "0"))
    except (TypeError, ValueError):
        return None
    user = await db.get(User, user_id)
    if user is None or not user.is_active:
        return None
    return user


# ---------- Зависимости FastAPI ----------
_bearer = HTTPBearer(auto_error=False, description="JWT из POST /api/auth/login")


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Текущий пользователь: Bearer-токен (API) или cookie сессии (веб-интерфейс)."""
    token = credentials.credentials if credentials else request.cookies.get(SESSION_COOKIE)
    user = await _load_user_by_token(db, token)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Требуется аутентификация: передайте действующий токен (Authorization: Bearer) или войдите в интерфейсе",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


async def has_permission(db: AsyncSession, role: str, permission: str) -> bool:
    """Проверка права по матрице role_permissions (администратор имеет все права)."""
    if role == UserRole.admin.value:
        return True
    stmt = select(
        exists().where(
            RolePermission.role == role,
            RolePermission.permission == permission,
        )
    )
    return bool(await db.scalar(stmt))


def require_permission(permission: str):
    """Фабрика зависимостей: ``Depends(require_permission("batches:write"))``."""

    async def _checker(request: Request, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> User:
        if not await has_permission(db, user.role, permission):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"Недостаточно прав: требуется '{permission}'")
        request.state.permission = permission
        return user

    return _checker


# ---------- Ограничение попыток входа ----------
def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def check_login_rate_limit(ip: str) -> None:
    now = time.monotonic()
    attempts = [t for t in _login_attempts.get(ip, []) if now - t < LOGIN_WINDOW_SECONDS]
    if len(attempts) >= LOGIN_MAX_ATTEMPTS:
        _login_attempts[ip] = attempts
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Слишком много попыток входа. Попробуйте через 5 минут")
    _login_attempts[ip] = attempts


def register_login_failure(ip: str) -> None:
    _login_attempts.setdefault(ip, []).append(time.monotonic())


def register_login_success(ip: str) -> None:
    _login_attempts.pop(ip, None)


# ---------- CSRF для веб-форм (двойная cookie) ----------
def issue_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def verify_csrf(request: Request, form_value: str | None = None) -> bool:
    """Сравнивает cookie ``milk_csrf`` с заголовком X-CSRF-Token или полем формы csrf_token."""
    cookie = request.cookies.get(CSRF_COOKIE)
    if not cookie:
        return False
    sent = request.headers.get(CSRF_HEADER) or form_value
    return bool(sent) and secrets.compare_digest(cookie, sent)


__all__ = [
    "SESSION_COOKIE",
    "CSRF_COOKIE",
    "CSRF_HEADER",
    "CSRF_FIELD",
    "CurrentUser",
    "hash_password",
    "verify_password",
    "create_access_token",
    "decode_token",
    "get_current_user",
    "has_permission",
    "require_permission",
    "check_login_rate_limit",
    "register_login_failure",
    "register_login_success",
    "_client_ip",
    "issue_csrf_token",
    "verify_csrf",
]
