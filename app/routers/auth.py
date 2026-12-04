"""Аутентификация (JWT + cookie сессии), пользователи, матрица прав ролей."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.audit import client_ip, write_audit
from app.config import settings
from app.models import RolePermission, User
from app.models.enums import ROLE_LABELS, UserRole
from app.reference_data import ALL_PERMISSIONS, PERMISSION_LABELS, ROLE_PERMISSIONS
from app.schemas.auth import (
    ChangePasswordRequest,
    LoginRequest,
    MeOut,
    RolePermissionsOut,
    RolePermissionsUpdate,
    TokenResponse,
    UserCreate,
    UserOut,
    UserUpdate,
)
from app.schemas.common import Message, Page
from app.security import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    check_login_rate_limit,
    create_access_token,
    hash_password,
    issue_csrf_token,
    register_login_failure,
    register_login_success,
    require_permission,
    verify_password,
)
from app.security import _client_ip
from app.services import registry
from app.security import CurrentUser

from .deps import Db, Limit, Offset, page, paginate

router = APIRouter(prefix="/api/auth", tags=["Аутентификация"])
users_router = APIRouter(prefix="/api/users", tags=["Пользователи"])
roles_router = APIRouter(prefix="/api/roles", tags=["Пользователи"])


def _set_session_cookies(response: Response, token: str) -> None:
    """Cookie сессии для веб-интерфейса + CSRF-cookie (двойная отправка)."""
    max_age = settings.access_token_expire_minutes * 60
    response.set_cookie(SESSION_COOKIE, token, max_age=max_age, httponly=True, samesite="lax")
    response.set_cookie(CSRF_COOKIE, issue_csrf_token(), max_age=max_age, httponly=False, samesite="lax")


@router.post("/login", response_model=TokenResponse, summary="Вход: JWT-токен")
async def login(request: Request, db: Db, data: LoginRequest, response: Response):
    """Проверяет логин/пароль (argon2), выдаёт JWT. Одновременно ставит cookie для веб-интерфейса.

    Защита от перебора: не более 5 попыток за 5 минут с одного IP (429).
    """
    ip = _client_ip(request)
    check_login_rate_limit(ip)
    user = (await db.scalars(select(User).where(User.login == data.username.strip()))).first()
    if user is None or not user.is_active or not verify_password(user.password_hash, data.password):
        register_login_failure(ip)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Неверный логин или пароль")
    register_login_success(ip)
    token = create_access_token(user.id, user.role)
    _set_session_cookies(response, token)
    await write_audit(session=db, user=user, action="auth.login", entity_type="users", entity_id=user.id, ip_address=ip)
    return TokenResponse(access_token=token, expires_in=settings.access_token_expire_minutes * 60)


@router.post("/logout", response_model=Message, summary="Выход: очистить cookie сессии")
async def logout(response: Response):
    response.delete_cookie(SESSION_COOKIE)
    response.delete_cookie(CSRF_COOKIE)
    return Message(message="Сессия завершена")


@router.get("/me", response_model=MeOut, summary="Текущий пользователь и его права")
async def me(user: CurrentUser, db: Db):
    from app.security import has_permission

    if user.role == UserRole.admin.value:
        permissions = list(ALL_PERMISSIONS)
    else:
        permissions = list((await db.scalars(select(RolePermission.permission).where(RolePermission.role == user.role))).all())
    return MeOut(
        id=user.id, login=user.login, full_name=user.full_name, role=user.role, is_active=user.is_active,
        permissions=sorted(permissions), role_label=ROLE_LABELS.get(user.role, user.role),
    )


@router.post("/change-password", response_model=Message, summary="Сменить собственный пароль")
async def change_password(request: Request, db: Db, data: ChangePasswordRequest, user: CurrentUser):
    if not verify_password(user.password_hash, data.old_password):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Текущий пароль указан неверно")
    if data.old_password == data.new_password:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Новый пароль совпадает с текущим")
    user.password_hash = hash_password(data.new_password)
    await write_audit(session=db, user=user, action="user.change_password", entity_type="users", entity_id=user.id,
                      ip_address=client_ip(request))
    return Message(message="Пароль изменён")


# ---------- Пользователи (администратор) ----------
@users_router.get("", response_model=Page[UserOut], summary="Список пользователей")
async def list_users(db: Db, user: Annotated[User, Depends(require_permission("users:read"))], limit: Limit = 50, offset: Offset = 0):
    total, rows = await paginate(db, select(User), limit, offset, [User.login])
    return page(total, rows)


@users_router.post("", response_model=UserOut, status_code=201, summary="Создать пользователя")
async def create_user(request: Request, db: Db, data: UserCreate, user: Annotated[User, Depends(require_permission("users:write"))]):
    return await registry.create_user(db, data, user, ip=client_ip(request))


@users_router.get("/{user_id}", response_model=UserOut, summary="Карточка пользователя")
async def get_user(db: Db, user_id: int, user: Annotated[User, Depends(require_permission("users:read"))]):
    target = await db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    return target


@users_router.put("/{user_id}", response_model=UserOut, summary="Изменить пользователя (роль, ФИО, пароль, активность)")
async def update_user(request: Request, db: Db, user_id: int, data: UserUpdate, user: Annotated[User, Depends(require_permission("users:write"))]):
    target = await db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    return await registry.update_user(db, target, data, user, ip=client_ip(request))


# ---------- Матрица прав ----------
def _role_permissions_map(db_rows: list[RolePermission]) -> dict[str, list[str]]:
    result: dict[str, set[str]] = {role.value: set() for role in UserRole}
    for row in db_rows:
        result.setdefault(row.role, set()).add(row.permission)
    return {role: sorted(perms) for role, perms in result.items()}


@roles_router.get("/permissions", response_model=list[RolePermissionsOut], summary="Матрица прав по ролям")
async def list_role_permissions(db: Db, user: CurrentUser):
    """Доступно любому аутентифицированному пользователю (интерфейс скрывает недоступные разделы)."""
    rows = list((await db.scalars(select(RolePermission))).all())
    mapping = _role_permissions_map(rows)
    mapping[UserRole.admin.value] = sorted(ALL_PERMISSIONS)
    return [RolePermissionsOut(role=role, permissions=mapping.get(role, [])) for role in mapping]


@roles_router.put("/permissions/{role}", response_model=RolePermissionsOut, summary="Заменить права роли")
async def update_role_permissions(request: Request, db: Db, role: str, data: RolePermissionsUpdate,
                                  user: Annotated[User, Depends(require_permission("users:write"))]):
    unknown = sorted(set(data.permissions) - set(ALL_PERMISSIONS))
    if unknown:
        raise HTTPException(status_code=422, detail=f"Неизвестные права: {', '.join(unknown)}")
    await registry.set_role_permissions(db, role, data.permissions, user, ip=client_ip(request))
    return RolePermissionsOut(role=role, permissions=sorted(set(data.permissions)))


@roles_router.get("/permissions/catalog", response_model=dict, summary="Каталог прав с названиями и роли по умолчанию")
async def permissions_catalog(user: CurrentUser):
    """Справочник: код права → название; роли по умолчанию (как в seed)."""
    return {
        "permissions": [{"code": code, "label": PERMISSION_LABELS.get(code, code)} for code in ALL_PERMISSIONS],
        "roles": [{"code": role.value, "label": ROLE_LABELS.get(role.value, role.value),
                   "default_permissions": sorted(ROLE_PERMISSIONS.get(role.value, []))} for role in UserRole],
    }
