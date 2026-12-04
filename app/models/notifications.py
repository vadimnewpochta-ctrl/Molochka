"""Индивидуальные настройки уведомлений пользователя (почта и события)."""
from __future__ import annotations

from typing import Any, Optional

from sqlalchemy import Boolean, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin
from app.models.types import JSONType as JSONB


class UserNotification(TimestampMixin, Base):
    """Личная почта пользователя и подписка на события."""

    __tablename__ = "user_notifications"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    email: Mapped[Optional[str]] = mapped_column(String(255))
    telegram_chat_id: Mapped[Optional[str]] = mapped_column(String(64))
    # {"discrepancies": true, "returns": true, "integrations": true, "stuck": true, "shifts": false}
    events: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    digest_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=15, server_default="15")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
