"""Журнал интеграции с внешними системами (1С, счётчики, лаборатория, склад)."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, Integer, String, Text, text
from app.models.types import JSONType as JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class IntegrationLog(TimestampMixin, Base):
    """Каждое обращение к внешней системе / от неё фиксируется здесь же.

    ``idempotency_key`` — уникальный ключ идемпотентности (заголовок Idempotency-Key
    или бизнес-ключ объекта), по нему при повторе возвращается сохранённый ответ.
    """

    __tablename__ = "integration_log"

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    system: Mapped[str] = mapped_column(String(32), nullable=False, index=True, comment="1c | counter | lab | warehouse | api")
    direction: Mapped[str] = mapped_column(String(16), nullable=False, comment="inbound | outbound")
    operation: Mapped[str] = mapped_column(String(64), nullable=False, comment="Например batch.create, acceptance.send")
    entity_type: Mapped[str | None] = mapped_column(String(64))
    entity_id: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending", server_default="pending", index=True)
    request_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    response_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    status_code: Mapped[int | None] = mapped_column(Integer, comment="HTTP-код ответа")
    error: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str | None] = mapped_column(String(200), unique=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default=text("0"))
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_integration_log_system_status", "system", "status"),
        Index("ix_integration_log_created_at", "created_at"),
    )
