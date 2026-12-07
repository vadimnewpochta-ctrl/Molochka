"""Дополнительные страницы: план приёмки, аналитика, резервные копии, 2FA."""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta
from typing import Any

from fastapi import Depends, Form, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import get_db
from app.models import Acceptance, BatchStatus, IntakePlan, RawBatch, Supplier, User
from app.models.enums import UserRole
from app.reference_data import REGIONS
from app.routers.ui import OptionalUser, _back, _client_ip, _ctx, _login_redirect, _page
from app.security import hash_password, verify_password

router = None  # заполняется в main.py через include_router(extra_router)

from fastapi import APIRouter  # noqa: E402

extra_router = APIRouter(prefix="/ui", tags=["Интерфейс: дополнительно"])


def _parse_day(value: str | None) -> date:
    try:
        return date.fromisoformat(value) if value else datetime.now(settings.tz).date()
    except ValueError:
        return datetime.now(settings.tz).date()


# ---------- План приёмки ----------
@extra_router.get("/plan", response_class=HTMLResponse, name="ui_plan")
async def ui_plan(request: Request, db: AsyncSession = Depends(get_db),
                  user: OptionalUser = None, day: str | None = None):
    if user is None:
        return _login_redirect()
    selected = _parse_day(day)
    start = datetime.combine(selected, time.min).replace(tzinfo=settings.tz)
    end = start + timedelta(days=1)

    suppliers = list((await db.scalars(
        select(Supplier).where(Supplier.is_active.is_(True)).order_by(Supplier.name)
    )).all())

    plans = list((await db.scalars(
        select(IntakePlan).where(IntakePlan.plan_date == selected).order_by(desc(IntakePlan.planned_weight_kg))
    )).all())

    # Факт за день по поставщикам
    fact_rows = (await db.execute(
        select(RawBatch.supplier_id, func.coalesce(func.sum(RawBatch.physical_weight_kg), 0))
        .where(RawBatch.arrival_datetime >= start, RawBatch.arrival_datetime < end)
        .group_by(RawBatch.supplier_id)
    )).all()
    fact = {supplier_id: float(weight) for supplier_id, weight in fact_rows}

    plan_rows = []
    for plan in plans:
        done = fact.get(plan.supplier_id, 0.0)
        planned = float(plan.planned_weight_kg)
        plan_rows.append({
            "id": plan.id,
            "supplier": plan.supplier.name if plan.supplier else "—",
            "planned": planned,
            "fact": round(done, 1),
            "pct": round(min(done / planned * 100, 150), 1) if planned else 0,
            "note": plan.note,
        })

    total_planned = sum(r["planned"] for r in plan_rows)
    total_fact = sum(r["fact"] for r in plan_rows)

    # Прогноз на завтра: средний суточный объём по поставщику за последние 7 дней
    week_start = datetime.combine(selected - timedelta(days=6), time.min).replace(tzinfo=settings.tz)
    forecast_rows = (await db.execute(
        select(RawBatch.supplier_id,
               func.coalesce(func.sum(RawBatch.physical_weight_kg), 0),
               func.count(func.distinct(func.date(RawBatch.arrival_datetime))))
        .where(RawBatch.arrival_datetime >= week_start,
               RawBatch.arrival_datetime < start)
        .group_by(RawBatch.supplier_id)
    )).all()
    name_by_id = {s.id: s.name for s in suppliers}
    forecast = []
    for supplier_id, total, days_count in forecast_rows:
        forecast.append({
            "supplier": name_by_id.get(supplier_id, f"№{supplier_id}"),
            "avg": round(float(total) / max(int(days_count or 1), 1), 1),
        })
    forecast.sort(key=lambda item: -item["avg"])
    forecast_total = round(sum(item["avg"] for item in forecast) / 1000, 1)

    ctx = await _ctx(request, db, user, active_page="plan", forecast=forecast[:8],
                     forecast_total=forecast_total, suppliers=suppliers,
                     plan_rows=plan_rows, selected_day=selected.isoformat(),
                     total_planned=round(total_planned, 1), total_fact=round(total_fact, 1),
                     completion=round(total_fact / total_planned * 100, 1) if total_planned else 0,
                     today_text=selected.strftime("%d.%m.%Y"))
    return _page(request, "plan.html", ctx)


@extra_router.post("/plan", name="ui_plan_create")
async def ui_plan_create(request: Request, db: AsyncSession = Depends(get_db),
                         user: OptionalUser = None, plan_date: str = Form(...),
                         supplier_id: int = Form(...), planned_weight_kg: str = Form(...),
                         note: str = Form("")):
    if user is None:
        return _login_redirect()
    from decimal import Decimal

    try:
        planned = Decimal(planned_weight_kg.replace(",", "."))
        if planned <= 0:
            raise ValueError
    except Exception:  # noqa: BLE001
        return _back(f"/ui/plan?day={plan_date}", err="Плановый вес должен быть положительным числом")

    day = _parse_day(plan_date)
    existing = await db.scalar(select(IntakePlan).where(
        IntakePlan.plan_date == day, IntakePlan.supplier_id == supplier_id
    ))
    if existing is not None:
        existing.planned_weight_kg = planned
        existing.note = note.strip() or None
    else:
        db.add(IntakePlan(plan_date=day, supplier_id=supplier_id, planned_weight_kg=planned,
                          note=note.strip() or None, created_by=user.id))
    await db.flush()
    return _back(f"/ui/plan?day={day.isoformat()}", ok="План обновлён")


@extra_router.post("/plan/{plan_id}/delete", name="ui_plan_delete")
async def ui_plan_delete(request: Request, db: AsyncSession = Depends(get_db),
                         user: OptionalUser = None, plan_id: int = 0, plan_date: str = Form("")):
    if user is None:
        return _login_redirect()
    plan = await db.get(IntakePlan, plan_id)
    if plan is None:
        return _back("/ui/plan", err="Строка плана не найдена")
    await db.delete(plan)
    await db.flush()
    return _back(f"/ui/plan?day={plan_date or ''}", ok="Строка плана удалена")


# ---------- Аналитика ----------
@extra_router.get("/analytics", response_class=HTMLResponse, name="ui_analytics")
async def ui_analytics(request: Request, db: AsyncSession = Depends(get_db),
                       user: OptionalUser = None):
    if user is None:
        return _login_redirect()

    today = datetime.now(settings.tz).date()
    months = []
    for i in range(5, -1, -1):
        year = today.year + (today.month - 1 - i) // 12
        month = (today.month - 1 - i) % 12 + 1
        months.append((year, month))

    month_rows = []
    for year, month in months:
        first = date(year, month, 1)
        nxt = date(year + (month == 12), month % 12 + 1, 1)
        start = datetime.combine(first, time.min).replace(tzinfo=settings.tz)
        end = datetime.combine(nxt, time.min).replace(tzinfo=settings.tz)
        weight = float(await db.scalar(
            select(func.coalesce(func.sum(RawBatch.physical_weight_kg), 0)).where(
                RawBatch.arrival_datetime >= start, RawBatch.arrival_datetime < end
            )
        ) or 0)
        count = int(await db.scalar(
            select(func.count()).select_from(RawBatch).where(
                RawBatch.arrival_datetime >= start, RawBatch.arrival_datetime < end
            )
        ) or 0)
        month_rows.append({"label": first.strftime("%m.%Y"), "weight": round(weight, 1), "count": count})
    max_month = max([r["weight"] for r in month_rows] or [1]) or 1
    for row in month_rows:
        row["pct"] = round(row["weight"] / max_month * 100, 1)

    # По поставщикам за 30 дней
    start_30 = datetime.combine(today - timedelta(days=29), time.min).replace(tzinfo=settings.tz)
    supplier_rows = (await db.execute(
        select(
            Supplier.name,
            func.coalesce(func.sum(RawBatch.physical_weight_kg), 0),
            func.coalesce(func.avg(RawBatch.fat_percent), 0),
            func.coalesce(func.avg(RawBatch.protein_percent), 0),
            func.count(),
        )
        .join(RawBatch, RawBatch.supplier_id == Supplier.id)
        .where(RawBatch.arrival_datetime >= start_30)
        .group_by(Supplier.name)
        .order_by(desc(func.sum(RawBatch.physical_weight_kg)))
        .limit(10)
    )).all()
    max_supplier = max([float(row[1]) for row in supplier_rows] or [1]) or 1
    suppliers = [{
        "name": name, "weight": round(float(weight), 1),
        "fat": round(float(fat), 2), "protein": round(float(protein), 2),
        "count": int(count), "pct": round(float(weight) / max_supplier * 100, 1),
    } for name, weight, fat, protein, count in supplier_rows]

    # По районам
    region_rows = (await db.execute(
        select(Supplier.region, func.coalesce(func.sum(RawBatch.physical_weight_kg), 0))
        .join(RawBatch, RawBatch.supplier_id == Supplier.id)
        .where(RawBatch.arrival_datetime >= start_30)
        .group_by(Supplier.region)
    )).all()
    max_region = max([float(row[1]) for row in region_rows] or [1]) or 1
    regions = [{"name": name or "—", "weight": round(float(weight), 1),
                "pct": round(float(weight) / max_region * 100, 1)} for name, weight in region_rows]

    # Рейтинг качества поставщиков за 30 дней
    from datetime import timedelta as _td

    start_30 = datetime.combine(today - _td(days=29), time.min).replace(tzinfo=settings.tz)
    rating_batches = list((await db.scalars(
        select(RawBatch).where(RawBatch.arrival_datetime >= start_30)
    )).all())
    acc: dict[str, dict] = {}
    for b in rating_batches:
        name = b.supplier.name if b.supplier else "—"
        row = acc.setdefault(name, {"fats": [], "total": 0, "extra": 0,
                                    "returned": 0, "dev": [], "weight": 0.0})
        row["total"] += 1
        if b.fat_percent is not None:
            row["fats"].append(float(b.fat_percent))
        if b.grade == "экстра":
            row["extra"] += 1
        if b.status == "returned":
            row["returned"] += 1
        if b.declared_weight_kg and b.physical_weight_kg:
            row["dev"].append(abs(float(b.physical_weight_kg) - float(b.declared_weight_kg)) /
                              max(float(b.declared_weight_kg), 1) * 100)
        row["weight"] += float(b.physical_weight_kg or 0)

    rating = []
    for name, row in acc.items():
        extra_share = row["extra"] / row["total"] * 100 if row["total"] else 0
        return_share = row["returned"] / row["total"] * 100 if row["total"] else 0
        dev = sum(row["dev"]) / len(row["dev"]) if row["dev"] else 0
        fats = row["fats"]
        std = (sum((x - sum(fats) / len(fats)) ** 2 for x in fats) / len(fats)) ** 0.5 if len(fats) > 1 else 0
        score = 100 - return_share * 1.5 - max(0, dev - 1) * 3 - min(std, 1) * 15 + extra_share * 0.4
        rating.append({"name": name, "total": row["total"], "extra": round(extra_share, 1),
                       "returns": round(return_share, 1), "deviation": round(dev, 2),
                       "stability": round(std, 2), "score": round(max(0, min(100, score)), 1),
                       "weight": round(row["weight"] / 1000, 1)})
    rating.sort(key=lambda item: -item["score"])

    ctx = await _ctx(request, db, user, active_page="analytics", month_rows=month_rows,
                     rating=rating, suppliers=suppliers, regions=regions,
                     period_text=f"{months[0][1]:02d}.{months[0][0]} — {months[-1][1]:02d}.{months[-1][0]}")
    return _page(request, "analytics.html", ctx)


# ---------- Резервные копии ----------
@extra_router.get("/backups", response_class=HTMLResponse, name="ui_backups")
async def ui_backups(request: Request, db: AsyncSession = Depends(get_db),
                     user: OptionalUser = None):
    if user is None:
        return _login_redirect()
    from app.services import backups
    from app.services import notify as notify_service

    ctx = await _ctx(request, db, user, active_page="backups",
                     backups=backups.list_backups(), backup_dir=str(backups.BACKUP_DIR),
                     channels=notify_service.is_configured())
    return _page(request, "backups.html", ctx)


@extra_router.post("/backups/create", name="ui_backup_create")
async def ui_backup_create(request: Request, db: AsyncSession = Depends(get_db),
                           user: OptionalUser = None):
    if user is None:
        return _login_redirect()
    from app.services import backups

    ok, message = await backups.create_backup()
    return _back("/ui/backups", ok=message if ok else None, err=None if ok else message)


@extra_router.get("/backups/{name}", name="ui_backup_download")
async def ui_backup_download(name: str, request: Request, user: OptionalUser = None):
    if user is None:
        return _login_redirect()
    from app.services import backups

    path = backups.backup_path(name)
    if path is None:
        return _back("/ui/backups", err="Файл копии не найден")
    return FileResponse(path, media_type="application/octet-stream", filename=path.name)


# ---------- Двухфакторная аутентификация ----------
@extra_router.get("/profile/2fa", response_class=HTMLResponse, name="ui_two_factor")
async def ui_two_factor(request: Request, db: AsyncSession = Depends(get_db),
                        user: OptionalUser = None):
    if user is None:
        return _login_redirect()
    from app.services import totp

    qr_svg = None
    secret = None
    if not user.totp_enabled:
        secret = user.totp_secret or totp.new_secret()
        if user.totp_secret != secret:
            user.totp_secret = secret
            await db.flush()
        uri = totp.provisioning_uri(secret, user.login)
        try:
            import qrcode
            import qrcode.image.svg

            img = qrcode.make(uri, image_factory=qrcode.image.svg.SvgPathImage)
            import io

            buffer = io.BytesIO()
            img.save(buffer)
            qr_svg = buffer.getvalue().decode("utf-8")
        except Exception:  # noqa: BLE001
            qr_svg = None

    ctx = await _ctx(request, db, user, active_page="profile_2fa", secret=secret,
                     qr_svg=qr_svg, otpauth=totp.provisioning_uri(user.totp_secret, user.login)
                     if user.totp_secret else None)
    return _page(request, "two_factor.html", ctx)


@extra_router.post("/profile/2fa/enable", name="ui_two_factor_enable")
async def ui_two_factor_enable(request: Request, db: AsyncSession = Depends(get_db),
                               user: OptionalUser = None, code: str = Form(...)):
    if user is None:
        return _login_redirect()
    from app.services import totp

    if not totp.verify(user.totp_secret, code):
        return _back("/ui/profile/2fa", err="Неверный код. Проверьте время на телефоне и попробуйте снова")
    user.totp_enabled = True
    await db.flush()
    return _back("/ui/profile/2fa", ok="Двухфакторная аутентификация включена")


@extra_router.post("/profile/2fa/disable", name="ui_two_factor_disable")
async def ui_two_factor_disable(request: Request, db: AsyncSession = Depends(get_db),
                                user: OptionalUser = None, password: str = Form(...)):
    if user is None:
        return _login_redirect()
    if not verify_password(user.password_hash, password):
        return _back("/ui/profile/2fa", err="Неверный пароль")
    user.totp_enabled = False
    user.totp_secret = None
    await db.flush()
    return _back("/ui/profile/2fa", ok="Двухфакторная аутентификация отключена")

@extra_router.post("/settings/notify-test", name="ui_notify_test")
async def ui_notify_test(request: Request, user: OptionalUser = None):
    """Тестовое уведомление: проверка настроек Telegram и почты."""
    if user is None:
        return _login_redirect()
    from app.services import notify as notify_service

    result = await notify_service.send_test()
    if result.get("telegram") or result.get("email"):
        channels = ", ".join(name for name, ok in result.items() if ok)
        return _back("/ui/backups", ok=f"Тестовое уведомление отправлено ({channels})")
    return _back("/ui/backups", err="Уведомление не отправлено: каналы не настроены или недоступны")


# ---------- Личные уведомления пользователя ----------
@extra_router.get("/profile/notifications", response_class=HTMLResponse, name="ui_profile_notifications")
async def ui_profile_notifications(request: Request, db: AsyncSession = Depends(get_db),
                                   user: OptionalUser = None):
    if user is None:
        return _login_redirect()
    from app.models import UserNotification
    from app.services.notify import EVENTS, is_configured

    row = await db.scalar(select(UserNotification).where(UserNotification.user_id == user.id))
    channels = is_configured()
    email_ok = bool(row and row.email and channels["email"])
    telegram_ok = bool(row and row.telegram_chat_id and channels["telegram"])
    ctx = await _ctx(request, db, user, active_page="profile_notifications", row=row,
                     events=EVENTS, channels=channels, email_ok=email_ok, telegram_ok=telegram_ok,
                     email=(row.email if row and row.email else ""))
    return _page(request, "profile_notifications.html", ctx)


@extra_router.post("/profile/notifications", name="ui_profile_notifications_save")
async def ui_profile_notifications_save(request: Request, db: AsyncSession = Depends(get_db),
                                        user: OptionalUser = None):
    if user is None:
        return _login_redirect()
    from app.models import UserNotification
    from app.services.notify import EVENTS

    form = await request.form()
    email = str(form.get("email", "")).strip()
    telegram_chat_id = str(form.get("telegram_chat_id", "")).strip() or None
    try:
        digest_minutes = int(str(form.get("digest_minutes", "15")))
    except ValueError:
        digest_minutes = 15
    if digest_minutes not in (0, 15, 60):
        digest_minutes = 15
    if email and ("@" not in email or "." not in email.split("@")[-1]):
        return _back("/ui/profile/notifications", err="Некорректный адрес почты")
    events = {key: (form.get(key) == "on") for key in EVENTS}

    row = await db.scalar(select(UserNotification).where(UserNotification.user_id == user.id))
    if row is None:
        row = UserNotification(user_id=user.id, email=email, events=events,
                               telegram_chat_id=telegram_chat_id,
                               digest_minutes=digest_minutes, is_active=True)
        db.add(row)
    else:
        row.email = email
        row.events = events
        row.telegram_chat_id = telegram_chat_id
        row.digest_minutes = digest_minutes
        row.is_active = bool(email or telegram_chat_id)
    await db.flush()
    if email or telegram_chat_id:
        parts = []
        if email:
            parts.append(email)
        if telegram_chat_id:
            parts.append("Telegram " + telegram_chat_id)
        return _back("/ui/profile/notifications", ok="Настройки сохранены: " + ", ".join(parts))
    return _back("/ui/profile/notifications", ok="Личная почта отключена")


@extra_router.post("/profile/notifications/test", name="ui_profile_notifications_test")
async def ui_profile_notifications_test(request: Request, db: AsyncSession = Depends(get_db),
                                        user: OptionalUser = None):
    if user is None:
        return _login_redirect()
    from app.models import UserNotification
    from app.services import notify as notify_service

    row = await db.scalar(select(UserNotification).where(UserNotification.user_id == user.id))
    if row is None or (not row.email and not row.telegram_chat_id):
        return _back("/ui/profile/notifications",
                     err="Сначала укажите и сохраните почту или Telegram chat_id")

    delivered = []
    failed = []
    if row.email:
        if await notify_service.send_test_email(row.email):
            delivered.append("почта " + row.email)
        else:
            failed.append("почта")
    if row.telegram_chat_id:
        sent, reason = await notify_service.send_test_telegram(row.telegram_chat_id)
        if sent:
            delivered.append("Telegram " + row.telegram_chat_id)
        else:
            failed.append("Telegram: " + reason)

    if delivered:
        return _back("/ui/profile/notifications", ok="Тестовое уведомление отправлено: " + ", ".join(delivered))
    return _back("/ui/profile/notifications",
                 err="Не удалось отправить: " + ", ".join(failed) + ". Проверьте настройки на сервере")


# ---------- Заявки на доступ (администратор) ----------
def _suggest_login(email: str) -> str:
    base = "".join(ch for ch in email.split("@")[0].lower() if ch.isalnum() or ch in "._-")
    return (base or "user")[:32]


def _generate_password(length: int = 12) -> str:
    import secrets
    import string

    alphabet = string.ascii_letters + string.digits
    while True:
        value = "".join(secrets.choice(alphabet) for _ in range(length))
        if any(ch.isdigit() for ch in value) and any(ch.isalpha() for ch in value):
            return value


@extra_router.get("/requests", response_class=HTMLResponse, name="ui_requests")
async def ui_requests(request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None):
    if user is None:
        return _login_redirect()
    from app.models import RegistrationRequest

    rows = list((await db.scalars(
        select(RegistrationRequest).order_by(
            RegistrationRequest.status.desc(), RegistrationRequest.created_at.desc()
        ).limit(200)
    )).all())
    pending = [row for row in rows if row.status == "pending"]
    history = [row for row in rows if row.status != "pending"]
    from app.models.enums import UserRole

    roles = [(role.value, role.value) for role in UserRole if role.value != UserRole.admin.value]
    ctx = await _ctx(request, db, user, active_page="requests", pending=pending,
                     history=history, roles=roles,
                     suggestions={row.id: _suggest_login(row.email) for row in pending})
    return _page(request, "requests.html", ctx)


@extra_router.post("/requests/{request_id}/approve", name="ui_request_approve")
async def ui_request_approve(request: Request, request_id: int, db: AsyncSession = Depends(get_db),
                             user: OptionalUser = None, login: str = Form(""),
                             password: str = Form(""), role: str = Form("receiver"),
                             comment: str = Form("")):
    if user is None:
        return _login_redirect()
    import uuid
    from datetime import timezone as _tz

    from app.audit import write_audit
    from app.models import RegistrationRequest, User, UserNotification
    from app.models.enums import UserRole
    from app.reports.render import render_document_pdf
    from app.security import hash_password
    from app.services import notify as notify_service

    row = await db.get(RegistrationRequest, request_id)
    if row is None or row.status != "pending":
        return _back("/ui/requests", err="Заявка не найдена или уже обработана")

    login_value = (login.strip() or _suggest_login(row.email)).lower()
    if await db.scalar(select(User).where(User.login == login_value)) is not None:
        return _back("/ui/requests", err=f"Логин «{login_value}» уже занят — укажите другой")

    role_value = role if role in {item.value for item in UserRole if item.value != UserRole.admin.value} \
        else UserRole.receiver.value
    password_value = password.strip() or _generate_password()
    if len(password_value) < 8:
        return _back("/ui/requests", err="Пароль должен быть не короче 8 символов")

    account = User(
        login=login_value, password_hash=hash_password(password_value),
        full_name=row.full_name, role=role_value, is_active=True,
    )
    db.add(account)
    await db.flush()

    row.status = "approved"
    row.processed_at = datetime.now(_tz.utc)
    row.processed_by = user.id
    row.user_id = account.id
    row.admin_comment = comment.strip() or None
    db.add(UserNotification(
        user_id=account.id, email=row.email,
        events={"discrepancies": True, "returns": True, "integrations": True,
                "stuck": True, "quality": False, "debts": False, "shifts": False},
        is_active=True,
    ))
    await db.flush()

    await write_audit(db, user=user, action="user.request_approved", entity_type="registration_requests",
                      entity_id=row.id, new_value={"login": login_value, "role": role_value,
                                                   "email": row.email}, ip_address=_client_ip(request))

    pdf = None
    try:
        pdf = render_document_pdf(
            "Доступ к системе «Учёт поставок сырья»",
            [f"ФИО: {row.full_name}", f"Должность: {row.position}",
             f"Адрес входа: {request.base_url}ui"],
            [["Логин", login_value], ["Пароль", password_value],
             ["Роль", role_value], ["Почта", row.email]],
            signatures=[],
        )
    except Exception:  # noqa: BLE001
        pdf = None

    text = (f"Вам создан доступ к системе «Учёт поставок сырья».\n"
            f"Логин: {login_value}\nПароль: {password_value}\n"
            f"Адрес: {request.base_url}ui\n"
            "Рекомендуется сменить пароль после первого входа.")
    if pdf:
        sent = await notify_service.send_file_email(
            row.email, "Доступ к системе «Учёт поставок сырья»", text,
            "credentials.pdf", pdf, subtype="pdf",
        )
    else:
        sent = await notify_service.send_email(
            row.email, "Доступ к системе «Учёт поставок сырья»", text)

    if sent:
        return _back("/ui/requests", ok=(
            f"Создан пользователь {login_value} ({role_value}). Данные отправлены на {row.email}"
        ))
    # Письмо не ушло — показываем данные один раз, чтобы админ передал их вручную
    from app.routers.ui import _page

    return _page(request, "credentials_once.html", {
        "login": login_value, "password": password_value, "role": role_value,
        "full_name": row.full_name, "email": row.email,
        "base_url": str(request.base_url).rstrip("/") + "/ui",
    }, status_code=200)


@extra_router.post("/requests/{request_id}/reject", name="ui_request_reject")
async def ui_request_reject(request: Request, request_id: int, db: AsyncSession = Depends(get_db),
                            user: OptionalUser = None, comment: str = Form("")):
    if user is None:
        return _login_redirect()
    from datetime import timezone as _tz

    from app.audit import write_audit
    from app.models import RegistrationRequest
    from app.services import notify as notify_service

    row = await db.get(RegistrationRequest, request_id)
    if row is None or row.status != "pending":
        return _back("/ui/requests", err="Заявка не найдена или уже обработана")
    row.status = "rejected"
    row.processed_at = datetime.now(_tz.utc)
    row.processed_by = user.id
    row.admin_comment = comment.strip() or None
    await db.flush()
    await write_audit(db, user=user, action="user.request_rejected", entity_type="registration_requests",
                      entity_id=row.id, new_value={"email": row.email, "comment": row.admin_comment},
                      ip_address=_client_ip(request))
    try:
        await notify_service.send_email(
            row.email, "Заявка на доступ отклонена",
            "Ваша заявка на доступ к системе «Учёт поставок сырья» отклонена."
            + (f"\nПричина: {row.admin_comment}" if row.admin_comment else ""),
        )
    except Exception:  # noqa: BLE001
        pass
    return _back("/ui/requests", ok="Заявка отклонена")


# ---------- Профиль пользователя ----------
@extra_router.get("/profile", response_class=HTMLResponse, name="ui_profile")
async def ui_profile(request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None):
    """Личный кабинет: данные, пароль, уведомления, 2FA, выход."""
    if user is None:
        return _login_redirect()
    from app.models import UserNotification
    from app.services.notify import is_configured

    notification = await db.scalar(select(UserNotification).where(UserNotification.user_id == user.id))
    ctx = await _ctx(request, db, user, active_page="profile", notification=notification,
                     channels=is_configured())
    return _page(request, "profile.html", ctx)
