"""Настройки приложения, читаемые из .env и переменных окружения.

Используется pydantic-settings: значения из .env переопределяются переменными
окружения (12-factor). Секреты (SECRET_KEY, пароль БД) хранятся только в .env.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo  # noqa: F401  (оставлено для документации; фактически используется фиксированное смещение)

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Корень проекта (C:\moloko) — от него отсчитываются шаблоны, статика, экспорты.
BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Все настройки приложения в одном месте."""

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",  # читаем C:\moloko\.env, если он существует
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,  # DATABASE_URL и database_url равнозначны
        populate_by_name=True,
    )

    # --- База данных ---
    # Основная СУБД — PostgreSQL (асинхронный драйвер asyncpg). База и пользователь
    # создаются скриптом init_db.sql, схема — миграциями Alembic.
    database_url: str = Field(
        default="postgresql+asyncpg://milk_app:strong_password@localhost:5432/milk_supply",
        validation_alias="DATABASE_URL",
    )
    test_database_url: str | None = Field(default=None, validation_alias="TEST_DATABASE_URL")
    db_pool_size: int = Field(default=10, ge=1)
    db_max_overflow: int = Field(default=10, ge=0)
    db_echo: bool = Field(default=False)

    # --- Безопасность ---
    secret_key: str = Field(default="CHANGE_ME", validation_alias="SECRET_KEY")
    jwt_algorithm: str = Field(default="HS256", validation_alias="JWT_ALGORITHM")
    access_token_expire_minutes: int = Field(default=60, gt=0, validation_alias="ACCESS_TOKEN_EXPIRE_MINUTES")
    admin_login: str = Field(default="admin", validation_alias="ADMIN_LOGIN")
    admin_password: str = Field(default="admin123", validation_alias="ADMIN_PASSWORD")
    admin_full_name: str = Field(default="Администратор", validation_alias="ADMIN_FULL_NAME")

    # --- Приложение ---
    app_name: str = Field(default="Учёт поставок сырья — Сморгонские молочные продукты", validation_alias="APP_NAME")
    enterprise_name: str = Field(
        default="Филиал «Сморгонские молочные продукты» ОАО «Лидский молочно-консервный комбинат»",
        validation_alias="ENTERPRISE_NAME",
    )
    enterprise_address: str = Field(
        default="236000, Гродненская обл., г. Сморгонь, ул. Я. Коласа, д. 78",
        validation_alias="ENTERPRISE_ADDRESS",
    )
    utc_offset_hours: int = Field(default=3, validation_alias="UTC_OFFSET_HOURS")
    base_url: str = Field(default="http://127.0.0.1:8000", validation_alias="BASE_URL")

    # --- Интеграции ---
    one_c_url: str = Field(default="", validation_alias="ONE_C_URL")
    one_c_token: str = Field(default="", validation_alias="ONE_C_TOKEN")
    counters_url: str = Field(default="", validation_alias="COUNTERS_URL")
    warehouse_url: str = Field(default="", validation_alias="WAREHOUSE_URL")
    warehouse_token: str = Field(default="", validation_alias="WAREHOUSE_TOKEN")
    lab_url: str = Field(default="", validation_alias="LAB_URL")
    integration_timeout_seconds: float = Field(default=10.0, gt=0, validation_alias="INTEGRATION_TIMEOUT_SECONDS")
    integration_max_attempts: int = Field(default=5, ge=1, validation_alias="INTEGRATION_MAX_ATTEMPTS")
    integration_retry_seconds: float = Field(default=60.0, gt=0, validation_alias="INTEGRATION_RETRY_SECONDS")
    integration_token: str = Field(default="", validation_alias="INTEGRATION_TOKEN")
    cors_origins: str = Field(default="*", validation_alias="CORS_ORIGINS")

    # --- Эксплуатация ---
    log_level: str = Field(default="INFO", validation_alias="LOG_LEVEL")
    export_dir: Path = Field(default=Path("exports"), validation_alias="EXPORT_DIR")
    pdf_font_path: str = Field(default="", validation_alias="PDF_FONT_PATH")

    # Уведомления (Telegram / e-mail). Пустые значения — канал выключен.
    telegram_bot_token: str = Field(default="", validation_alias="TELEGRAM_BOT_TOKEN")
    telegram_chat_id: str = Field(default="", validation_alias="TELEGRAM_CHAT_ID")
    smtp_host: str = Field(default="", validation_alias="SMTP_HOST")
    smtp_port: int = Field(default=465, validation_alias="SMTP_PORT")
    smtp_user: str = Field(default="", validation_alias="SMTP_USER")
    smtp_password: str = Field(default="", validation_alias="SMTP_PASSWORD")
    notify_email_to: str = Field(default="", validation_alias="NOTIFY_EMAIL_TO")

    # Эксплуатация
    backup_dir: str = Field(default=r"C:\moloko\backups", validation_alias="BACKUP_DIR")
    pg_dump_path: str = Field(default="", validation_alias="PG_DUMP")
    seed_demo_data: bool = Field(default=True, validation_alias="SEED_DEMO")
    notify_digest_minutes: int = Field(default=15, validation_alias="NOTIFY_DIGEST_MINUTES")
    debt_alert_days: int = Field(default=14, validation_alias="DEBT_ALERT_DAYS")
    docs_allowed_ips: str = Field(default="127.0.0.1,::1", validation_alias="DOCS_ALLOWED_IPS")
    audit_retention_days: int = Field(default=365, validation_alias="AUDIT_RETENTION_DAYS")
    integration_retention_days: int = Field(default=180, validation_alias="INTEGRATION_RETENTION_DAYS")

    @field_validator("database_url", "test_database_url", mode="after")
    @classmethod
    def _normalize_url(cls, v):
        """Приводим URL к нужному драйверу: asyncpg для PostgreSQL, aiosqlite для SQLite."""
        if v is None:
            return v
        url = str(v)
        if url.startswith("postgresql://"):
            return url.replace("postgresql://", "postgresql+asyncpg://", 1)
        if url.startswith("sqlite://") and not url.startswith("sqlite+aiosqlite://"):
            return url.replace("sqlite://", "sqlite+aiosqlite://", 1)
        return url

    @property
    def is_sqlite(self) -> bool:
        return str(self.database_url).startswith("sqlite")

    @property
    def tz(self):
        """Часовой пояс предприятия как фиксированное смещение (РБ: UTC+3)."""
        from datetime import timezone, timedelta

        return timezone(timedelta(hours=self.utc_offset_hours))

    @property
    def export_dir_resolved(self) -> Path:
        p = self.export_dir
        return p if p.is_absolute() else BASE_DIR / p

    @property
    def templates_dir(self) -> Path:
        return BASE_DIR / "app" / "templates"

    @property
    def static_dir(self) -> Path:
        return BASE_DIR / "app" / "static"


@lru_cache
def get_settings() -> Settings:
    """Синглтон настроек (кэшируется на время процесса)."""
    return Settings()


settings = get_settings()
