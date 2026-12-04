"""Перечисления и русские подписи к ним.

Значения перечислений хранятся в БД как строки (native_enum=False), чтобы не создавать
типы PostgreSQL и упростить миграции.
"""
from __future__ import annotations

from enum import Enum


class UserRole(str, Enum):
    """Роли пользователей (раздел 4 ТЗ)."""

    admin = "admin"            # Администратор
    receiver = "receiver"      # Приёмщик сырья
    lab = "lab"                # Лаборант
    economist = "economist"    # Экономист по сырью
    accountant = "accountant"  # Бухгалтер
    manager = "manager"        # Руководитель


ROLE_LABELS = {
    UserRole.admin: "Администратор",
    UserRole.receiver: "Приёмщик сырья",
    UserRole.lab: "Лаборант",
    UserRole.economist: "Экономист по сырью",
    UserRole.accountant: "Бухгалтер",
    UserRole.manager: "Руководитель",
}


class BatchStatus(str, Enum):
    """Статус партии сырья (п. 5.1 ТЗ)."""

    registered = "registered"                        # зарегистрирована (прибытие, вес не введён/не подтверждён)
    lab_control = "lab_control"                     # на лабораторном контроле
    accepted = "accepted"                            # принята
    accepted_with_discrepancy = "accepted_with_discrepancy"  # принята с расхождением
    returned = "returned"                            # возврат


STATUS_LABELS = {
    BatchStatus.registered: "Зарегистрирована",
    BatchStatus.lab_control: "На лабораторном контроле",
    BatchStatus.accepted: "Принята",
    BatchStatus.accepted_with_discrepancy: "Принята с расхождением",
    BatchStatus.returned: "Возврат",
}


class Grade(str, Enum):
    """Сорта молока-сырья по СТБ 1598-2006."""

    extra = "экстра"
    highest = "высший"
    first = "первый"
    substandard = "несортовое"


GRADE_ORDER = [Grade.extra, Grade.highest, Grade.first]


class DiscrepancyKind(str, Enum):
    quality = "quality"    # расхождение по качеству
    quantity = "quantity"  # расхождение по количеству (весу)


DISCREPANCY_KIND_LABELS = {DiscrepancyKind.quality: "Качество", DiscrepancyKind.quantity: "Количество"}


class IntegrationSystem(str, Enum):
    one_c = "1c"
    counter = "counter"
    lab = "lab"
    warehouse = "warehouse"
    api = "api"  # идемпотентность самого REST API


class IntegrationDirection(str, Enum):
    inbound = "inbound"    # входящий (в модуль)
    outbound = "outbound"  # исходящий (из модуля)


class IntegrationStatus(str, Enum):
    pending = "pending"
    success = "success"
    failed = "failed"
    skipped = "skipped"


INTEGRATION_STATUS_LABELS = {
    IntegrationStatus.pending: "В очереди",
    IntegrationStatus.success: "Успешно",
    IntegrationStatus.failed: "Ошибка",
    IntegrationStatus.skipped: "Пропущено (интеграция не настроена)",
}
