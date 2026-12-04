"""Схемы аутентификации и пользователей."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import UserRole


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64, description="Логин", examples=["admin"])
    password: str = Field(min_length=1, max_length=128, description="Пароль")


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int = Field(description="Срок действия, секунды")


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    login: str
    full_name: str
    role: UserRole
    is_active: bool


class UserCreate(BaseModel):
    login: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-zА-Яа-яЁё0-9_.\-]+$")
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=255)
    role: UserRole = UserRole.receiver
    is_active: bool = True


class UserUpdate(BaseModel):
    password: str | None = Field(default=None, min_length=8, max_length=128)
    full_name: str | None = Field(default=None, min_length=1, max_length=255)
    role: UserRole | None = None
    is_active: bool | None = None


class ChangePasswordRequest(BaseModel):
    old_password: str
    new_password: str = Field(min_length=8, max_length=128)


class RolePermissionsOut(BaseModel):
    role: str
    permissions: list[str]


class RolePermissionsUpdate(BaseModel):
    permissions: list[str]


class MeOut(UserOut):
    """Текущий пользователь с перечнем его прав (для интерфейса и клиентских приложений)."""

    permissions: list[str] = Field(default_factory=list, description="Права роли пользователя")
    role_label: str = Field(default="", description="Название роли на русском")
