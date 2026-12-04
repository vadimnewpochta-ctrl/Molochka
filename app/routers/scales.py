"""Дополнительные интеграции: показания весов (электронные счётчики/весовой терминал)."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.security import require_permission

router = APIRouter(prefix="/api/integrations/scales", tags=["Счётчики и весы"])

# Последние показания по машинам (в памяти процесса: терминал присылает их часто)
_LAST: dict[str, dict[str, Any]] = {}


class ScaleReading(BaseModel):
    machine_number: str = Field(min_length=1, max_length=32)
    weight_kg: float = Field(gt=0, le=60000)
    source: str = Field(default="scale", max_length=32)


@router.post("/weight", summary="Приём показания весов от терминала")
async def push_weight(reading: ScaleReading,
                      user: Any = Depends(require_permission("batches:write"))):
    """Весовой терминал или счётчик молока передаёт вес; приложение предлагает его приёмщику."""
    key = reading.machine_number.strip().upper()
    _LAST[key] = {
        "machine_number": key,
        "weight_kg": round(reading.weight_kg, 3),
        "source": reading.source,
        "received_at": datetime.now().isoformat(timespec="seconds"),
    }
    return {"status": "ok", **(_LAST[key])}


@router.get("/weight/last", summary="Последнее показание весов по машине")
async def last_weight(machine_number: str,
                      user: Any = Depends(require_permission("batches:read"))):
    key = machine_number.strip().upper()
    return _LAST.get(key) or {"machine_number": key, "weight_kg": None, "source": None, "received_at": None}


@router.get("/weight/all", summary="Последние показания по всем машинам")
async def all_weights(user: Any = Depends(require_permission("batches:read"))):
    return {"items": sorted(_LAST.values(), key=lambda x: x["received_at"], reverse=True)[:50]}
