"""Маршруты отчётности: реестр приёмок, качество, взаиморасчёты, сводка, акты, прослеживаемость, ветконтроль."""
from __future__ import annotations

from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import JSONResponse

from app.routers.deps import Db, export_response
from app.reports.queries import BUILDERS, REPORT_TITLES, VET_COLUMNS, build_report, vet_rows
from app.reports.render import render_csv, render_excel, render_pdf, render_xml, report_json
from app.schemas.misc import ReportFilters
from app.security import require_permission

router = APIRouter(prefix="/api/reports", tags=["Отчёты"])

Reader = Annotated[object, Depends(require_permission("reports:read"))]


@router.get("", summary="Список доступных отчётов")
async def list_reports(user: Reader):
    """Возвращает перечень отчётов с поддерживаемыми форматами выгрузки."""
    return [
        {"key": key, "title": REPORT_TITLES[key], "formats": ["json", "excel", "pdf"]}
        for key in BUILDERS
    ]


@router.get("/{key}", summary="Отчёт по ключу (JSON/Excel/PDF)")
async def get_report(
    db: Db,
    user: Reader,
    key: str,
    format: str = Query(default="json", pattern=r"^(json|excel|pdf)$"),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    supplier_id: int | None = Query(default=None),
    grade: str | None = Query(default=None),
    region: str | None = Query(default=None),
    period: str | None = Query(default=None, description="YYYY-MM"),
):
    """Выполняет отчёт по ключу и отдаёт в выбранном формате. Неизвестный ключ → 404."""
    filters = ReportFilters(date_from=date_from, date_to=date_to, supplier_id=supplier_id, grade=grade, region=region, period=period)
    try:
        data = await build_report(db, key, filters)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Отчёт '{key}' не найден")
    if format == "json":
        return report_json(data)
    if format == "excel":
        return export_response(render_excel(data), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                               f"{key}_{date.today().isoformat()}.xlsx")
    return export_response(render_pdf(data), "application/pdf", f"{key}_{date.today().isoformat()}.pdf")


@router.get("/vet/export", response_class=Response, summary="Экспорт для ветеринарного контроля (CSV/XML/JSON)")
async def vet_export(
    db: Db,
    user: Reader,
    format: str = Query(default="csv", pattern=r"^(csv|xml|json)$"),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    supplier_id: int | None = Query(default=None),
    grade: str | None = Query(default=None),
    region: str | None = Query(default=None),
):
    """Выгрузка данных партий для ветеринарного контроля в CSV/XML/JSON."""
    filters = ReportFilters(date_from=date_from, date_to=date_to, supplier_id=supplier_id, grade=grade, region=region)
    rows = await vet_rows(db, filters)
    if format == "json":
        return JSONResponse(content={"items": rows})
    if format == "xml":
        return export_response(render_xml("vet_batches", "batch", VET_COLUMNS, rows), "application/xml",
                               f"vet_{date.today().isoformat()}.xml")
    return export_response(render_csv(VET_COLUMNS, rows), "text/csv; charset=utf-8", f"vet_{date.today().isoformat()}.csv")