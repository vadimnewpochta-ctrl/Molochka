"""Общие зависимости и помощники для маршрутов."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import Depends, HTTPException, Query, Request, Response
from sqlalchemy import Column, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import get_db
from app.schemas.common import Page

Db = Annotated[AsyncSession, Depends(get_db)]

Limit = Annotated[int, Query(ge=1, le=1000, description="Размер страницы")]
Offset = Annotated[int, Query(ge=0, description="Смещение страницы")]


def page(total: int, items: list[Any]) -> Page:
    """Обёртка результата списка в единый формат {total, items}."""
    return Page(total=total, items=items)


async def paginate(session: AsyncSession, stmt, limit: int, offset: int, order_by=None) -> tuple[int, list]:
    """Выполняет запрос с постраничной выдачей: (общее число строк, строки страницы)."""
    total = int(await session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0)
    if order_by is not None:
        stmt = stmt.order_by(*order_by)
    rows = list((await session.scalars(stmt.offset(offset).limit(limit))).all())
    return total, rows


def date_from(value: date | None, column: Column):
    """Условие «дата (время) не раньше value» — начало суток по местному времени."""
    if value is None:
        return None
    return column >= datetime.combine(value, datetime.min.time()).replace(tzinfo=settings.tz)


def date_to(value: date | None, column: Column):
    """Условие «дата (время) не позже value» — строгого меньше начала следующих суток."""
    if value is None:
        return None
    return column < datetime.combine(value + timedelta(days=1), datetime.min.time()).replace(tzinfo=settings.tz)


def apply_filters(stmt, *conditions):
    """Добавляет только те условия, которые заданы (не None)."""
    for cond in conditions:
        if cond is not None:
            stmt = stmt.where(cond)
    return stmt


def idempotency_key(request: Request) -> str | None:
    """Значение заголовка Idempotency-Key (обрезается до 200 символов)."""
    raw = request.headers.get("Idempotency-Key")
    return raw.strip()[:200] if raw and raw.strip() else None


_TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e", "ж": "zh", "з": "z",
    "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r",
    "с": "s", "т": "t", "у": "u", "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
}


def ascii_filename(filename: str) -> str:
    """ASCII-вариант имени файла: кириллица транслитерируется (HTTP-заголовки — latin-1)."""
    result = []
    for char in filename:
        low = char.lower()
        if low in _TRANSLIT:
            mapped = _TRANSLIT[low]
            result.append(mapped.capitalize() if char.isupper() and mapped else mapped)
        elif char.isascii() and (char.isalnum() or char in "-_. "):
            result.append(char)
        else:
            result.append("_")
    return "".join(result) or "file"


def export_response(content: bytes, media_type: str, filename: str) -> Response:
    """Ответ-вложение (Excel/PDF/CSV/XML) с корректным именем файла для кириллицы."""
    quoted = quote(filename)
    ascii_name = ascii_filename(filename)
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quoted}"},
    )


def require_int(value: str | None, name: str) -> int | None:
    """Превращает строковый параметр в целое или выбрасывает 422."""
    if value is None or value == "":
        return None
    try:
        return int(value)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"Параметр '{name}' должен быть целым числом") from exc
