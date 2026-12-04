"""Импорт всех моделей: обеспечивает единый MetaData для Alembic и create_all."""
from app.models.audit import AuditLog
from app.models.base import Base, TimestampMixin
from app.models.batch import BatchDraft, QualityIndicator, RawBatch
from app.models.enums import (
    ROLE_LABELS,
    STATUS_LABELS,
    BatchStatus,
    DiscrepancyKind,
    Grade,
    IntegrationDirection,
    IntegrationStatus,
    IntegrationSystem,
    UserRole,
)
from app.models.integration import IntegrationLog
from app.models.planning import IntakePlan
from app.models.notifications import UserNotification
from app.models.feed import NotificationFeed
from app.models.password_reset import PasswordReset
from app.models.registration import RegistrationRequest
from app.models.session import LoginEvent, UserSession
from app.models.shift import Shift
from app.models.production import ProductBatch, RawBatchProductBatch
from app.models.quality_norms import QualityNorms
from app.models.settlement import Settlement
from app.models.acceptance import Acceptance, DiscrepancyAct, Receipt
from app.models.supplier import Supplier
from app.models.user import RolePermission, User

__all__ = [
    "Base",
    "TimestampMixin",
    "AuditLog",
    "BatchDraft",
    "QualityIndicator",
    "RawBatch",
    "IntegrationLog",
    "IntakePlan",
    "Shift",
    "LoginEvent",
    "UserSession",
    "UserNotification",
    "PasswordReset",
    "NotificationFeed",
    "RegistrationRequest",
    "ProductBatch",
    "RawBatchProductBatch",
    "QualityNorms",
    "Settlement",
    "Acceptance",
    "DiscrepancyAct",
    "Receipt",
    "Supplier",
    "RolePermission",
    "User",
    "BatchStatus",
    "DiscrepancyKind",
    "Grade",
    "IntegrationDirection",
    "IntegrationStatus",
    "IntegrationSystem",
    "UserRole",
    "ROLE_LABELS",
    "STATUS_LABELS",
]
