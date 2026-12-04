"""Определение сорта молока по версиям норм (СТБ 1598-2006) с детализацией по критериям."""
from __future__ import annotations

from typing import Any

from app.reference_data import CRITERION_FIELDS


def _indicator_values(indicators: dict[str, Any]) -> dict[str, Any]:
    """Словарь «поле партии → значение», где None/пустые строки считаются отсутствующими."""
    result = {}
    for key, value in indicators.items():
        if value is None or (isinstance(value, str) and not value.strip()):
            continue
        result[key] = value
    return result


def evaluate_criteria(indicators: dict[str, Any], norms: dict[str, Any], grade: str) -> tuple[bool, list[dict[str, Any]], list[str]]:
    """Проверяет критерии сорта.

    Возвращает (соответствует, список проверок [{criterion, field, value, limit, ok}],
    список отсутствующих показателей). Отсутствующий показатель → сорт не определён.
    """
    values = _indicator_values(indicators)
    criteria: dict[str, Any] = (norms.get("criteria") or {}).get(grade) or {}
    checks: list[dict[str, Any]] = []
    missing: list[str] = []
    ok = True
    for criterion, limit in criteria.items():
        field = CRITERION_FIELDS.get(criterion)
        if limit is None or field is None:
            continue
        value = values.get(field)
        if value is None:
            missing.append(field)
            continue
        try:
            v = float(value)
            lim = float(limit)
        except (TypeError, ValueError):
            missing.append(field)
            continue
        passed = v >= lim if criterion.endswith("_min") else v <= lim
        checks.append({"criterion": criterion, "field": field, "value": v, "limit": lim, "ok": passed})
        ok = ok and passed
    return ok, checks, missing


def mandatory_violations(indicators: dict[str, Any], norms: dict[str, Any]) -> list[dict[str, Any]]:
    """Нарушения обязательных требований (для любого сорта) → «несортовое»."""
    mandatory = norms.get("mandatory") or {}
    if not mandatory:
        return []
    values = _indicator_values(indicators)
    violations = []
    for criterion, limit in mandatory.items():
        field = CRITERION_FIELDS.get(criterion)
        value = values.get(field)
        if field is None or limit is None or value is None:
            continue
        try:
            v, lim = float(value), float(limit)
        except (TypeError, ValueError):
            continue
        passed = v >= lim if criterion.endswith("_min") else v <= lim
        if not passed:
            violations.append({"criterion": criterion, "field": field, "value": v, "limit": lim})
    return violations


def determine_grade(indicators: dict[str, Any], norms: dict[str, Any]) -> dict[str, Any]:
    """Определяет сорт: сверху вниз по списку ``grades``.

    Результат::

        {"grade": "экстра"|"высший"|"первый"|"несортовое"|None,
         "reason": str, "checks": {grade: [...]}, "missing": [...], "violations": [...]}
    """
    grades: list[str] = norms.get("grades") or []
    checks_by_grade: dict[str, list[dict[str, Any]]] = {}
    missing: set[str] = set()
    violations = mandatory_violations(indicators, norms)
    if violations:
        return {"grade": "несортовое", "reason": "Нарушены обязательные требования", "checks": {}, "missing": [], "violations": violations}

    # Если ни один числовой показатель не заполнен — данных недостаточно
    if not _indicator_values(indicators):
        return {"grade": None, "reason": "Показатели качества не введены", "checks": {}, "missing": [], "violations": []}

    for grade in grades:
        ok, checks, miss = evaluate_criteria(indicators, norms, grade)
        checks_by_grade[grade] = checks
        if ok and not miss:
            return {"grade": grade, "reason": f"Соответствует сорту «{grade}»", "checks": checks_by_grade, "missing": [], "violations": []}
        if miss and ok:
            # Введённые показатели этому сорту соответствуют, но часть не введена — сорт не определяем,
            # пока лаборатория не закончит анализ (иначе можно занизить сорт поставщику)
            missing.update(miss)
            return {"grade": None, "reason": "Недостаточно показателей для определения сорта", "checks": checks_by_grade, "missing": sorted(missing), "violations": []}
    return {"grade": "несортовое", "reason": "Не соответствует ни одному сорту", "checks": checks_by_grade, "missing": [], "violations": []}


def explain(indicators: dict[str, Any], norms: dict[str, Any]) -> dict[str, Any]:
    """Детализация по всем сортам (для интерфейса лаборанта)."""
    grades = norms.get("grades") or []
    detail = {}
    for grade in grades:
        ok, checks, missing = evaluate_criteria(indicators, norms, grade)
        detail[grade] = {"ok": ok and not missing, "checks": checks, "missing": missing}
    return detail
