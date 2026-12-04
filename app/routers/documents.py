"""Маршруты актов приёмки, квитанций и актов расхождений."""
from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from openpyxl import Workbook
from openpyxl.styles import Font, Alignment

from app.audit import client_ip
from app.models import User
from app.reports.render import register_pdf_fonts, render_document_pdf, render_excel
from app.routers.deps import Db, Limit, Offset, date_from, date_to, export_response, page, paginate
from app.schemas.batches import AcceptanceAdjustIn, AcceptanceConfirmIn, AcceptanceOut, DiscrepancyCreate, DiscrepancyOut, DiscrepancyUpdate, ReceiptOut
from app.schemas.common import Message, Page
from app.security import require_permission
from app.services import documents as svc

router = APIRouter(prefix="/api", tags=["Документы"])

Reader = Annotated[object, Depends(require_permission("acceptances:read"))]
Writer = Annotated[User, Depends(require_permission("acceptances:write"))]
DiscReader = Annotated[object, Depends(require_permission("discrepancies:read"))]
DiscWriter = Annotated[User, Depends(require_permission("discrepancies:write"))]
ReceiptReader = Annotated[object, Depends(require_permission("receipts:read"))]


# ---------- Акты приёмки ----------
@router.get("/acceptances", response_model=Page[AcceptanceOut], summary="Список актов приёмки")
async def list_acceptances(
    db: Db,
    user: Reader,
    supplier_id: int | None = Query(default=None),
    batch_id: int | None = Query(default=None),
    date_from_: date | None = Query(default=None, alias="date_from"),
    date_to_: date | None = Query(default=None, alias="date_to"),
    is_confirmed: bool | None = Query(default=None),
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[AcceptanceOut]:
    total, rows = await svc.find_acceptances(
        db, supplier_id=supplier_id, batch_id=batch_id, date_from=date_from_, date_to=date_to_,
        is_confirmed=is_confirmed, limit=limit, offset=offset,
    )
    return page(total, [AcceptanceOut.model_validate(r) for r in rows])


@router.post("/acceptances", response_model=AcceptanceOut, status_code=201, summary="Создать акт приёмки по партии")
async def create_acceptance(request: Request, db: Db, user: Writer, batch_id: int = Query(...)):
    """Принудительное создание/пересчёт акта приёмки для заданной партии."""
    from app.services.batches import get_batch, recalculate
    batch = await get_batch(db, batch_id)
    acceptance = await recalculate(db, batch, user, client_ip(request))
    if acceptance is None:
        raise HTTPException(status_code=409, detail="Акт приёмки не может быть создан: партия не принята")
    return AcceptanceOut.model_validate(acceptance)


@router.get("/acceptances/{acceptance_id}", response_model=AcceptanceOut, summary="Акт приёмки")
async def get_acceptance(db: Db, user: Reader, acceptance_id: int):
    return AcceptanceOut.model_validate(await svc.get_acceptance(db, acceptance_id))


@router.post("/acceptances/{acceptance_id}/adjust", response_model=AcceptanceOut, summary="Ручная корректировка суммы")
async def adjust_acceptance(request: Request, db: Db, user: Writer, acceptance_id: int, data: AcceptanceAdjustIn):
    acceptance = await svc.get_acceptance(db, acceptance_id)
    acceptance = await svc.adjust_acceptance(db, acceptance, data, user, client_ip(request))
    return AcceptanceOut.model_validate(acceptance)


@router.post("/acceptances/{acceptance_id}/confirm", response_model=AcceptanceOut, summary="Подтверждение акта")
async def confirm_acceptance(request: Request, db: Db, user: Writer, acceptance_id: int, data: AcceptanceConfirmIn):
    acceptance = await svc.get_acceptance(db, acceptance_id)
    acceptance = await svc.confirm_acceptance(db, acceptance, data, user, client_ip(request))
    return AcceptanceOut.model_validate(acceptance)


@router.get("/acceptances/{acceptance_id}/pdf", response_class=Response, summary="Акт приёмки (PDF)",
            responses={200: {"content": {"application/pdf": {}}}})
async def acceptance_pdf(db: Db, user: Reader, acceptance_id: int):
    acceptance = await svc.get_acceptance(db, acceptance_id)
    register_pdf_fonts()
    details = acceptance.calculation_details or {}
    base_fat = (details.get("base_fat_percent") if isinstance(details, dict) else None) or "—"
    surcharges = acceptance.surcharges or {}
    lines = [
        f"Документ: {acceptance.doc_number}",
        f"Дата: {acceptance.acceptance_date.strftime('%d.%m.%Y %H:%M')}",
        f"Поставщик: {acceptance.supplier.name if acceptance.supplier else '—'}",
        f"Партия: {acceptance.batch.batch_no if acceptance.batch else acceptance.batch_id}",
        f"Сорт: {acceptance.grade or '—'}",
        f"Базисная жирность: {base_fat} %",
        f"Физический вес: {acceptance.physical_weight_kg} кг",
        f"Зачётный вес: {acceptance.credited_weight_kg} кг",
        f"Жир-кг: {acceptance.fat_kg}   Белок-кг: {acceptance.protein_kg}",
        f"Цена за 1 кг: {acceptance.price_per_kg} BYN",
        f"Базовая сумма: {acceptance.base_amount} BYN",
        f"Доплата за белок: {surcharges.get('protein', 0)} BYN",
        f"Доплата за охлаждение: {surcharges.get('cooling', 0)} BYN",
        f"Доплата за доставку: {surcharges.get('delivery', 0)} BYN",
        f"Доплата за сбор от населения: {surcharges.get('population', 0)} BYN",
        f"Ручная корректировка: {acceptance.manual_adjustment} BYN"
        + (f" (причина: {acceptance.manual_adjustment_reason})" if acceptance.manual_adjustment_reason else ""),
        f"ИТОГО К ОПЛАТЕ: {acceptance.total_amount} BYN",
        f"Статус документа: {'подтверждён' if acceptance.is_confirmed else 'черновик'}",
    ]
    pdf = render_document_pdf("Акт приёмки молока-сырья", lines,
                              signatures=["Приёмщик ____________________", "Лаборант ____________________",
                                          "Поставщик ____________________"])
    return export_response(pdf, "application/pdf", f"acceptance_{acceptance.doc_number}.pdf")


# ---------- Акты расхождений ----------
@router.get("/discrepancies", response_model=Page[DiscrepancyOut], summary="Список актов расхождений")
async def list_discrepancies(
    db: Db,
    user: DiscReader,
    status_: str | None = Query(default=None, alias="status"),
    kind: str | None = Query(default=None),
    batch_id: int | None = Query(default=None),
    date_from_: date | None = Query(default=None, alias="date_from"),
    date_to_: date | None = Query(default=None, alias="date_to"),
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[DiscrepancyOut]:
    total, rows = await svc.find_discrepancies(
        db, status=status_, kind=kind, batch_id=batch_id, date_from=date_from_, date_to=date_to_,
        limit=limit, offset=offset,
    )
    return page(total, [DiscrepancyOut.model_validate(r) for r in rows])


@router.post("/discrepancies", response_model=DiscrepancyOut, status_code=201, summary="Создать акт расхождения")
async def create_discrepancy(request: Request, db: Db, user: DiscWriter, data: DiscrepancyCreate):
    act = await svc.create_discrepancy(db, data, user, client_ip(request))
    return DiscrepancyOut.model_validate(act)


@router.get("/discrepancies/{act_id}", response_model=DiscrepancyOut, summary="Акт расхождения")
async def get_discrepancy(db: Db, user: DiscReader, act_id: int):
    return DiscrepancyOut.model_validate(await svc.get_discrepancy(db, act_id))


@router.put("/discrepancies/{act_id}", response_model=DiscrepancyOut, summary="Изменить/закрыть акт расхождения")
async def update_discrepancy(request: Request, db: Db, user: DiscWriter, act_id: int, data: DiscrepancyUpdate):
    act = await svc.get_discrepancy(db, act_id)
    act = await svc.update_discrepancy(db, act, data, user, client_ip(request))
    return DiscrepancyOut.model_validate(act)


@router.post("/discrepancies/{act_id}/resolve", response_model=DiscrepancyOut, summary="Закрыть акт расхождения")
async def resolve_discrepancy(request: Request, db: Db, user: DiscWriter, act_id: int, decision: str | None = None):
    act = await svc.get_discrepancy(db, act_id)
    act = await svc.resolve_discrepancy(db, act, decision, user, client_ip(request))
    return DiscrepancyOut.model_validate(act)


@router.get("/discrepancies/{act_id}/pdf", response_class=Response, summary="Акт расхождения (PDF)",
            responses={200: {"content": {"application/pdf": {}}}})
async def discrepancy_pdf(db: Db, user: DiscReader, act_id: int):
    act = await svc.get_discrepancy(db, act_id)
    register_pdf_fonts()
    lines = [
        f"Акт № {act.act_number}",
        f"Партия: {act.batch.batch_no if act.batch else act.batch_id}",
        f"Вид: {act.kind}",
        f"Причина: {act.reason}",
        f"Заявлено: {act.declared_value or '—'}",
        f"Фактически: {act.actual_value or '—'}",
        f"Решение: {act.decision or '—'}",
        f"Статус: {act.status}",
    ]
    pdf = render_document_pdf("Акт расхождения", lines)
    return export_response(pdf, "application/pdf", f"discrepancy_{act_id}.pdf")


# ---------- Квитанции ----------
@router.get("/receipts", response_model=Page[ReceiptOut], summary="Список квитанций")
async def list_receipts(
    db: Db,
    user: ReceiptReader,
    supplier_id: int | None = Query(default=None),
    batch_id: int | None = Query(default=None),
    date_from_: date | None = Query(default=None, alias="date_from"),
    date_to_: date | None = Query(default=None, alias="date_to"),
    limit: Limit = 50,
    offset: Offset = 0,
) -> Page[ReceiptOut]:
    total, rows = await svc.find_receipts(
        db, supplier_id=supplier_id, batch_id=batch_id, date_from=date_from_, date_to=date_to_,
        limit=limit, offset=offset,
    )
    return page(total, [ReceiptOut.model_validate(r) for r in rows])


@router.get("/receipts/{receipt_id}", response_model=ReceiptOut, summary="Квитанция")
async def get_receipt_json(db: Db, user: ReceiptReader, receipt_id: int):
    return ReceiptOut.model_validate(await svc.get_receipt(db, receipt_id))


@router.get("/receipts/{receipt_id}/pdf", response_class=Response, summary="Квитанция (PDF)",
            responses={200: {"content": {"application/pdf": {}}}})
async def receipt_pdf(db: Db, user: ReceiptReader, receipt_id: int):
    receipt = await svc.get_receipt(db, receipt_id)
    register_pdf_fonts()
    data = svc.receipt_data(receipt)
    lines = [
        f"Квитанция № {data['number']}",
        f"Дата: {data['date']}",
        f"Сумма: {data['amount']} BYN",
        f"Поставщик: {data['supplier']['name']}",
        f"УНП: {data['supplier'].get('unp') or '—'}",
        f"Договор: {data['supplier'].get('contract_number') or '—'}",
        f"Партия: {data['batch'].get('batch_no') or '—'}",
        f"Машина: {data['batch'].get('machine_number') or '—'}",
        f"Сорт: {data['acceptance'].get('grade') or '—'}",
        f"Физический вес: {data['acceptance'].get('physical_weight_kg')} кг",
        f"Зачётный вес: {data['acceptance'].get('credited_weight_kg')} кг",
        f"Жир-кг: {data['acceptance'].get('fat_kg')}   Белок-кг: {data['acceptance'].get('protein_kg')}",
        f"Цена: {data['acceptance'].get('price_per_kg')} BYN/кг",
        f"Базовая сумма: {data['acceptance'].get('base_amount')} BYN",
        f"Итого к оплате: {data['amount']} BYN",
    ]
    pdf = render_document_pdf("Приёмная квитанция", lines,
                              signatures=["Приёмщик ____________________", "Поставщик ____________________"])
    return export_response(pdf, "application/pdf", f"receipt_{data['number']}.pdf")


@router.get("/receipts/{receipt_id}/excel", response_class=Response, summary="Квитанция (Excel)",
            responses={200: {"content": {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {}}}})
async def receipt_excel(db: Db, user: ReceiptReader, receipt_id: int):
    receipt = await svc.get_receipt(db, receipt_id)
    data = svc.receipt_data(receipt)
    wb = Workbook()
    ws = wb.active
    ws.title = "Квитанция"
    ws["A1"] = "Приёмная квитанция"
    ws["A1"].font = Font(bold=True, size=14)
    rows = [
        ("Номер", data["number"]),
        ("Дата", data["date"]),
        ("Сумма, BYN", data["amount"]),
        ("Поставщик", data["supplier"]["name"]),
        ("УНП", data["supplier"].get("unp") or ""),
        ("Договор", data["supplier"].get("contract_number") or ""),
        ("Партия", data["batch"].get("batch_no") or ""),
        ("Машина", data["batch"].get("machine_number") or ""),
        ("Сорт", data["acceptance"].get("grade") or ""),
        ("Физический вес, кг", data["acceptance"].get("physical_weight_kg")),
        ("Зачётный вес, кг", data["acceptance"].get("credited_weight_kg")),
        ("Жир-кг", data["acceptance"].get("fat_kg")),
        ("Белок-кг", data["acceptance"].get("protein_kg")),
        ("Цена, BYN/кг", data["acceptance"].get("price_per_kg")),
        ("Базовая сумма, BYN", data["acceptance"].get("base_amount")),
    ]
    for i, (label, val) in enumerate(rows, start=3):
        ws[f"A{i}"] = label
        ws[f"B{i}"] = val
        ws[f"A{i}"].font = Font(bold=True)
    ws.column_dimensions["A"].width = 28
    ws.column_dimensions["B"].width = 40
    import io
    buf = io.BytesIO()
    wb.save(buf)
    return export_response(buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", f"receipt_{receipt_id}.xlsx")
# ---------- Товарно-транспортная накладная (ТТН) ----------
@router.get("/batches/{batch_id}/ttn.pdf", summary="ТТН по партии (PDF)")
async def ttn_pdf(db: Db, user: Reader, batch_id: int):
    """Печатная форма ТТН: поставщик, машина, вес, качество, подписи."""
    from app.services.batches import get_batch

    batch = await get_batch(db, batch_id)
    supplier = batch.supplier.name if batch.supplier else "—"
    lines = [
        f"ТТН № {batch.batch_no} от {batch.arrival_datetime:%d.%m.%Y %H:%M}",
        f"Поставщик: {supplier}",
        f"Транспорт: {batch.machine_number}, водитель: {batch.driver_name or '—'}",
        f"Вес по документам: {float(batch.declared_weight_kg or 0):.1f} кг",
        f"Вес фактический: {float(batch.physical_weight_kg or 0):.1f} кг",
        f"Зачётный вес: {float(batch.credited_weight_kg or 0):.1f} кг",
        f"Жир: {float(batch.fat_percent or 0):.2f} % · Белок: {float(batch.protein_percent or 0):.2f} %",
        f"Сорт: {batch.grade or '—'} · Температура: {batch.temperature or '—'} °C",
    ]
    table_rows = [
        ["Показатель", "Значение"],
        ["Заявленный вес, кг", f"{float(batch.declared_weight_kg or 0):.1f}"],
        ["Физический вес, кг", f"{float(batch.physical_weight_kg or 0):.1f}"],
        ["Зачётный вес, кг", f"{float(batch.credited_weight_kg or 0):.1f}"],
        ["Жир, %", f"{float(batch.fat_percent or 0):.2f}"],
        ["Белок, %", f"{float(batch.protein_percent or 0):.2f}"],
        ["Сорт", str(batch.grade or "—")],
    ]
    pdf = render_document_pdf("Товарно-транспортная накладная", lines, table_rows,
                              signatures=["Сдал (водитель) ____________________",
                                          "Принял (приёмщик) ____________________"])
    return export_response(pdf, "application/pdf", f"ttn_{batch.batch_no}.pdf")


# ---------- Акт сверки взаиморасчётов ----------
@router.get("/suppliers/{supplier_id}/reconciliation.pdf", summary="Акт сверки с поставщиком (PDF)")
async def reconciliation_pdf(db: Db, user: Reader, supplier_id: int):
    """Акт сверки: начислено, выплачено, задолженность и последние операции."""
    from sqlalchemy import desc, func, select

    from app.models import Acceptance, Settlement, Supplier

    supplier = await db.get(Supplier, supplier_id)
    if supplier is None:
        raise HTTPException(status_code=404, detail="Поставщик не найден")

    accrued = float(await db.scalar(
        select(func.coalesce(func.sum(Acceptance.total_amount), 0)).where(Acceptance.supplier_id == supplier_id)
    ) or 0)
    paid = float(await db.scalar(
        select(func.coalesce(func.sum(Settlement.paid_amount), 0)).where(Settlement.supplier_id == supplier_id)
    ) or 0)
    balance = accrued - paid

    rows = list((await db.scalars(
        select(Settlement).where(Settlement.supplier_id == supplier_id)
        .order_by(desc(Settlement.period)).limit(12)
    )).all())
    table_rows = [["Период", "Начислено", "Выплачено", "Долг"]]
    for row in rows:
        table_rows.append([
            str(row.period),
            f"{float(row.accrued_amount or 0):.2f}",
            f"{float(row.paid_amount or 0):.2f}",
            f"{float(row.debt_amount or 0):.2f}",
        ])

    lines = [
        f"Акт сверки взаиморасчётов с {supplier.name}",
        f"Договор: {supplier.contract_number or '—'} от {supplier.contract_date or '—'}",
        f"Начислено всего: {accrued:.2f} BYN",
        f"Выплачено всего: {paid:.2f} BYN",
        f"Задолженность: {balance:.2f} BYN",
    ]
    pdf = render_document_pdf("Акт сверки взаиморасчётов", lines, table_rows,
                              signatures=["Бухгалтер ____________________", "Поставщик ____________________"])
    return export_response(pdf, "application/pdf", f"reconciliation_{supplier_id}.pdf")
