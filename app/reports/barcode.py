"""Штрихкод партии (Code 128) для печати и сканирования на участке.

Используется библиотека python-barcode (чистый Python, без Pillow).
При отсутствии библиотеки возвращается None — вызывающий код отдаёт QR-код.
"""
from __future__ import annotations

import io
from typing import Optional


def barcode_svg(data: str) -> Optional[str]:
    """SVG со штрихкодом Code 128.

    :param data: содержимое (номер партии или бизнес-ключ), до 48 символов.
    :return: строка SVG или None, если библиотека недоступна / данные некорректны.
    """
    try:
        from barcode import Code128
        from barcode.writer import SVGWriter
    except Exception:  # noqa: BLE001 — библиотека необязательна
        return None

    value = (data or "").strip()[:48]
    if not value:
        return None

    try:
        buffer = io.BytesIO()
        # human=True добавляет читаемый текст под штрихкодом
        Code128(value, writer=SVGWriter()).write(buffer, options={
            "module_width": 0.28,
            "module_height": 12.0,
            "quiet_zone": 2.0,
            "font_size": 8,
            "text_distance": 3.0,
            "write_text": True,
        })
        return buffer.getvalue().decode("utf-8")
    except Exception:  # noqa: BLE001 — некорректные символы и т.п.
        return None


def barcode_value(batch) -> str:
    """Что печатаем на штрихкоде: номер партии (стабилен и читаем человеком)."""
    return str(getattr(batch, "batch_no", "") or "")
