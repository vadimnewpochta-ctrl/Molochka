"""Мок-сервис 1С для отладки обмена.

Эмулирует HTTP-сервис подсистемы «Заготовка молока»: принимает JSON-документы
и подтверждает приём GUID-ом. Нужен для проверки интеграции без реальной 1С.

Запуск:
    uvicorn scripts.mock_1c:app --host 127.0.0.1 --port 9100
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import FastAPI, Request

app = FastAPI(title="Мок-сервис 1С «Заготовка молока»", version="1.0")

# Журнал принятых документов (в памяти — только для проверки обмена)
RECEIVED: list[dict] = []


@app.get("/health")
async def health():
    return {"status": "ok", "documents": len(RECEIVED)}


@app.get("/documents")
async def documents():
    """Список принятых документов — для проверки со стороны теста."""
    return {"count": len(RECEIVED), "items": RECEIVED[-20:]}


@app.post("/documents")
async def receive_document(request: Request):
    """Приём документа из нашего приложения: подтверждаем и возвращаем GUID."""
    payload = await request.json()
    guid = str(uuid.uuid4())
    RECEIVED.append({
        "guid": guid,
        "operation": payload.get("operation"),
        "business_key": payload.get("business_key"),
        "idempotency_key": payload.get("idempotency_key"),
        "acceptance_date" : None,
        "received_at": datetime.now(timezone.utc).isoformat(),
    })
    return {
        "status": "ok",
        "guid": guid,
        "operation": payload.get("operation"),
        "message": "Документ принят подсистемой «Заготовка молока»",
    }


@app.post("/documents/error")
async def receive_document_error(request: Request):
    """Эмуляция ошибки внешней системы (для проверки повторов)."""
    from fastapi.responses import JSONResponse

    return JSONResponse(status_code=500, content={"status": "error", "message": "Внутренняя ошибка 1С"})

# ---------- Весовые счётчики (эмуляция) ----------
@app.get("/counters")
async def counters(date: str | None = None):
    """Показания весов за смену: используется адаптером COUNTERS_URL."""
    now = datetime.now(timezone.utc)
    items = [
        {"machine_number": "Е001АА", "weight_kg": 5120.0, "measured_at": now.isoformat(), "counter_id": "CNT-1"},
        {"machine_number": "Е002АА", "weight_kg": 4875.5, "measured_at": now.isoformat(), "counter_id": "CNT-2"},
        {"machine_number": "Е003АА", "weight_kg": 6020.0, "measured_at": now.isoformat(), "counter_id": "CNT-3"},
    ]
    return {"status": "ok", "date": date, "items": items}


# ---------- Складской контур (эмуляция) ----------
@app.post("/warehouse")
async def warehouse(request: Request):
    """Приём документа поступления на склад: подтверждаем GUID-ом."""
    payload = await request.json()
    guid = str(uuid.uuid4())
    RECEIVED.append({
        "guid": guid,
        "operation": payload.get("operation") or "warehouse.receipt",
        "business_key": payload.get("business_key"),
        "idempotency_key": payload.get("idempotency_key"),
        "received_at": datetime.now(timezone.utc).isoformat(),
        "target": "warehouse",
    })
    return {"status": "ok", "guid": guid, "message": "Документ принят складом"}


# ---------- Лабораторное оборудование (эмуляция) ----------
@app.get("/lab")
async def lab_status():
    return {"status": "ok", "analyzer": "Эмулятор лабораторного анализатора"}


@app.post("/lab")
async def lab_results(request: Request):
    payload = await request.json()
    return {
        "status": "ok",
        "batch_no": payload.get("batch_no"),
        "fat_percent": payload.get("fat_percent"),
        "protein_percent": payload.get("protein_percent"),
        "message": "Результаты анализа приняты",
    }
