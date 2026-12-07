"""Инструменты рабочего места: поиск, табло цеха, смены, состояние системы, импорт, массовые действия."""
from __future__ import annotations

from datetime import datetime, time, timedelta
from decimal import Decimal
from io import BytesIO
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import get_db
from app.models import (
    Acceptance,
    AuditLog,
    BatchStatus,
    DiscrepancyAct,
    IntegrationLog,
    RawBatch,
    Receipt,
    Shift,
    Supplier,
)
from app.routers.deps import export_response
from app.routers.ui import OptionalUser, _back, _client_ip, _ctx, _login_redirect, _page

tools_router = APIRouter(tags=["Рабочее место"])


# ---------------- Глобальный поиск ----------------
@tools_router.get("/api/search", summary="Поиск по партиям, поставщикам и документам")
async def global_search(q: str = Query(min_length=2, max_length=64),
                        db: AsyncSession = Depends(get_db), user: OptionalUser = None):
    if user is None:
        return {"groups": []}
    pattern = f"%{q.strip()}%"
    groups: list[dict[str, Any]] = []

    batches = list((await db.scalars(
        select(RawBatch).where(or_(
            RawBatch.batch_no.ilike(pattern),
            RawBatch.machine_number.ilike(pattern),
        )).order_by(RawBatch.arrival_datetime.desc()).limit(5)
    )).all())
    if batches:
        groups.append({"title": "Партии", "items": [
            {"title": f"Партия {b.batch_no}", "subtitle": f"{b.machine_number} · {b.arrival_datetime:%d.%m %H:%M}",
             "url": f"/ui/batches/{b.id}"} for b in batches
        ]})

    suppliers = list((await db.scalars(
        select(Supplier).where(or_(Supplier.name.ilike(pattern), Supplier.unp.ilike(pattern)))
        .order_by(Supplier.name).limit(4)
    )).all())
    if suppliers:
        groups.append({"title": "Поставщики", "items": [
            {"title": s.name, "subtitle": f"{s.region} · {s.unp or 'без УНП'}",
             "url": f"/ui/suppliers/{s.id}/edit"} for s in suppliers
        ]})

    acceptances = list((await db.scalars(
        select(Acceptance).where(Acceptance.doc_number.ilike(pattern)).limit(4)
    )).all())
    if acceptances:
        groups.append({"title": "Акты приёмки", "items": [
            {"title": a.doc_number, "subtitle": f"партия №{a.batch_id} · {float(a.total_amount):.2f} BYN",
             "url": f"/ui/batches/{a.batch_id}"} for a in acceptances
        ]})

    receipts = list((await db.scalars(
        select(Receipt).where(Receipt.number.ilike(pattern)).limit(4)
    )).all())
    if receipts:
        groups.append({"title": "Квитанции", "items": [
            {"title": r.number, "subtitle": f"{r.receipt_date:%d.%m.%Y} · {float(r.amount):.2f} BYN",
             "url": f"/ui/batches/{r.batch_id}"} for r in receipts
        ]})

    acts = list((await db.scalars(
        select(DiscrepancyAct).where(DiscrepancyAct.act_number.ilike(pattern)).limit(4)
    )).all())
    if acts:
        groups.append({"title": "Расхождения", "items": [
            {"title": a.act_number, "subtitle": a.reason[:60],
             "url": f"/ui/batches/{a.batch_id}"} for a in acts
        ]})

    return {"query": q, "groups": groups}


# ---------------- Табло цеха ----------------
@tools_router.get("/ui/board", response_class=HTMLResponse, name="ui_board")
async def ui_board(request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None):
    if user is None:
        return _login_redirect()
    now = datetime.now(settings.tz)
    batches = list((await db.scalars(
        select(RawBatch).where(RawBatch.status.in_([
            BatchStatus.registered.value, BatchStatus.lab_control.value,
            BatchStatus.accepted.value, BatchStatus.accepted_with_discrepancy.value,
        ])).order_by(RawBatch.arrival_datetime).limit(60)
    )).all())

    columns: dict[str, list[dict[str, Any]]] = {"registered": [], "lab_control": [], "accepted": []}
    for batch in batches:
        arrival = batch.arrival_datetime.astimezone(settings.tz)
        wait = max(0, int((now - arrival).total_seconds() // 60))
        status = batch.status
        key = "accepted" if status in (BatchStatus.accepted.value, BatchStatus.accepted_with_discrepancy.value) else status
        columns.setdefault(key, []).append({
            "id": batch.id,
            "batch_no": batch.batch_no,
            "supplier": batch.supplier.name if batch.supplier else "—",
            "machine": batch.machine_number,
            "arrival": arrival.strftime("%H:%M"),
            "wait": wait,
            "grade": batch.grade,
            "warn": wait >= 60,
            "alert": wait >= 120,
        })

    ctx = await _ctx(request, db, user, active_page="board", columns=columns,
                     board_time=now.strftime("%H:%M:%S"), board_date=now.strftime("%d.%m.%Y"))
    return _page(request, "board.html", ctx)


# ---------------- Смены ----------------
def _shift_bounds(shift: Shift) -> tuple[datetime, datetime]:
    start = shift.opened_at
    end = shift.closed_at or datetime.now(settings.tz)
    return start, end


async def _shift_summary(db: AsyncSession, shift: Shift) -> dict[str, Any]:
    start, end = _shift_bounds(shift)
    batches = list((await db.scalars(
        select(RawBatch).where(RawBatch.arrival_datetime >= start, RawBatch.arrival_datetime <= end)
    )).all())
    weight = sum(float(b.physical_weight_kg or 0) for b in batches)
    fats = [float(b.fat_percent) for b in batches if b.fat_percent is not None]
    extra = sum(1 for b in batches if b.grade == "экстра")
    acts = int(await db.scalar(
        select(func.count()).select_from(DiscrepancyAct).where(
            DiscrepancyAct.created_at >= start, DiscrepancyAct.created_at <= end)
    ) or 0)
    accepted = sum(1 for b in batches if b.status in (BatchStatus.accepted.value,
                                                      BatchStatus.accepted_with_discrepancy.value))
    return {
        "count": len(batches), "weight": round(weight, 1), "accepted": accepted,
        "discrepancies": acts, "extra": extra,
        "avg_fat": round(sum(fats) / len(fats), 2) if fats else None,
        "started": start, "finished": end,
    }


@tools_router.get("/ui/shift", response_class=HTMLResponse, name="ui_shift")
async def ui_shift(request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None):
    if user is None:
        return _login_redirect()
    current = await db.scalar(select(Shift).where(Shift.is_open.is_(True)).order_by(Shift.id.desc()))
    history = list((await db.scalars(
        select(Shift).order_by(Shift.id.desc()).limit(12)
    )).all())
    summaries = {}
    if current is not None:
        summaries[current.id] = await _shift_summary(db, current)
    ctx = await _ctx(request, db, user, active_page="shift", current=current,
                     history=history, summaries=summaries, now=datetime.now(settings.tz))
    return _page(request, "shift.html", ctx)


@tools_router.post("/ui/shift/open", name="ui_shift_open")
async def ui_shift_open(request: Request, db: AsyncSession = Depends(get_db),
                        user: OptionalUser = None, note: str = Form("")):
    if user is None:
        return _login_redirect()
    exists = await db.scalar(select(Shift).where(Shift.is_open.is_(True)))
    if exists is not None:
        return _back("/ui/shift", err="Смена уже открыта")
    db.add(Shift(opened_at=datetime.now(settings.tz), opened_by=user.id, note=note.strip() or None))
    await db.flush()
    return _back("/ui/shift", ok="Смена открыта")


@tools_router.post("/ui/shift/close", name="ui_shift_close")
async def ui_shift_close(request: Request, db: AsyncSession = Depends(get_db),
                         user: OptionalUser = None, note: str = Form("")):
    if user is None:
        return _login_redirect()
    shift = await db.scalar(select(Shift).where(Shift.is_open.is_(True)).order_by(Shift.id.desc()))
    if shift is None:
        return _back("/ui/shift", err="Открытой смены нет")
    shift.closed_at = datetime.now(settings.tz)
    shift.closed_by = user.id
    shift.is_open = False
    if note.strip():
        shift.note = (shift.note + " | " if shift.note else "") + note.strip()
    await db.flush()

    summary = await _shift_summary(db, shift)
    from app.services import notify as notify_service

    text_lines = [
        f"Партий: {summary['count']} (принято {summary['accepted']})",
        f"Поступило: {summary['weight'] / 1000:.1f} т",
        f"«Экстра»: {summary['extra']}",
        f"Расхождений: {summary['discrepancies']}",
    ]
    if summary["avg_fat"]:
        text_lines.append(f"Средний жир: {summary['avg_fat']} %")
    from app.reports.render import render_document_pdf

    try:
        pdf = render_document_pdf(
            "Сводка смены",
            [f"Открыта: {shift.opened_at:%d.%m.%Y %H:%M}", f"Закрыта: {(shift.closed_at or datetime.now(settings.tz)):%d.%m.%Y %H:%M}"],
            [["Показатель", "Значение"]] + [[line.split(": ")[0], line.split(": ", 1)[1]] for line in text_lines],
            signatures=["Приёмщик ____________________", "Начальник производства ____________________"],
        )
    except Exception:  # noqa: BLE001
        pdf = None
    await notify_service.shift_closed("\n".join(text_lines), pdf)
    return _back("/ui/shift", ok=f"Смена закрыта: {summary['count']} партий, {summary['weight'] / 1000:.1f} т")


@tools_router.get("/ui/shift/registry.pdf", name="ui_shift_registry")
async def ui_shift_registry(request: Request, db: AsyncSession = Depends(get_db),
                            user: OptionalUser = None):
    if user is None:
        return _login_redirect()
    from app.reports.render import render_document_pdf

    shift = await db.scalar(select(Shift).where(Shift.is_open.is_(True)).order_by(Shift.id.desc()))
    if shift is not None:
        start, end = _shift_bounds(shift)
        title = f"Реестр приёмки за смену от {start:%d.%m.%Y %H:%M}"
    else:
        today = datetime.now(settings.tz).date()
        start = datetime.combine(today, time.min).replace(tzinfo=settings.tz)
        end = start + timedelta(days=1)
        title = f"Реестр приёмки за {today:%d.%m.%Y}"

    batches = list((await db.scalars(
        select(RawBatch).where(RawBatch.arrival_datetime >= start, RawBatch.arrival_datetime <= end)
        .order_by(RawBatch.arrival_datetime)
    )).all())
    rows = [["№", "Партия", "Поставщик", "Машина", "Время", "Физ. вес", "Зачёт", "Сорт"]]
    for index, b in enumerate(batches, start=1):
        rows.append([
            str(index), b.batch_no, (b.supplier.name if b.supplier else "—"), b.machine_number,
            b.arrival_datetime.astimezone(settings.tz).strftime("%H:%M"),
            f"{float(b.physical_weight_kg or 0):.0f}", f"{float(b.credited_weight_kg or 0):.0f}",
            b.grade or "—",
        ])
    total = sum(float(b.physical_weight_kg or 0) for b in batches)
    pdf = render_document_pdf(title, [f"Всего партий: {len(batches)}, вес: {total / 1000:.1f} т"], rows,
                              signatures=["Приёмщик ____________________", "Начальник производства ____________________"])
    return export_response(pdf, "application/pdf", "registry_shift.pdf")


# ---------------- Состояние системы ----------------
@tools_router.get("/ui/system", response_class=HTMLResponse, name="ui_system")
async def ui_system(request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None):
    if user is None:
        return _login_redirect()
    import time as _time
    from pathlib import Path

    from app.services import backups as backup_service

    db_size = int(await db.scalar(text("SELECT pg_database_size(current_database())")) or 0)
    wal_dir = Path(r"C:\Program Files\PostgreSQL\19\data\wal_archive")
    wal_files = list(wal_dir.glob("*")) if wal_dir.exists() else []
    wal_size = sum(f.stat().st_size for f in wal_files if f.is_file())

    pending = int(await db.scalar(
        select(func.count()).select_from(IntegrationLog).where(IntegrationLog.status == "pending")) or 0)
    failed = int(await db.scalar(
        select(func.count()).select_from(IntegrationLog).where(IntegrationLog.status == "failed")) or 0)
    audit_count = int(await db.scalar(select(func.count()).select_from(AuditLog)) or 0)

    started = datetime.now(settings.tz) - timedelta(seconds=int(_time.monotonic()))
    ctx = await _ctx(request, db, user, active_page="system",
                     db_size_mb=round(db_size / 1024 / 1024, 1),
                     wal_files=len(wal_files), wal_size_mb=round(wal_size / 1024 / 1024, 1),
                     backups=backup_service.list_backups(5), pending=pending, failed=failed,
                     audit_count=audit_count, version="1.0.0",
                     retention_audit=settings.audit_retention_days,
                     retention_integration=settings.integration_retention_days,
                     uptime_started=started.strftime("%d.%m.%Y %H:%M"))
    return _page(request, "system.html", ctx)


@tools_router.post("/ui/system/cleanup", name="ui_system_cleanup")
async def ui_system_cleanup(request: Request, db: AsyncSession = Depends(get_db),
                            user: OptionalUser = None, days: int = Form(180)):
    if user is None:
        return _login_redirect()
    days = max(30, min(days, 3650))
    from app.audit import write_audit

    # Журнал аудита защищён триггером append-only: на время обслуживания отключаем его контролируемо
    await db.execute(text("ALTER TABLE audit_log DISABLE TRIGGER trg_audit_log_append_only"))
    deleted_audit = (await db.execute(
        text("DELETE FROM audit_log WHERE created_at < now() - make_interval(days => :d)"), {"d": days}
    )).rowcount or 0
    await db.execute(text("ALTER TABLE audit_log ENABLE TRIGGER trg_audit_log_append_only"))
    deleted_log = (await db.execute(
        text("DELETE FROM integration_log WHERE created_at < now() - make_interval(days => :d)"), {"d": days}
    )).rowcount or 0
    await write_audit(db, user=user, action="system.cleanup", entity_type="system",
                      new_value={"days": days, "audit_deleted": deleted_audit,
                                 "integration_deleted": deleted_log}, ip_address=_client_ip(request))
    return _back("/ui/system", ok=f"Очистка выполнена: аудит — {deleted_audit}, интеграции — {deleted_log}")


# ---------------- Импорт из Excel ----------------
@tools_router.get("/ui/import", response_class=HTMLResponse, name="ui_import")
async def ui_import(request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None):
    if user is None:
        return _login_redirect()
    suppliers = list((await db.scalars(select(Supplier).order_by(Supplier.name).limit(200))).all())
    ctx = await _ctx(request, db, user, active_page="import", suppliers=suppliers)
    return _page(request, "import.html", ctx)


@tools_router.post("/ui/import/suppliers", name="ui_import_suppliers")
async def ui_import_suppliers(request: Request, db: AsyncSession = Depends(get_db),
                              user: OptionalUser = None, file: UploadFile = File(...)):
    if user is None:
        return _login_redirect()
    from openpyxl import load_workbook

    content = await file.read()
    try:
        workbook = load_workbook(BytesIO(content), read_only=True, data_only=True)
        sheet = workbook.active
        rows = list(sheet.iter_rows(values_only=True))
    except Exception:  # noqa: BLE001
        return _back("/ui/import", err="Не удалось прочитать файл. Нужен .xlsx")

    if not rows:
        return _back("/ui/import", err="Файл пустой")

    def normalize(value: Any) -> str:
        text = str(value or "").strip().lower().replace("ё", "е")
        for char in ("\n", "\t", ".", ",", "(", ")", "/", "\\", "-", "_", "№", "\"", "'"):
            text = text.replace(char, " ")
        return " ".join(text.split())

    aliases = {
        "name": ("наименование", "наименование организации", "поставщик", "поставщик сырья",
                 "организация", "название", "предприятие", "хозяйство", "сельхозорганизация",
                 "name", "supplier"),
        "unp": ("унп", "unp", "инн", "учетный номер", "учетный номер плательщика", "номер плательщика"),
        "contract": ("договор", "номер договора", "договор номер", "contract", "contract number"),
        "contract_date": ("дата договора", "дата", "contract date"),
        "region": ("район", "регион", "область", "region"),
        "price": ("цена", "цена за кг", "цена byn кг", "цена руб кг", "стоимость", "price"),
        "type": ("тип", "вид", "тип поставщика", "type", "supplier type"),
        "fat": ("жир", "жирность", "базисная жирность", "fat"),
        "protein": ("белок", "базисный белок", "protein"),
    }

    def detect(header_cells: list[Any]) -> dict[str, int]:
        found: dict[str, int] = {}
        for position, cell in enumerate(header_cells):
            title = normalize(cell)
            if not title:
                continue
            for key, names in aliases.items():
                if key not in found and title in names:
                    found[key] = position
        return found

    # Заголовки могут быть не в первой строке (над таблицей бывает название отчёта)
    header_row, index = -1, {}
    for probe in range(min(10, len(rows))):
        candidate = detect(list(rows[probe]))
        if "name" in candidate:
            header_row, index = probe, candidate
            break

    if header_row < 0:
        first = [str(cell) for cell in rows[0] if cell not in (None, "")][:8]
        return _back(
            "/ui/import",
            err=("Не найдена колонка с наименованием поставщика. "
                 "В первой строке: " + (", ".join(first) if first else "пусто") +
                 ". Нужен заголовок «Наименование» или «Поставщик» — скачайте шаблон."),
        )

    def value(*keys: str) -> Optional[str]:
        for key in keys:
            position = index.get(key)
            if position is not None and position < len(rows[header_row]) and position < len(current_row):
                raw = current_row[position]
                if raw not in (None, ""):
                    return str(raw).strip()
        return None

    created, updated, skipped = 0, 0, 0
    skipped_reasons: list[str] = []
    for offset, current_row in enumerate(rows[header_row + 1:], start=header_row + 2):
        if not any(cell not in (None, "") for cell in current_row):
            continue
        name = value("name")
        if not name:
            skipped += 1
            if len(skipped_reasons) < 5:
                skipped_reasons.append(f"строка {offset}: нет наименования")
            continue
        region = value("region") or "Сморгонский"
        unp = value("unp")
        contract = value("contract")
        price = value("price")
        supplier_type = (value("type") or "").lower()
        if supplier_type not in ("farm", "private", "other"):
            supplier_type = "farm"
        price_value = None
        if price:
            try:
                price_value = Decimal(str(price).replace(",", ".").replace(" ", ""))
            except Exception:  # noqa: BLE001
                price_value = None
        fat = value("fat")
        protein = value("protein")
        try:
            base_fat = Decimal(str(fat).replace(",", ".")) if fat else None
            base_protein = Decimal(str(protein).replace(",", ".")) if protein else None
        except Exception:  # noqa: BLE001
            base_fat = base_protein = None

        existing = await db.scalar(select(Supplier).where(Supplier.name == name))
        if existing is None:
            supplier = Supplier(name=name[:255], region=region[:64], unp=unp, contract_number=contract,
                                supplier_type=supplier_type,
                                base_price_per_kg=price_value if price_value is not None else Decimal("0.95"))
            if base_fat is not None:
                supplier.base_fat_percent = base_fat
            if base_protein is not None:
                supplier.base_protein_percent = base_protein
            db.add(supplier)
            created += 1
        else:
            existing.region = region or existing.region
            if unp:
                existing.unp = unp
            if contract:
                existing.contract_number = contract
            if price_value is not None:
                existing.base_price_per_kg = price_value
            if base_fat is not None:
                existing.base_fat_percent = base_fat
            if base_protein is not None:
                existing.base_protein_percent = base_protein
            updated += 1
    await db.flush()

    if created + updated == 0:
        reason = "; ".join(skipped_reasons) or "в файле нет строк с данными"
        return _back("/ui/import", err=f"Не импортировано ни одной строки ({skipped} пропущено): {reason}")

    report = f"Импорт завершён: добавлено {created}, обновлено {updated}, пропущено {skipped}"
    if skipped_reasons:
        report += ". " + "; ".join(skipped_reasons[:3])
    return _back("/ui/import", ok=report)


@tools_router.get("/ui/import/template", name="ui_import_template")
async def ui_import_template(user: OptionalUser = None):
    """Скачать шаблон Excel для импорта поставщиков."""
    if user is None:
        return _login_redirect()
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Поставщики"
    columns = ["Наименование", "УНП", "Договор", "Дата договора", "Район",
               "Тип (farm/private/other)", "Цена, BYN/кг", "Жир, %", "Белок, %"]
    sheet.append(columns)
    for cell in sheet[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="E7F0EC")
    sheet.append(["КФХ «Пример»", "190000000", "Д-12/2026", "01.01.2026", "Сморгонский",
                  "farm", "0,95", "3,5", "3,0"])
    sheet.append(["ОАО «Пример-2»", "190000001", "Д-13/2026", "01.02.2026", "Сморгонский",
                  "farm", "1,05", "3,6", "3,1"])
    widths = [28, 14, 16, 16, 18, 24, 14, 10, 10]
    for i, width in enumerate(widths, start=1):
        sheet.column_dimensions[chr(64 + i)].width = width
    stream = BytesIO()
    workbook.save(stream)
    return Response(
        content=stream.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="import_suppliers_template.xlsx"'},
    )


# ---------------- Массовые действия с партиями ----------------
@tools_router.post("/ui/receiving/bulk-action", name="ui_receiving_bulk_action")
async def ui_receiving_bulk_action(request: Request, db: AsyncSession = Depends(get_db),
                                   user: OptionalUser = None, action: str = Form(...),
                                   batch_ids: list[int] = Form(default=[])):
    if user is None:
        return _login_redirect()
    if not batch_ids:
        return _back("/ui/receiving", err="Не выбрана ни одна партия")

    if action == "labels":
        ids = ",".join(str(i) for i in batch_ids)
        return RedirectResponse(f"/ui/labels?ids={ids}", status_code=303)

    batches = list((await db.scalars(select(RawBatch).where(RawBatch.id.in_(batch_ids)))).all())
    ok, errors = 0, []
    if action == "send_1c":
        from app.integrations.one_c import send_batch_to_1c

        for batch in batches:
            try:
                await send_batch_to_1c(db, batch, user=user, ip=_client_ip(request))
                ok += 1
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{batch.batch_no}: {getattr(exc, 'detail', exc)}")
    elif action == "send_warehouse":
        from app.integrations.warehouse import send_to_warehouse

        for batch in batches:
            try:
                await send_to_warehouse(db, batch, user=user, ip=_client_ip(request))
                ok += 1
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{batch.batch_no}: {getattr(exc, 'detail', exc)}")
    else:
        return _back("/ui/receiving", err="Неизвестное действие")

    message = f"Выполнено: {ok} из {len(batches)}"
    if errors:
        return _back("/ui/receiving", err=message + ". " + "; ".join(errors[:3]))
    return _back("/ui/receiving", ok=message)


@tools_router.get("/ui/labels", response_class=HTMLResponse, name="ui_batches_labels")
async def ui_batches_labels(request: Request, db: AsyncSession = Depends(get_db),
                            user: OptionalUser = None, ids: str = ""):
    if user is None:
        return _login_redirect()
    try:
        batch_ids = [int(part) for part in ids.split(",") if part.strip().isdigit()]
    except ValueError:
        batch_ids = []
    batches = list((await db.scalars(select(RawBatch).where(RawBatch.id.in_(batch_ids)))).all()) if batch_ids else []
    ctx = await _ctx(request, db, user, active_page="receiving", batches=batches,
                     printed_at=datetime.now(settings.tz).strftime("%d.%m.%Y %H:%M"))
    return _page(request, "labels_batch.html", ctx)


# ---------------- Метрики процесса ----------------
@tools_router.get("/ui/metrics", response_class=HTMLResponse, name="ui_metrics")
async def ui_metrics(request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None):
    """Сколько времени машина идёт от прибытия до акта и где теряется время."""
    if user is None:
        return _login_redirect()
    from app.models import QualityIndicator

    days = 14
    since = datetime.now(settings.tz) - timedelta(days=days)
    batches = list((await db.scalars(
        select(RawBatch).where(RawBatch.arrival_datetime >= since)
        .order_by(RawBatch.arrival_datetime)
    )).all())

    quality_at = {}
    for batch_id, created in (await db.execute(
        select(QualityIndicator.batch_id, func.min(QualityIndicator.created_at))
        .where(QualityIndicator.created_at >= since).group_by(QualityIndicator.batch_id)
    )).all():
        quality_at[batch_id] = created

    acceptance_at = {}
    for batch_id, confirmed in (await db.execute(
        select(Acceptance.batch_id, Acceptance.confirmed_at)
        .where(Acceptance.confirmed_at.isnot(None), Acceptance.acceptance_date >= since)
    )).all():
        acceptance_at[batch_id] = confirmed

    rows = []
    for batch in batches:
        arrival = batch.arrival_datetime.astimezone(settings.tz)
        lab_done = quality_at.get(batch.id)
        act_done = acceptance_at.get(batch.id)
        lab_wait = int((lab_done - batch.arrival_datetime).total_seconds() // 60) if lab_done else None
        paperwork = int((act_done - lab_done).total_seconds() // 60) if (act_done and lab_done) else None
        total = int((act_done - batch.arrival_datetime).total_seconds() // 60) if act_done else None
        rows.append({
            "id": batch.id, "batch_no": batch.batch_no, "machine": batch.machine_number,
            "arrival": arrival.strftime("%d.%m %H:%M"), "lab_wait": lab_wait,
            "paperwork": paperwork, "total": total, "status": batch.status,
        })

    done = [r for r in rows if r["total"] is not None]
    def avg(values):
        values = [v for v in values if v is not None]
        return round(sum(values) / len(values), 1) if values else None
    def p90(values):
        values = sorted(v for v in values if v is not None)
        return values[int(len(values) * 0.9)] if values else None

    lab_avg = avg([r["lab_wait"] for r in rows])
    paper_avg = avg([r["paperwork"] for r in rows])
    total_avg = avg([r["total"] for r in done])
    bottleneck = "лаборатория" if (lab_avg or 0) > (paper_avg or 0) else "оформление"

    by_day: dict[str, list[int]] = {}
    for row in done:
        key = row["arrival"][:5]
        by_day.setdefault(key, []).append(row["total"])
    chart = [{"label": key, "avg": round(sum(values) / len(values), 1),
              "pct": min(100, round(sum(values) / len(values) / 120 * 100))}
             for key, values in sorted(by_day.items())]

    ctx = await _ctx(request, db, user, active_page="metrics", rows=rows[-60:], done=len(done),
                     lab_avg=lab_avg, paper_avg=paper_avg, total_avg=total_avg,
                     total_p90=p90([r["total"] for r in done]), bottleneck=bottleneck,
                     chart=chart, days=days)
    return _page(request, "metrics.html", ctx)


# ---------------- Сессии и журнал входов ----------------
@tools_router.get("/ui/sessions", response_class=HTMLResponse, name="ui_sessions")
async def ui_sessions(request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None):
    if user is None:
        return _login_redirect()
    from app.models import LoginEvent, UserSession

    now = datetime.now(settings.tz)
    sessions = list((await db.scalars(
        select(UserSession).where(UserSession.revoked_at.is_(None), UserSession.expires_at > now)
        .order_by(UserSession.created_at.desc()).limit(50)
    )).all())
    events = list((await db.scalars(
        select(LoginEvent).order_by(LoginEvent.created_at.desc()).limit(60)
    )).all())
    users = {u.id: u for u in (await db.scalars(select(__import__("app.models", fromlist=["User"]).User))).all()}
    ctx = await _ctx(request, db, user, active_page="sessions", sessions=sessions, events=events,
                     users=users, current_jti=(request.cookies.get("milk_session") or ""))
    return _page(request, "sessions.html", ctx)


@tools_router.post("/ui/sessions/{session_id}/revoke", name="ui_session_revoke")
async def ui_session_revoke(request: Request, db: AsyncSession = Depends(get_db),
                            user: OptionalUser = None, session_id: int = 0):
    if user is None:
        return _login_redirect()
    from datetime import timezone as _tz

    from app.audit import write_audit
    from app.models import UserSession

    row = await db.get(UserSession, session_id)
    if row is None:
        return _back("/ui/sessions", err="Сессия не найдена")
    if row.revoked_at is None:
        row.revoked_at = datetime.now(_tz.utc)
        row.revoked_by = user.id
        await db.flush()
        await write_audit(db, user=user, action="session.revoke", entity_type="user_sessions",
                          entity_id=row.id, new_value={"user_id": row.user_id, "jti": row.jti},
                          ip_address=_client_ip(request))
    return _back("/ui/sessions", ok="Сессия завершена")


# ---------------- Пакет документов за смену ----------------
@tools_router.get("/ui/shift/package.pdf", name="ui_shift_package")
async def ui_shift_package(request: Request, db: AsyncSession = Depends(get_db),
                           user: OptionalUser = None):
    if user is None:
        return _login_redirect()
    from app.reports.render import render_document_pdf

    shift = await db.scalar(select(Shift).where(Shift.is_open.is_(True)).order_by(Shift.id.desc()))
    if shift is not None:
        start, end = _shift_bounds(shift)
    else:
        today = datetime.now(settings.tz).date()
        start = datetime.combine(today, time.min).replace(tzinfo=settings.tz)
        end = datetime.now(settings.tz)

    batches = list((await db.scalars(
        select(RawBatch).where(RawBatch.arrival_datetime >= start, RawBatch.arrival_datetime <= end)
        .order_by(RawBatch.arrival_datetime)
    )).all())
    batch_ids = [b.id for b in batches]
    acceptances = list((await db.scalars(
        select(Acceptance).where(Acceptance.batch_id.in_(batch_ids))
    )).all()) if batch_ids else []
    receipts = list((await db.scalars(
        select(Receipt).where(Receipt.batch_id.in_(batch_ids))
    )).all()) if batch_ids else []

    rows = [["Документ", "Номер", "Партия", "Сумма, BYN", "Статус"]]
    for a in acceptances:
        rows.append(["Акт приёмки", a.doc_number, str(a.batch_id), f"{float(a.total_amount):.2f}",
                     "подтверждён" if a.is_confirmed else "черновик"])
    for r in receipts:
        rows.append(["Квитанция", r.number, str(r.batch_id), f"{float(r.amount):.2f}", "выдана"])

    total_weight = sum(float(b.physical_weight_kg or 0) for b in batches)
    total_amount = sum(float(a.total_amount) for a in acceptances)
    lines = [
        f"Период: {start:%d.%m.%Y %H:%M} — {end:%d.%m.%Y %H:%M}",
        f"Партий: {len(batches)}, вес: {total_weight / 1000:.1f} т",
        f"Документов: актов {len(acceptances)}, квитанций {len(receipts)}",
        f"Сумма по актам: {total_amount:.2f} BYN",
    ]
    pdf = render_document_pdf("Пакет документов за смену", lines, rows,
                              signatures=["Приёмщик ____________________", "Бухгалтер ____________________"])
    return export_response(pdf, "application/pdf", "shift_package.pdf")


# ---------------- Оффлайн-очередь приёмки ----------------
@tools_router.post("/api/offline/batches", summary="Приём партий из оффлайн-очереди")
async def offline_batches(request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None):
    if user is None:
        return {"status": "error", "message": "Требуется вход"}
    from app.schemas.batches import BatchCreate
    from app.services import batches as batch_service

    try:
        payload = await request.json()
    except Exception:  # noqa: BLE001
        return {"status": "error", "message": "Некорректный JSON"}
    items = payload if isinstance(payload, list) else payload.get("items", [])
    created, errors = [], []
    for item in items:
        try:
            data = BatchCreate(**item)
            if data.arrival_datetime.tzinfo is None:
                data.arrival_datetime = data.arrival_datetime.replace(tzinfo=settings.tz)
            batch = await batch_service.create_batch(db, data, user, _client_ip(request))
            created.append(batch.batch_no)
        except Exception as exc:  # noqa: BLE001
            errors.append(str(getattr(exc, "detail", exc)))
    return {"status": "ok", "created": created, "errors": errors}


# ---------------- Месячный пакет документов (ZIP) ----------------
@tools_router.get("/ui/reports/monthly-package.zip", name="ui_monthly_package")
async def ui_monthly_package(request: Request, month: str = "", db: AsyncSession = Depends(get_db),
                             user: OptionalUser = None):
    """Акты, квитанции, реестр и сверка за месяц — одним архивом для бухгалтерии."""
    if user is None:
        return _login_redirect()
    import io as _io
    import zipfile

    from app.models import Receipt, Settlement, Supplier
    from app.reports.render import render_document_pdf

    today = datetime.now(settings.tz).date()
    if month:
        try:
            year, mon = (int(part) for part in month.split("-")[:2])
            start = datetime(year, mon, 1, tzinfo=settings.tz)
        except Exception:  # noqa: BLE001
            return _back("/ui/reports", err="Неверный формат месяца, нужно ГГГГ-ММ")
    else:
        start = datetime(today.year, today.month, 1, tzinfo=settings.tz)
    end = (start.replace(day=28) + timedelta(days=5)).replace(day=1) - timedelta(seconds=1)

    batches = list((await db.scalars(
        select(RawBatch).where(RawBatch.arrival_datetime >= start, RawBatch.arrival_datetime <= end)
        .order_by(RawBatch.arrival_datetime)
    )).all())
    batch_ids = [b.id for b in batches]
    acceptances = list((await db.scalars(
        select(Acceptance).where(Acceptance.batch_id.in_(batch_ids))
    )).all()) if batch_ids else []
    receipts = list((await db.scalars(
        select(Receipt).where(Receipt.batch_id.in_(batch_ids))
    )).all()) if batch_ids else []
    supplier_names = {s.id: s.name for s in (await db.scalars(select(Supplier))).all()}

    period = f"{start:%m.%Y}"
    acts_rows = [["Акт", "Дата", "Поставщик", "Зачётный вес, кг", "Сумма, BYN", "Статус"]]
    for a in acceptances:
        batch = next((b for b in batches if b.id == a.batch_id), None)
        acts_rows.append([
            a.doc_number, a.acceptance_date.strftime("%d.%m.%Y") if a.acceptance_date else "—",
            supplier_names.get(a.supplier_id, "—"),
            f"{float(a.credited_weight_kg or 0):.1f}", f"{float(a.total_amount):.2f}",
            "подтверждён" if a.is_confirmed else "черновик",
        ])
    receipts_rows = [["Квитанция", "Партия", "Сумма, BYN"]]
    for rcp in receipts:
        receipts_rows.append([rcp.number, str(rcp.batch_id), f"{float(rcp.amount):.2f}"])
    registry_rows = [["Партия", "Дата", "Поставщик", "Машина", "Вес, кг", "Сорт"]]
    for b in batches:
        registry_rows.append([
            b.batch_no, b.arrival_datetime.strftime("%d.%m.%Y %H:%M"),
            supplier_names.get(b.supplier_id, "—"), b.machine_number,
            f"{float(b.physical_weight_kg or 0):.1f}", b.grade or "—",
        ])
    reconciliation_rows = [["Поставщик", "Начислено, BYN", "Выплачено, BYN", "Долг, BYN"]]
    charged: dict[int, float] = {}
    for a in acceptances:
        charged[a.supplier_id] = charged.get(a.supplier_id, 0.0) + float(a.total_amount)
    paid_rows = (await db.execute(
        select(Settlement.supplier_id, func.coalesce(func.sum(Settlement.paid_amount), 0))
        .group_by(Settlement.supplier_id)
    )).all()
    paid = {row[0]: float(row[1] or 0) for row in paid_rows}
    for supplier_id, total in charged.items():
        reconciliation_rows.append([
            supplier_names.get(supplier_id, "—"), f"{total:.2f}", f"{paid.get(supplier_id, 0):.2f}",
            f"{total - paid.get(supplier_id, 0):.2f}",
        ])

    documents = {
        "Акты приёмки.pdf": render_document_pdf(f"Акты приёмки за {period}", [f"Актов: {len(acceptances)}"], acts_rows,
                                                 signatures=["Бухгалтер ______________"]),
        "Квитанции.pdf": render_document_pdf(f"Квитанции за {period}", [f"Квитанций: {len(receipts)}"], receipts_rows),
        "Реестр приёмки.pdf": render_document_pdf(f"Реестр приёмки за {period}", [f"Партий: {len(batches)}"], registry_rows),
        "Сверка взаиморасчётов.pdf": render_document_pdf(f"Сверка за {period}", [], reconciliation_rows,
                                                          signatures=["Бухгалтер ______________"]),
    }
    buffer = _io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in documents.items():
            archive.writestr(name, content)
    from fastapi.responses import Response

    filename = f"documents_{start:%Y-%m}.zip"
    return Response(buffer.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


# ---------------- Реестр приёмки в Excel за период ----------------
@tools_router.get("/ui/reports/registry.xlsx", name="ui_registry_excel")
async def ui_registry_excel(request: Request, date_from: str = "", date_to: str = "",
                            db: AsyncSession = Depends(get_db), user: OptionalUser = None):
    if user is None:
        return _login_redirect()
    from openpyxl import Workbook
    from openpyxl.styles import Font

    from app.models import Supplier

    today = datetime.now(settings.tz).date()
    try:
        start = datetime.strptime(date_from, "%Y-%m-%d").replace(tzinfo=settings.tz) if date_from else \
            datetime(today.year, today.month, 1, tzinfo=settings.tz)
        end = datetime.strptime(date_to, "%Y-%m-%d").replace(tzinfo=settings.tz) + timedelta(days=1) \
            if date_to else datetime.now(settings.tz)
    except ValueError:
        return _back("/ui/reports", err="Неверный формат даты, нужно ГГГГ-ММ-ДД")

    batches = list((await db.scalars(
        select(RawBatch).where(RawBatch.arrival_datetime >= start, RawBatch.arrival_datetime < end)
        .order_by(RawBatch.arrival_datetime)
    )).all())
    supplier_names = {s.id: s.name for s in (await db.scalars(select(Supplier))).all()}

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Реестр приёмки"
    headers = ["Партия", "Дата и время", "Поставщик", "Машина", "Вес по ТТН, кг",
               "Фактический вес, кг", "Зачётный вес, кг", "Жир, %", "Сорт", "Статус"]
    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for b in batches:
        sheet.append([
            b.batch_no, b.arrival_datetime.strftime("%d.%m.%Y %H:%M"),
            supplier_names.get(b.supplier_id, "—"), b.machine_number,
            float(b.declared_weight_kg or 0), float(b.physical_weight_kg or 0),
            float(b.credited_weight_kg or 0), float(b.fat_percent or 0), b.grade or "—", b.status,
        ])
    widths = [18, 17, 28, 12, 14, 16, 16, 9, 10, 20]
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[sheet.cell(row=1, column=index).column_letter].width = width

    from io import BytesIO

    buffer = BytesIO()
    workbook.save(buffer)
    return export_response(buffer.getvalue(),
                           "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           f"registry_{start:%Y-%m-%d}_{end:%Y-%m-%d}.xlsx")


# ---------------- Отправка резервной копии на почту ----------------
@tools_router.post("/ui/backups/send-email", name="ui_backup_send_email")
async def ui_backup_send_email(request: Request, db: AsyncSession = Depends(get_db),
                               user: OptionalUser = None):
    if user is None:
        return _login_redirect()
    from app.services.backups import send_backup_email

    ok, message = await send_backup_email()
    return _back("/ui/backups", ok=message if ok else None, err=None if ok else message)


# ---------------- Лента уведомлений для браузера ----------------
@tools_router.get("/api/notifications/poll", name="api_notifications_poll")
async def api_notifications_poll(since: int = 0, db: AsyncSession = Depends(get_db),
                                 user: OptionalUser = None):
    """Новые уведомления пользователя после since (для Notification API)."""
    if user is None:
        return {"items": [], "last": since}
    from app.models import NotificationFeed

    rows = list((await db.scalars(
        select(NotificationFeed)
        .where(NotificationFeed.user_id == user.id, NotificationFeed.id > since)
        .order_by(NotificationFeed.id).limit(30)
    )).all())
    last = rows[-1].id if rows else since
    return {
        "items": [
            {"id": row.id, "subject": row.subject, "body": row.body or "",
             "event": row.event, "created_at": row.created_at.isoformat()}
            for row in rows
        ],
        "last": last,
    }


# ---------------- Журнал действий пользователей ----------------
@tools_router.get("/ui/activity", response_class=HTMLResponse, name="ui_activity")
async def ui_activity(request: Request, user_id: int = 0, action: str = "",
                      db: AsyncSession = Depends(get_db), user: OptionalUser = None):
    """Человекочитаемый журнал: кто, что и когда делал."""
    if user is None:
        return _login_redirect()
    from app.models import AuditLog, User

    query = select(AuditLog).order_by(AuditLog.created_at.desc()).limit(300)
    if user_id:
        query = query.where(AuditLog.user_id == user_id)
    if action:
        query = query.where(AuditLog.action.like(f"%{action}%"))
    rows = list((await db.scalars(query)).all())
    users = {u.id: u for u in (await db.scalars(select(User))).all()}

    labels = {
        "batch.created": "создал партию",
        "batch.quality": "внёс качество",
        "batch.grade_changed": "изменил сорт",
        "batch.returned": "вернул партию",
        "acceptance.created": "создал акт",
        "acceptance.confirmed": "подтвердил акт",
        "receipt.created": "оформил квитанцию",
        "discrepancy.created": "оформил расхождение",
        "discrepancy.resolved": "закрыл расхождение",
        "settlement.created": "внёс платёж",
        "user.created": "создал пользователя",
        "user.updated": "изменил пользователя",
        "user.request_approved": "одобрил заявку",
        "user.request_rejected": "отклонил заявку",
        "role.permissions_updated": "изменил права роли",
        "session.revoke": "завершил сессию",
        "auth.password_reset": "сбросил пароль",
        "user.password_changed": "сменил свой пароль",
        "integration.manual_send": "отправил документ в 1С",
    }
    ctx = await _ctx(request, db, user, active_page="activity", rows=rows, users=users,
                     labels=labels, filter_user=user_id, filter_action=action)
    return _page(request, "activity.html", ctx)
