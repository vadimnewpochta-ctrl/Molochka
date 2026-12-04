"""Маршруты партий сырья: регистрация, вес, качество, сорт, QR, лабораторный журнал, черновики."""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from app.audit import client_ip
from app.config import settings
from app.integrations.base import api_replay, create_log, find_by_key
from app.models import BatchDraft, QualityIndicator, RawBatch, Supplier, User
from app.models.enums import BatchStatus, IntegrationDirection, IntegrationSystem
from app.reports.qr import payload_json, qr_payload, qr_png, qr_svg
from app.routers.deps import Db, Limit, Offset, apply_filters, date_from, date_to, idempotency_key, page, paginate
from app.schemas.batches import (
    BatchCreate,
    BatchOut,
    BatchUpdate,
    BatchWeightsImport,
    GradeCorrectionIn,
    QualityIndicatorOut,
    QualityIn,
    QualityResultOut,
    QUALITY_FIELDS,
)
from app.schemas.common import Message, OrmModel, Page, to_jsonable
from app.security import require_permission
from app.services import batches as svc
from app.services import calculation as calc
from app.services.quality import determine_grade

router = APIRouter(prefix="/api/batches", tags=["Партии сырья"])
lab_router = APIRouter(prefix="/api/lab", tags=["Лаборатория"])
drafts_router = APIRouter(prefix="/api/drafts", tags=["Черновики"], include_in_schema=False)

Reader = Annotated[object, Depends(require_permission("batches:read"))]
Writer = Annotated[User, Depends(require_permission("batches:write"))]
LabUser = Annotated[User, Depends(require_permission("batches:lab"))]
GradeUser = Annotated[User, Depends(require_permission("batches:grade"))]

OPERATION_CREATE = "batch.create"


# ---------- Схемы ответов ----------
class LabJournalRow(OrmModel):
    """Строка лабораторного журнала: одно измерение по партии."""

    id: int
    batch_id: int
    batch_no: str
    supplier_name: str
    name: str
    value: float | None
    text_value: str | None
    unit: str | None
    recorded_at: datetime
    source: str
    recorded_by: int | None


class RecalcOut(OrmModel):
    message: str
    batch: BatchOut
    acceptance_id: int | None


class DraftIn(BaseModel):
    payload: dict[str, Any] = Field(description="Содержимое черновика (форма быстрого ввода)")


class DraftOut(OrmModel):
    draft_key: str
    payload: dict[str, Any]
    updated_at: datetime


# ---------- Помощники ----------
def _quality_result(batch: RawBatch, verdict: dict[str, Any], result: dict[str, Any]) -> QualityResultOut:
    """Собирает ответ по качеству/сорту в формате ТЗ (числа, не строки)."""
    returned = batch.status == BatchStatus.returned
    return QualityResultOut(
        batch_id=batch.id,
        grade=batch.grade,
        grade_manual=batch.grade_manual,
        grade_reason=verdict.get("reason", ""),
        missing=list(verdict.get("missing") or []),
        violations=list(verdict.get("violations") or []),
        checks=dict(verdict.get("checks") or {}),
        status=batch.status,
        credited_weight_kg=None if returned else result["credited_weight_kg"],
        fat_kg=None if returned else result["fat_kg"],
        protein_kg=None if returned else result["protein_kg"],
        price_per_kg=None if returned else result["price_per_kg"],
        surcharges=None if returned else result["surcharges"],
        total_amount=None if returned else result["total_amount"],
        acceptance_id=batch.acceptance.id if batch.acceptance else None,
        qr_url=f"/api/batches/{batch.id}/qr.svg",
    )


# ---------- Список и карточка партии ----------
@router.get("", response_model=Page[BatchOut], summary="Список партий")
async def list_batches(
    db: Db,
    user: Reader,
    supplier_id: int | None = Query(default=None),
    status_: BatchStatus | None = Query(default=None, alias="status"),
    grade: str | None = Query(default=None),
    date_from_: date | None = Query(default=None, alias="date_from"),
    date_to_: date | None = Query(default=None, alias="date_to"),
    q: str | None = Query(default=None, max_length=100, description="Поиск: номер партии, машина, водитель"),
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[BatchOut]:
    """Постраничный список партий с фильтрами (даты — по местному времени)."""
    stmt = select(RawBatch)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(RawBatch.batch_no.ilike(like), RawBatch.machine_number.ilike(like), RawBatch.driver_name.ilike(like)))
    stmt = apply_filters(
        stmt,
        RawBatch.supplier_id == supplier_id if supplier_id is not None else None,
        RawBatch.status == status_.value if status_ is not None else None,
        RawBatch.grade == grade if grade else None,
        date_from(date_from_, RawBatch.arrival_datetime),
        date_to(date_to_, RawBatch.arrival_datetime),
    )
    total, rows = await paginate(db, stmt, limit, offset, (RawBatch.arrival_datetime.desc(), RawBatch.id.desc()))
    return page(total, [BatchOut.model_validate(r) for r in rows])


@router.post("", status_code=status.HTTP_201_CREATED, response_model=BatchOut, summary="Регистрация партии (карточка прибытия)")
async def create_batch(
    request: Request,
    db: Db,
    user: Writer,
    data: BatchCreate,
):
    """Регистрирует партию. Заголовок Idempotency-Key защищает от повторной регистрации при сбоях сети."""
    key = idempotency_key(request)
    if key:
        existing = await find_by_key(db, key)
        if existing is not None:
            stored = await api_replay(db, OPERATION_CREATE, key)
            if stored:
                return JSONResponse(status_code=200, content=stored, headers={"Idempotent-Replayed": "true"})
            raise HTTPException(status_code=409, detail="Ключ идемпотентности уже использован для другой операции")
    batch = await svc.create_batch(db, data, user, client_ip(request))
    out = BatchOut.model_validate(batch).model_dump(mode="json")
    if key:
        entry = await create_log(
            db,
            system=IntegrationSystem.api.value,
            direction=IntegrationDirection.inbound.value,
            operation=OPERATION_CREATE,
            request_payload=data.model_dump(mode="json"),
            entity_type="raw_batches",
            entity_id=batch.id,
            idempotency_key=key,
        )
        entry.status = "success"
        entry.status_code = 201
        entry.response_payload = to_jsonable(out)
        entry.processed_at = datetime.now(timezone.utc)
    return JSONResponse(status_code=201, content=out)


@router.post("/import-weights", summary="Импорт весов со счётчиков (JSON)")
async def import_weights(request: Request, db: Db, user: Writer, data: BatchWeightsImport):
    """Пакетная загрузка фактических весов: сопоставление по номеру машины с открытой партией."""
    results = await svc.import_weights(db, data, user, client_ip(request))
    return {"received": len(data.weights), "results": results}


@router.get("/{batch_id}", response_model=BatchOut, summary="Карточка партии")
async def get_batch(db: Db, user: Reader, batch_id: int):
    return BatchOut.model_validate(await svc.get_batch(db, batch_id))


@router.put("/{batch_id}", response_model=BatchOut, summary="Изменение карточки партии")
async def put_batch(request: Request, db: Db, user: Writer, batch_id: int, data: BatchUpdate):
    batch = await svc.get_batch(db, batch_id)
    batch = await svc.update_batch(db, batch, data, user, client_ip(request))
    await db.refresh(batch)
    return BatchOut.model_validate(batch)


# ---------- Качество и сорт ----------
@router.get("/{batch_id}/quality", response_model=QualityResultOut, summary="Качество и расчёт партии")
async def get_quality(db: Db, user: Reader, batch_id: int):
    batch = await svc.get_batch(db, batch_id)
    norms = await svc.get_active_norms(db, batch.norms_id)
    if batch.grade_manual:
        verdict = {"reason": f"Сорт установлен вручную: {batch.grade_override_reason or ''}", "missing": [], "violations": [], "checks": {}}
    else:
        verdict = determine_grade({f: getattr(batch, f) for f in QUALITY_FIELDS}, norms.norms)
    result = calc.calculate(batch, batch.supplier, batch.grade)
    return _quality_result(batch, verdict, result)


@router.post("/{batch_id}/quality", response_model=QualityResultOut, summary="Ввод показателей качества")
async def post_quality(request: Request, db: Db, user: LabUser, batch_id: int, data: QualityIn):
    """Записывает показатели лаборатории, определяет сорт по СТБ 1598-2006 и возвращает расчёт."""
    batch = await svc.get_batch(db, batch_id)
    result = await svc.apply_quality(db, batch, data, user, client_ip(request))
    return QualityResultOut.model_validate(to_jsonable(result))


@router.post("/{batch_id}/grade", response_model=QualityResultOut, summary="Ручная корректировка сорта")
async def post_grade(request: Request, db: Db, user: GradeUser, batch_id: int, data: GradeCorrectionIn):
    batch = await svc.get_batch(db, batch_id)
    result = await svc.set_grade_manual(db, batch, data, user, client_ip(request))
    return QualityResultOut.model_validate(to_jsonable(result))


@router.post("/{batch_id}/recalculate", response_model=RecalcOut, summary="Пересчёт статуса и акта приёмки")
async def recalc_batch(request: Request, db: Db, user: Writer, batch_id: int):
    batch = await svc.get_batch(db, batch_id)
    acceptance = await svc.recalculate(db, batch, user, client_ip(request))
    await db.refresh(batch)
    return RecalcOut(message="Партия пересчитана", batch=BatchOut.model_validate(batch), acceptance_id=acceptance.id if acceptance else None)


# ---------- QR-код ----------
@router.get("/{batch_id}/qr.svg", summary="QR-код партии (SVG)", response_class=Response, responses={200: {"content": {"image/svg+xml": {}}}})
async def qr_svg_endpoint(db: Db, user: Reader, batch_id: int):
    batch = await svc.get_batch(db, batch_id)
    return Response(qr_svg(payload_json(qr_payload(batch, batch.acceptance, settings.base_url))), media_type="image/svg+xml")


@router.get("/{batch_id}/qr.png", summary="QR-код партии (PNG)", response_class=Response, responses={200: {"content": {"image/png": {}}}})
async def qr_png_endpoint(db: Db, user: Reader, batch_id: int):
    batch = await svc.get_batch(db, batch_id)
    return Response(qr_png(payload_json(qr_payload(batch, batch.acceptance, settings.base_url))), media_type="image/png")


@router.get("/{batch_id}/barcode.svg", summary="Штрихкод партии (Code 128)",
            response_class=Response, responses={200: {"content": {"image/svg+xml": {}}}})
async def barcode_svg_endpoint(db: Db, user: Reader, batch_id: int):
    """Штрихкод Code 128 с номером партии — для печати и сканирования на участке."""
    from app.reports.barcode import barcode_svg, barcode_value

    batch = await svc.get_batch(db, batch_id)
    svg = barcode_svg(barcode_value(batch))
    if svg is None:
        raise HTTPException(status_code=503, detail="Генерация штрихкода недоступна")
    return Response(svg, media_type="image/svg+xml")


# ---------- Лабораторный журнал ----------
@lab_router.get("/journal", response_model=Page[LabJournalRow], summary="Журнал лаборатории (все измерения)")
async def lab_journal(
    db: Db,
    user: Reader,
    supplier_id: int | None = Query(default=None),
    batch_id: int | None = Query(default=None),
    name: str | None = Query(default=None, description="Показатель: fat, protein, density, ..."),
    date_from_: date | None = Query(default=None, alias="date_from"),
    date_to_: date | None = Query(default=None, alias="date_to"),
    limit: Limit = 100,
    offset: Offset = 0,
) -> Page[LabJournalRow]:
    """История измерений качества (таблица quality_indicators) с фильтрами."""
    base = (
        select(
            QualityIndicator.id,
            QualityIndicator.batch_id,
            RawBatch.batch_no,
            RawBatch.supplier_id,
            Supplier.name.label("supplier_name"),
            QualityIndicator.name,
            QualityIndicator.value,
            QualityIndicator.text_value,
            QualityIndicator.unit,
            QualityIndicator.recorded_at,
            QualityIndicator.source,
            QualityIndicator.recorded_by,
        )
        .join(RawBatch, RawBatch.id == QualityIndicator.batch_id)
        .join(Supplier, Supplier.id == RawBatch.supplier_id)
    )
    stmt = apply_filters(
        base,
        RawBatch.supplier_id == supplier_id if supplier_id is not None else None,
        QualityIndicator.batch_id == batch_id if batch_id is not None else None,
        QualityIndicator.name == name if name else None,
        date_from(date_from_, QualityIndicator.recorded_at),
        date_to(date_to_, QualityIndicator.recorded_at),
    )
    total = int(await db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
    rows = (await db.execute(stmt.order_by(QualityIndicator.recorded_at.desc(), QualityIndicator.id.desc()).offset(offset).limit(limit))).all()
    items = [
        LabJournalRow(
            id=r.id, batch_id=r.batch_id, batch_no=r.batch_no, supplier_name=r.supplier_name, name=r.name,
            value=float(r.value) if r.value is not None else None, text_value=r.text_value, unit=r.unit,
            recorded_at=r.recorded_at, source=r.source, recorded_by=r.recorded_by,
        )
        for r in rows
    ]
    return page(total, items)


# ---------- Черновики быстрого ввода (синхронизация с IndexedDB) ----------
@drafts_router.get("", response_model=list[DraftOut])
async def list_drafts(db: Db, user: Writer):
    rows = (await db.scalars(select(BatchDraft).where(BatchDraft.user_id == user.id).order_by(BatchDraft.updated_at.desc()))).all()
    return [DraftOut.model_validate(d) for d in rows]


@drafts_router.put("/{draft_key}", response_model=DraftOut)
async def save_draft(db: Db, user: Writer, draft_key: str, data: DraftIn):
    key = draft_key.strip()[:64]
    if not key:
        raise HTTPException(status_code=422, detail="Ключ черновика не задан")
    draft = await db.scalar(select(BatchDraft).where(BatchDraft.user_id == user.id, BatchDraft.draft_key == key))
    if draft is None:
        draft = BatchDraft(user_id=user.id, draft_key=key, payload=data.payload)
        db.add(draft)
    else:
        draft.payload = data.payload
    await db.flush()
    await db.refresh(draft)
    return DraftOut.model_validate(draft)


@drafts_router.delete("/{draft_key}", response_model=Message)
async def delete_draft(db: Db, user: Writer, draft_key: str):
    draft = await db.scalar(select(BatchDraft).where(BatchDraft.user_id == user.id, BatchDraft.draft_key == draft_key[:64]))
    if draft is None:
        raise HTTPException(status_code=404, detail="Черновик не найден")
    await db.delete(draft)
    await db.flush()
    return Message(message="Черновик удалён", id=0)
