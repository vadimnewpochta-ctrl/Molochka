"""Справочные данные: нормы СТБ 1598-2006, матрица прав ролей, ставки доплат по умолчанию.

Все значения настраиваются в интерфейсе (нормы — версиями, права — администратором).
Здесь хранятся только значения «по умолчанию» для первичной инициализации.
"""
from __future__ import annotations

from typing import Any

# ---------------------------------------------------------------------------
# 1. Нормы качества сырого молока (СТБ 1598-2006). Критерий = None не проверяется.
#    ВНИМАНИЕ: значения сверяются с лабораторией предприятия при внедрении (см. docs).
# ---------------------------------------------------------------------------
STB_1598_NORMS: dict[str, Any] = {
    "grades": ["экстра", "высший", "первый"],
    "criteria": {
        "экстра": {
            "protein_min": 3.0,
            "fat_min": None,
            "somatic_cells_max": 300000,
            "kmafanm_max": 100000,
            "acidity_min": 16.0,
            "acidity_max": 18.0,
            "density_min": 1028.0,
            "purity_group_max": 1,
            "temperature_max": 10.0,
        },
        "высший": {
            "protein_min": 2.8,
            "fat_min": None,
            "somatic_cells_max": 500000,
            "kmafanm_max": 300000,
            "acidity_min": 16.0,
            "acidity_max": 18.0,
            "density_min": 1027.0,
            "purity_group_max": 1,
            "temperature_max": 10.0,
        },
        "первый": {
            "protein_min": 2.6,
            "fat_min": None,
            "somatic_cells_max": 1000000,
            "kmafanm_max": 500000,
            "acidity_min": 16.0,
            "acidity_max": 19.0,
            "density_min": 1027.0,
            "purity_group_max": 2,
            "temperature_max": 10.0,
        },
    },
    # Требования, обязательные для любого сорта (при нарушении — «несортовое»)
    "mandatory": {
        "acidity_min": 15.8,
        "acidity_max": 19.9,
        "temperature_max": 12.0,
    },
}

# Названия критериев для интерфейса
CRITERION_LABELS: dict[str, str] = {
    "protein_min": "Белок, % (не менее)",
    "fat_min": "Жир, % (не менее)",
    "somatic_cells_max": "Соматические клетки, тыс./см³ (не более)",
    "kmafanm_max": "КМАФАнМ, КОЕ/см³ (не более)",
    "acidity_min": "Кислотность, °T (не менее)",
    "acidity_max": "Кислотность, °T (не более)",
    "density_min": "Плотность, кг/м³ (не менее)",
    "purity_group_max": "Группа чистоты (не более)",
    "temperature_max": "Температура, °C (не более)",
}

# Поля партии, из которых берутся значения критериев
CRITERION_FIELDS: dict[str, str] = {
    "protein_min": "protein_percent",
    "fat_min": "fat_percent",
    "somatic_cells_max": "somatic_cells",
    "kmafanm_max": "kmafanm",
    "acidity_min": "acidity",
    "acidity_max": "acidity",
    "density_min": "density",
    "purity_group_max": "purity_group",
    "temperature_max": "temperature",
}

# ---------------------------------------------------------------------------
# 2. Матрица прав: роль → список прав. Администратор имеет все права всегда.
# ---------------------------------------------------------------------------
ROLE_PERMISSIONS: dict[str, list[str]] = {
    "admin": ["*"],
    "receiver": [  # Приёмщик сырья
        "suppliers:read",
        "batches:read",
        "batches:write",
        "acceptances:read",
        "discrepancies:read",
        "discrepancies:write",
        "receipts:read",
        "integrations:read",
        "integrations:counters",
        "production:read",
    ],
    "lab": [  # Лаборант
        "batches:read",
        "batches:lab",
        "norms:read",
        "reports:read",
        "discrepancies:read",
    ],
    "economist": [  # Экономист по сырью
        "suppliers:read",
        "suppliers:write",
        "batches:read",
        "batches:grade",
        "acceptances:read",
        "acceptances:write",
        "acceptances:confirm",
        "receipts:read",
        "discrepancies:read",
        "discrepancies:write",
        "settlements:read",
        "settlements:write",
        "norms:read",
        "norms:write",
        "reports:read",
    ],
    "accountant": [  # Бухгалтер
        "suppliers:read",
        "batches:read",
        "acceptances:read",
        "receipts:read",
        "settlements:read",
        "settlements:write",
        "reports:read",
        "integrations:read",
    ],
    "manager": [  # Руководитель
        "suppliers:read",
        "batches:read",
        "acceptances:read",
        "receipts:read",
        "discrepancies:read",
        "settlements:read",
        "norms:read",
        "reports:read",
        "integrations:read",
        "audit:read",
        "production:read",
    ],
}

ALL_PERMISSIONS: list[str] = sorted({p for perms in ROLE_PERMISSIONS.values() for p in perms if p != "*"} | {
    "users:read", "users:write", "audit:read", "integrations:write", "production:write", "batches:lab", "acceptances:confirm", "batches:grade", "norms:write",
})

PERMISSION_LABELS: dict[str, str] = {
    "suppliers:read": "Поставщики — просмотр",
    "suppliers:write": "Поставщики — изменение",
    "batches:read": "Партии — просмотр",
    "batches:write": "Партии — регистрация и вес",
    "batches:lab": "Партии — ввод показателей качества",
    "batches:grade": "Партии — ручная корректировка сорта",
    "acceptances:read": "Акты приёмки — просмотр",
    "acceptances:write": "Акты приёмки — оформление и расчёт",
    "acceptances:confirm": "Акты приёмки — подтверждение",
    "receipts:read": "Квитанции — формирование",
    "discrepancies:read": "Акты расхождений — просмотр",
    "discrepancies:write": "Акты расхождений — оформление",
    "settlements:read": "Взаиморасчёты — просмотр",
    "settlements:write": "Взаиморасчёты — изменение",
    "reports:read": "Отчёты",
    "norms:read": "Нормы качества — просмотр",
    "norms:write": "Нормы качества — изменение",
    "integrations:read": "Интеграции — журнал",
    "integrations:write": "Интеграции — отправка и повторы",
    "integrations:counters": "Интеграции — импорт весов со счётчиков",
    "audit:read": "Журнал аудита",
    "users:read": "Пользователи — просмотр",
    "users:write": "Пользователи — управление",
    "production:read": "Производство — просмотр",
    "production:write": "Производство — партии продукции и связи",
}

# ---------------------------------------------------------------------------
# 3. Ставки доплат по умолчанию (BYN); у каждого поставщика переопределяются в справочнике.
# ---------------------------------------------------------------------------
DEFAULT_SURCHARGE_RATES: dict[str, float] = {
    # Доплата за белок: BYN на каждый 1 % белка выше базисного (за 1 кг зачётного веса)
    "protein_per_pct": 0.10,
    # Доплата за охлаждение, BYN/кг физического веса
    "cooling_per_kg": 0.00,
    # Доплата за доставку (самовывоз), BYN/кг физического веса
    "delivery_per_kg": 0.00,
    # Надбавка за молоко, закупленное у населения, BYN/кг
    "population_per_kg": 0.00,
}

# Шаблоны номеров документов
DOC_PREFIXES = {
    "acceptance": "АП",       # акт приёмки
    "discrepancy": "АР",       # акт расхождений
    "receipt": "КВ",           # квитанция
    "settlement": "ВС",        # взаиморасчёт
}

REGIONS = ["Сморгонский", "Островецкий"]
