"""Выгрузка таблиц интерфейса в Excel (партии, акты, расхождения, аудит, план)."""
from __future__ import annotations

from datetime import datetime
from io import BytesIO
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models import Acceptance, AuditLog, DiscrepancyAct, IntakePlan, RawBatch, Supplier, User
from app.routers.deps import export_response
from app.security import require_permission

router = APIRouter(prefix="/api/exports", tags=["Выгрузки"])

Db = Annotated[AsyncSession, Depends(get_db)]
BatchesReader = Annotated[object, Depends(require_permission("batches:read"))]
AccReader = Annotated[object, Depends(require_permission("acceptances:read"))]
DiscReader = Annotated[object, Depends(require_permission("discrepancies:read"))]
AuditReader = Annotated[object, Depends(require_permission("audit:read"))]
PlanReader = Annotated[object, Depends(require_permission("acceptances:read"))]

HEADER_FILL = PatternFill("solid", fgColor="EFF4FF")
HEADER_FONT = Font(bold=True, size=10)


def _xlsx(title: str, headers: list[str], rows: list[list[Any]], widths: list[int] | None = None) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = title[:31]

    ws.append(headers)
    for cell in ws[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(vertical="center", wrap_text=True)

    for row in rows:
        ws.append(row)

    ws.freeze_panes = "A2"
    for index, column in enumerate(ws.columns, start=1):
        length = widths[index - 1] if widths and index - 1 < len(widths) else max(
            (len(str(cell.value)) for cell in column if cell.value is not None), default=10
        )
        ws.column_dimensions[get_column_letter(index)].width = min(max(length + 2, 10), 48)

    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def _dt(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%d.%m.%Y %H:%M")
    return str(value)


@router.get("/batches.xlsx", summary="Партии сырья — Excel")
async def export_batches(db: Db, user: BatchesReader):
    rows = (await db.execute(
        select(RawBatch, Supplier.name).join(Supplier, Supplier.id == RawBatch.supplier_id)
        .order_by(desc(RawBatch.arrival_datetime)).limit(5000)
    )).all()
    data = [[
        b.batch_no, name, b.machine_number, _dt(b.arrival_datetime), b.driver_name or "",
        float(b.declared_weight_kg or 0), float(b.physical_weight_kg or 0), float(b.credited_weight_kg or 0),
        float(b.fat_percent or 0), float(b.protein_percent or 0), b.grade or "", b.status,
    ] for b, name in rows]
    content = _xlsx("Партии", [
        "Партия", "Поставщик", "Машина", "Прибытие", "Водитель",
        "Заявлено, кг", "Факт, кг", "Зачёт, кг", "Жир, %", "Белок, %", "Сорт", "Статус",
    ], data)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    return export_response(content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           f"Партии_{stamp}.xlsx")


@router.get("/acceptances.xlsx", summary="Акты приёмки — Excel")
async def export_acceptances(db: Db, user: AccReader):
    rows = (await db.execute(
        select(Acceptance, Supplier.name).join(Supplier, Supplier.id == Acceptance.supplier_id)
        .order_by(desc(Acceptance.acceptance_date)).limit(5000)
    )).all()
    data = [[
        a.doc_number, name, _dt(a.acceptance_date), a.grade or "",
        float(a.physical_weight_kg), float(a.credited_weight_kg), float(a.fat_kg), float(a.protein_kg),
        float(a.total_amount), "да" if a.is_confirmed else "нет",
    ] for a, name in rows]
    content = _xlsx("Акты приёмки", [
        "Документ", "Поставщик", "Дата", "Сорт", "Физ. вес, кг", "Зачёт, кг",
        "Жир, кг", "Белок, кг", "Сумма, BYN", "Подтверждён",
    ], data)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    return export_response(content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           f"Акты_приёмки_{stamp}.xlsx")


@router.get("/discrepancies.xlsx", summary="Акты расхождений — Excel")
async def export_discrepancies(db: Db, user: DiscReader):
    rows = (await db.execute(
        select(DiscrepancyAct, RawBatch.batch_no).join(RawBatch, RawBatch.id == DiscrepancyAct.batch_id)
        .order_by(desc(DiscrepancyAct.created_at)).limit(5000)
    )).all()
    data = [[
        act.act_number, batch_no, "количество" if act.kind == "quantity" else "качество",
        act.declared_value or "", act.actual_value or "", act.reason,
        float(act.penalty_amount or 0), act.decision or "", act.status, _dt(act.created_at),
    ] for act, batch_no in rows]
    content = _xlsx("Расхождения", [
        "Акт", "Партия", "Тип", "По документам", "Фактически", "Причина",
        "Удержание, BYN", "Решение", "Статус", "Создан",
    ], data)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    return export_response(content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           f"Расхождения_{stamp}.xlsx")


@router.get("/audit.xlsx", summary="Журнал аудита — Excel (только администратор)")
async def export_audit(db: Db, user: AuditReader):
    rows = (await db.execute(
        select(AuditLog, User.login).join(User, User.id == AuditLog.user_id, isouter=True)
        .order_by(desc(AuditLog.created_at)).limit(5000)
    )).all()
    data = [[
        log.id, _dt(log.created_at), login or "система", log.action, log.entity_type,
        log.entity_id or "", (log.ip_address or ""), str(log.new_value or "")[:300],
    ] for log, login in rows]
    content = _xlsx("Аудит", [
        "№", "Время", "Пользователь", "Действие", "Объект", "ID", "IP", "Новое значение",
    ], data, widths=[6, 18, 16, 24, 16, 8, 14, 60])
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    return export_response(content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           f"Журнал_аудита_{stamp}.xlsx")


@router.get("/plan.xlsx", summary="План приёмки — Excel")
async def export_plan(db: Db, user: PlanReader):
    rows = (await db.execute(
        select(IntakePlan, Supplier.name).join(Supplier, Supplier.id == IntakePlan.supplier_id)
        .order_by(desc(IntakePlan.plan_date)).limit(2000)
    )).all()
    data = [[plan.plan_date, name, float(plan.planned_weight_kg), plan.note or ""] for plan, name in rows]
    content = _xlsx("План приёмки", ["Дата", "Поставщик", "План, кг", "Примечание"], data)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    return export_response(content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           f"План_приёмки_{stamp}.xlsx")
