"""Журнал аудита: только добавление (UPDATE/DELETE запрещены триггером PostgreSQL)."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import func, BigInteger, DateTime, Index, Integer, String, event, text
from app.models.types import JSONType as JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

# Запрет изменения и удаления записей аудита.
AUDIT_APPEND_ONLY_FUNCTION_SQL = """
CREATE OR REPLACE FUNCTION milk_audit_log_append_only() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'audit_log: изменение и удаление записей запрещены (операция %)', TG_OP;
END;
$$ LANGUAGE plpgsql;
"""

AUDIT_APPEND_ONLY_TRIGGER_SQL = (
    "CREATE TRIGGER trg_audit_log_append_only BEFORE UPDATE OR DELETE ON audit_log "
    "FOR EACH ROW EXECUTE FUNCTION milk_audit_log_append_only();"
)

# Те же гарантии для SQLite (локальный запуск): отдельные триггеры на UPDATE и DELETE.
AUDIT_APPEND_ONLY_SQLITE_SQL = (
    "CREATE TRIGGER trg_audit_log_append_only_update BEFORE UPDATE ON audit_log "
    "BEGIN SELECT RAISE(ABORT, 'audit_log: изменение записей запрещено'); END;",
    "CREATE TRIGGER trg_audit_log_append_only_delete BEFORE DELETE ON audit_log "
    "BEGIN SELECT RAISE(ABORT, 'audit_log: удаление записей запрещено'); END;",
)


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    user_id: Mapped[int | None] = mapped_column(Integer, index=True)
    user_login: Mapped[str | None] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    old_value: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    new_value: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    ip_address: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        Index("ix_audit_log_entity", "entity_type", "entity_id"),
        Index("ix_audit_log_created_at", "created_at"),
    )


# При создании таблицы через metadata.create_all (тесты, быстрый старт) сразу создаём триггер.
@event.listens_for(AuditLog.__table__, "after_create")
def _create_audit_trigger(target, connection, **kw) -> None:  # pragma: no cover - покрытие в тестах БД
    if connection.dialect.name == "postgresql":
        connection.execute(text(AUDIT_APPEND_ONLY_FUNCTION_SQL))
        connection.execute(text(AUDIT_APPEND_ONLY_TRIGGER_SQL))
    elif connection.dialect.name == "sqlite":
        for statement in AUDIT_APPEND_ONLY_SQLITE_SQL:
            connection.execute(text(statement))
