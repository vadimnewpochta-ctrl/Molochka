"""Тесты сортности по СТБ 1598-2006 и расчёта стоимости."""
import pytest

from app.services.quality import determine_grade
from app.reference_data import STB_1598_NORMS


@pytest.mark.asyncio
async def test_grade_extra_passes():
    """Сорт «экстра»: белок ≥3.0, сом. клетки ≤300к, КМАФАнМ ≤100к."""
    indicators = {
        "protein_percent": 3.2, "somatic_cells": 250000, "kmafanm": 80000,
        "acidity": 17, "density": 1028, "purity_group": 1, "temperature": 4,
        "fat_percent": 3.6,
    }
    result = determine_grade(indicators, STB_1598_NORMS)
    assert result["grade"] == "экстра", result


@pytest.mark.asyncio
async def test_grade_highest_when_somatic_too_high():
    """Соматические > 300к → не «экстра», но ≤500к → «высший»."""
    indicators = {
        "protein_percent": 3.2, "somatic_cells": 400000, "kmafanm": 80000,
        "acidity": 17, "density": 1028, "purity_group": 1, "temperature": 4,
        "fat_percent": 3.6,
    }
    result = determine_grade(indicators, STB_1598_NORMS)
    assert result["grade"] == "высший", result


@pytest.mark.asyncio
async def test_grade_substandard_when_all_fail():
    indicators = {
        "protein_percent": 2.5, "somatic_cells": 800000, "kmafanm": 500000,
        "acidity": 25, "density": 1020, "purity_group": 3, "temperature": 15,
        "fat_percent": 2.8,
    }
    result = determine_grade(indicators, STB_1598_NORMS)
    assert result["grade"] == "несортовое", result


@pytest.mark.asyncio
async def test_grade_no_data():
    indicators = {}
    result = determine_grade(indicators, STB_1598_NORMS)
    assert result["grade"] is None


def test_calculation():
    from app.services.calculation import calculate
    from decimal import Decimal
    from unittest.mock import MagicMock

    batch = MagicMock()
    batch.physical_weight_kg = Decimal("5200")
    batch.fat_percent = Decimal("3.6")
    batch.protein_percent = Decimal("3.1")
    batch.is_cooled = False
    batch.is_delivered = False
    batch.is_population_milk = False
    batch.grade = "высший"

    supplier = MagicMock()
    supplier.base_fat_percent = Decimal("3.5")
    supplier.base_protein_percent = Decimal("3.0")
    supplier.base_price_per_kg = Decimal("0.90")
    supplier.grade_prices = None
    supplier.surcharge_rates = None

    r = calculate(batch, supplier, "высший")
    # credited = 5200 × 3.6 / 3.5 = 5348.571
    assert r["credited_weight_kg"] > Decimal("5348")
    assert r["fat_kg"] == Decimal("187.200")  # 5200 × 3.6 / 100
    assert r["total_amount"] > 0