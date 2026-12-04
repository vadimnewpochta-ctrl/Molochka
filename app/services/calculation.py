"""Расчёт зачётного веса, жира, белка, цены и доплат.

Формулы (все веса — кг, деньги — BYN):
* жир_кг      = физический_вес × жир% / 100
* белок_кг    = физический_вес × белок% / 100
* зачётный    = физический_вес × жир% / базисный_жир%
* цена        = grade_prices[сорт] поставщика, иначе base_price_per_kg
* доплата за белок = max(0, белок% − базисный_белок%) × protein_per_pct × зачётный_вес
* доплаты за охлаждение/доставку/население = ставка × физический_вес (если признак установлен)
* итог = зачётный_вес × цена + доплаты + ручная корректировка
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from app.models import RawBatch, Supplier
from app.reference_data import DEFAULT_SURCHARGE_RATES

WEIGHT_QTY = Decimal("0.001")
MONEY_QTY = Decimal("0.01")
PRICE_QTY = Decimal("0.0001")


def q3(value: Decimal) -> Decimal:
    return value.quantize(WEIGHT_QTY, rounding=ROUND_HALF_UP)


def q2(value: Decimal) -> Decimal:
    return value.quantize(MONEY_QTY, rounding=ROUND_HALF_UP)


def _dec(value: Any, default: str = "0") -> Decimal:
    if value is None:
        return Decimal(default)
    return Decimal(str(value))


def _rates(supplier: Supplier) -> dict[str, Decimal]:
    rates = dict(DEFAULT_SURCHARGE_RATES)
    if supplier.surcharge_rates:
        rates.update({k: v for k, v in supplier.surcharge_rates.items() if v is not None})
    return {k: _dec(v) for k, v in rates.items()}


def price_for_grade(supplier: Supplier, grade: str | None) -> Decimal:
    """Цена за кг по сорту: grade_prices (JSONB поставщика) → base_price_per_kg."""
    if grade and supplier.grade_prices:
        price = supplier.grade_prices.get(grade)
        if price is not None:
            return _dec(price)
    return _dec(supplier.base_price_per_kg)


def calculate(batch: RawBatch, supplier: Supplier, grade: str | None = None) -> dict[str, Any]:
    """Возвращает словарь расчёта (все значения — Decimal, кроме details)."""
    grade = grade or batch.grade
    physical = _dec(batch.physical_weight_kg)
    fat = _dec(batch.fat_percent)
    protein = _dec(batch.protein_percent)
    base_fat = _dec(supplier.base_fat_percent, "3.4") or Decimal("3.4")
    base_protein = _dec(supplier.base_protein_percent, "3.0") or Decimal("3.0")
    rates = _rates(supplier)

    fat_kg = q3(physical * fat / Decimal(100))
    protein_kg = q3(physical * protein / Decimal(100))
    credited = q3(physical * fat / base_fat) if base_fat else q3(physical)

    price = price_for_grade(supplier, grade)
    base_amount = q2(credited * price)

    protein_excess = max(Decimal(0), protein - base_protein)
    protein_bonus = q2(protein_excess * rates["protein_per_pct"] * credited)
    cooling = q2(rates["cooling_per_kg"] * physical) if batch.is_cooled else Decimal("0.00")
    delivery = q2(rates["delivery_per_kg"] * physical) if batch.is_delivered else Decimal("0.00")
    population = q2(rates["population_per_kg"] * physical) if batch.is_population_milk else Decimal("0.00")
    surcharges = {"protein": protein_bonus, "cooling": cooling, "delivery": delivery, "population": population}
    surcharge_total = q2(sum(surcharges.values(), Decimal(0)))
    total = q2(base_amount + surcharge_total)

    return {
        "grade": grade,
        "physical_weight_kg": q3(physical),
        "credited_weight_kg": credited,
        "fat_kg": fat_kg,
        "protein_kg": protein_kg,
        "price_per_kg": price.quantize(PRICE_QTY, rounding=ROUND_HALF_UP),
        "base_amount": base_amount,
        "surcharges": surcharges,
        "surcharge_total": surcharge_total,
        "total_amount": total,
        "details": {
            "base_fat_percent": float(base_fat),
            "base_protein_percent": float(base_protein),
            "protein_excess_pct": float(protein_excess),
            "rates": {k: float(v) for k, v in rates.items()},
            "formula": {
                "fat_kg": "физ.вес × жир / 100",
                "protein_kg": "физ.вес × белок / 100",
                "credited_weight_kg": "физ.вес × жир / базисный жир",
                "protein": "max(0, белок − базисный белок) × ставка_за_белок × зачётный вес",
                "cooling": "ставка × физ.вес (если охлаждено)",
                "delivery": "ставка × физ.вес (если доставка)",
                "population": "ставка × физ.вес (если молоко от населения)",
                "total_amount": "зачётный вес × цена + доплаты",
            },
            "flags": {
                "is_cooled": batch.is_cooled,
                "is_delivered": batch.is_delivered,
                "is_population_milk": batch.is_population_milk,
            },
        },
    }


def to_money(d: Decimal) -> float:
    return float(q2(d))


def to_weight(d: Decimal) -> float:
    return float(q3(d))


def calculation_json(result: dict[str, Any]) -> dict[str, Any]:
    """Сериализует результат расчёта для JSONB acceptances и ответов API."""
    return {
        "grade": result["grade"],
        "physical_weight_kg": float(result["physical_weight_kg"]),
        "credited_weight_kg": float(result["credited_weight_kg"]),
        "fat_kg": float(result["fat_kg"]),
        "protein_kg": float(result["protein_kg"]),
        "price_per_kg": float(result["price_per_kg"]),
        "base_amount": float(result["base_amount"]),
        "surcharges": {k: float(v) for k, v in result["surcharges"].items()},
        "surcharge_total": float(result["surcharge_total"]),
        "total_amount": float(result["total_amount"]),
        "details": result["details"],
    }
