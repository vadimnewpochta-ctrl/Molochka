"""Веб-интерфейс: полноценные экраны приёмщика, лаборанта, экономиста, отчётов и администрирования.

Страницы рендерятся на сервере (Jinja2) и работают с теми же сервисами, что и REST API.
Действия выполняются обычными POST-формами с CSRF-токеном и редиректом обратно.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, Query, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import get_db
from app.models import (
    Acceptance,
    AuditLog,
    DiscrepancyAct,
    IntegrationLog,
    QualityNorms,
    RawBatch,
    Receipt,
    Settlement,
    Supplier,
    User,
)
from app.models.enums import (
    DISCREPANCY_KIND_LABELS,
    ROLE_LABELS,
    STATUS_LABELS,
    BatchStatus,
    IntegrationDirection,
    UserRole,
)
from app.reference_data import ALL_PERMISSIONS, PERMISSION_LABELS, REGIONS, ROLE_PERMISSIONS
from app.schemas.batches import AcceptanceAdjustIn, BatchCreate, GradeCorrectionIn, QualityIn
from app.schemas.misc import NormsIn, SettlementCreate
from app.schemas.suppliers import SupplierCreate
from app.schemas.auth import UserCreate
from app.security import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    SESSION_SINCE_COOKIE,
    _client_ip,
    _load_user_by_token,
    check_login_rate_limit,
    create_access_token,
    decode_token,
    has_permission,
    issue_csrf_token,
    register_login_failure,
    register_login_success,
    verify_password,
)
from app.services import batches as bsvc
from app.services import documents as dsvc
from app.services import registry as rsvc

router = APIRouter(prefix="/ui", include_in_schema=False, tags=["Веб-интерфейс"])
templates = Jinja2Templates(directory=str(settings.templates_dir))


# ---------- Фильтры шаблонов ----------
def _money(value: Any) -> str:
    """Сумма в BYN: 2 знака, пробел как разделитель тысяч."""
    try:
        return f"{float(value):,.2f}".replace(",", " ")
    except (TypeError, ValueError):
        return "—"


def _num(value: Any, digits: int = 3) -> str:
    """Вес: до 3 знаков, пробел как разделитель тысяч."""
    if value is None or value == "":
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    text = f"{number:,.{digits}f}".replace(",", " ")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _dt(value: Any) -> str:
    if not value:
        return "—"
    try:
        if isinstance(value, datetime) and value.tzinfo is not None:
            value = value.astimezone(settings.tz)
        return value.strftime("%d.%m.%Y %H:%M")
    except Exception:  # noqa: BLE001
        return str(value)


def _d(value: Any) -> str:
    if not value:
        return "—"
    try:
        return value.strftime("%d.%m.%Y")
    except Exception:  # noqa: BLE001
        return str(value)


def _hm(value: Any) -> str:
    """Время в местной зоне: ЧЧ:ММ."""
    if not value:
        return "—"
    try:
        if isinstance(value, datetime) and value.tzinfo is not None:
            value = value.astimezone(settings.tz)
        return value.strftime("%H:%M")
    except Exception:  # noqa: BLE001
        return str(value)


templates.env.filters["money"] = _money
templates.env.filters["num"] = _num
templates.env.filters["dt"] = _dt
templates.env.filters["d"] = _d
templates.env.filters["hm"] = _hm

OPERATOR_ROLES = {UserRole.admin.value, UserRole.receiver.value, UserRole.lab.value}


# ---------- Контекст и защита ----------
async def _optional_user(request: Request, db: AsyncSession = Depends(get_db)) -> User | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    return await _load_user_by_token(db, token)


OptionalUser = Annotated[Optional[User], Depends(_optional_user)]


def _initials(full_name: str) -> str:
    parts = [p for p in (full_name or "").split() if p]
    return "".join(p[0].upper() for p in parts[:2]) or "?"


async def _counts(db: AsyncSession) -> dict[str, int]:
    """Счётчики для бейджей в боковом меню."""
    open_batches = int(await db.scalar(
        select(func.count()).select_from(RawBatch).where(RawBatch.status == BatchStatus.registered.value)
    ) or 0)
    lab_queue = int(await db.scalar(
        select(func.count()).select_from(RawBatch).where(RawBatch.status == BatchStatus.lab_control.value)
    ) or 0)
    return {"open_batches": open_batches, "lab_queue": lab_queue}


async def _perms(db: AsyncSession, user: User) -> set[str]:
    """Набор прав пользователя (администратор — все права)."""
    from app.models import RolePermission

    if user.role == UserRole.admin.value:
        return set(ALL_PERMISSIONS)
    rows = (await db.scalars(
        select(RolePermission.permission).where(RolePermission.role == user.role)
    )).all()
    return set(rows)


async def _ensure(db: AsyncSession, user: User, permission: str) -> None:
    """Проверка права в обработчике страницы/действия (иначе 403)."""
    if user.role == UserRole.admin.value:
        return
    from app.models import RolePermission

    found = await db.scalar(
        select(RolePermission.permission).where(
            RolePermission.role == user.role,
            RolePermission.permission == permission,
        ).limit(1)
    )
    if found is None:
        raise HTTPException(status_code=403, detail=f"Недостаточно прав: требуется '{permission}'")


def _theme_from_cookie(request: Request) -> str:
    """Тема оформления из cookie (light | dark | hacker)."""
    value = request.cookies.get("milk_theme", "light")
    return value if value in ("light", "dark", "hacker") else "light"


async def _ctx(request: Request, db: AsyncSession, user: User, **extra: Any) -> dict[str, Any]:
    """Базовый контекст шаблона: пользователь, права, меню, флеш-сообщения."""
    # Время входа = момент выпуска сессионного токена (claim iat).
    # Это устойчиво к перезагрузке страницы: токен не перевыпускается при обычных запросах.
    from app.security import decode_token

    session_since: int | None = None
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        payload = decode_token(token) or {}
        issued = payload.get("iat")
        if isinstance(issued, (int, float)):
            session_since = int(issued)
    if session_since is None:
        try:
            session_since = int(request.cookies.get(SESSION_SINCE_COOKIE, ""))
        except (TypeError, ValueError):
            session_since = int(datetime.now(settings.tz).timestamp())

    base: dict[str, Any] = {
        "user": {"full_name": user.full_name, "login": user.login, "role": user.role,
                 "initials": _initials(user.full_name),
                 "totp_enabled": bool(user.totp_enabled)},
        "role_label": ROLE_LABELS.get(user.role, user.role),
        "today": datetime.now(settings.tz).strftime("%d.%m.%Y"),
        "theme": _theme_from_cookie(request),
        "session_since": session_since,
        "session_login_time": datetime.fromtimestamp(session_since, settings.tz).strftime("%H:%M"),
        "csrf_token": request.cookies.get(CSRF_COOKIE, ""),
        "flash_ok": request.query_params.get("ok"),
        "flash_err": request.query_params.get("err"),
        "status_labels": STATUS_LABELS,
        "perms": await _perms(db, user),
    }
    base.update(await _counts(db))
    base.update(extra)
    return base


def _page(request: Request, name: str, ctx: dict[str, Any], status_code: int = 200):
    return templates.TemplateResponse(request, name, ctx, status_code=status_code)


def _login_redirect(msg: str | None = None) -> RedirectResponse:
    url = "/ui/login" + (f"?err={quote(msg)}" if msg else "")
    return RedirectResponse(url, status_code=303)


def _back(path: str, ok: str | None = None, err: str | None = None) -> RedirectResponse:
    params = []
    if ok:
        params.append("ok=" + quote(ok))
    if err:
        params.append("err=" + quote(err))
    return RedirectResponse(path + ("?" + "&".join(params) if params else ""), status_code=303)


def _set_session(response: Response, token: str, minutes: int | None = None,
                 persistent: bool = True) -> None:
    max_age = (minutes or settings.access_token_expire_minutes) * 60
    extra = {"max_age": max_age} if persistent else {}
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="lax", **extra)
    response.set_cookie(CSRF_COOKIE, issue_csrf_token(), httponly=False, samesite="lax", **extra)
    # Момент входа — для индикатора «в сети» и таймера сеанса в шапке
    response.set_cookie(SESSION_SINCE_COOKIE, str(int(datetime.now(settings.tz).timestamp())),
                        httponly=False, samesite="lax", **extra)


async def _issue_session(request: Request, db: AsyncSession, user: "User", remember: bool) -> RedirectResponse:
    """Создаёт запись сессии и выдаёт cookie; используется входом и шагом 2FA."""
    import secrets as _secrets
    from datetime import timedelta as _td, timezone as _tz

    from app.models import LoginEvent, UserSession

    session_minutes = 60 * 24 * 30 if remember else settings.access_token_expire_minutes
    token = create_access_token(user.id, user.role, expires_minutes=session_minutes)
    payload = decode_token(token) or {}
    jti = payload.get("jti") or _secrets.token_hex(8)
    db.add(LoginEvent(login=user.login, user_id=user.id, success=True,
                      ip_address=_client_ip(request),
                      user_agent=(request.headers.get("user-agent") or "")[:255]))
    db.add(UserSession(
        jti=jti, user_id=user.id, ip_address=_client_ip(request),
        user_agent=(request.headers.get("user-agent") or "")[:255],
        expires_at=datetime.now(_tz.utc) + _td(minutes=session_minutes),
    ))
    await db.flush()
    response = RedirectResponse("/ui", status_code=303)
    _set_session(response, token, session_minutes, persistent=remember)
    return response


def _clear_session(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE)
    response.delete_cookie(CSRF_COOKIE)
    response.delete_cookie(SESSION_SINCE_COOKIE)


def _day_bounds(value: date) -> tuple[datetime, datetime]:
    start = datetime.combine(value, datetime.min.time()).replace(tzinfo=settings.tz)
    return start, start + timedelta(days=1)


# ---------- Вход / выход ----------
@router.get("/login", response_class=HTMLResponse, name="ui_login")
async def ui_login_page(request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None):
    if user is not None:
        return RedirectResponse("/ui", status_code=303)
    return _page(request, "login.html", {"error": request.query_params.get("err"),
                                         "theme": _theme_from_cookie(request)})


@router.post("/login", name="ui_login_post")
async def ui_login(
    request: Request,
    db: AsyncSession = Depends(get_db),
    username: str = Form(...),
    password: str = Form(...),
    totp_code: str = Form(""),
    remember: str = Form(""),
):
    ip = _client_ip(request)
    try:
        check_login_rate_limit(ip)
    except Exception:  # noqa: BLE001 — превышен лимит попыток
        return _page(request, "login.html",
                     {"error": "Слишком много попыток входа. Попробуйте через 5 минут.",
                      "last_login": username, "theme": _theme_from_cookie(request)}, status_code=429)

    user = await db.scalar(select(User).where(User.login == username.strip()))
    if user is None or not user.is_active or not verify_password(user.password_hash, password):
        register_login_failure(ip)
        from app.models import LoginEvent

        db.add(LoginEvent(login=username.strip()[:64], user_id=user.id if user else None,
                          success=False, ip_address=ip,
                          user_agent=(request.headers.get("user-agent") or "")[:255]))
        await db.flush()
        return _page(request, "login.html",
                     {"error": "Неверный логин или пароль", "last_login": username,
                      "theme": _theme_from_cookie(request)}, status_code=401)

    # Второй фактор: пароль верный, показываем отдельный шаг с кодом
    if user.totp_enabled:
        from app.services.totp import verify as verify_totp

        if not totp_code.strip():
            pending = create_access_token(user.id, user.role, expires_minutes=5)
            response = _page(request, "login.html",
                             {"last_login": username, "need_totp": True,
                              "theme": _theme_from_cookie(request)})
            response.set_cookie("milk_2fa_pending", pending, max_age=300,
                                httponly=True, samesite="lax")
            return response
        if not verify_totp(user.totp_secret, totp_code):
            register_login_failure(ip)
            return _page(request, "login.html",
                         {"error": "Неверный код. Проверьте время на телефоне",
                          "last_login": username, "need_totp": True,
                          "theme": _theme_from_cookie(request)}, status_code=401)

    register_login_success(ip)
    remember_me = remember.strip().lower() in ("on", "1", "true", "yes")
    return await _issue_session(request, db, user, remember_me)


@router.post("/logout", name="ui_logout")
async def ui_logout(request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None):
    from datetime import timezone as _tz

    from app.models import UserSession

    token = request.cookies.get(SESSION_COOKIE)
    if token:
        payload = decode_token(token) or {}
        jti = payload.get("jti")
        if jti:
            row = await db.scalar(select(UserSession).where(UserSession.jti == jti))
            if row is not None and row.revoked_at is None:
                row.revoked_at = datetime.now(_tz.utc)
                await db.flush()
    response = RedirectResponse("/ui/login", status_code=303)
    _clear_session(response)
    return response


# ---------- Дашборд ----------
@router.get("", response_class=HTMLResponse, name="ui_dashboard")
@router.get("/", response_class=HTMLResponse)
async def ui_dashboard(request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None):
    if user is None:
        return _login_redirect()

    today = datetime.now(settings.tz).date()
    start, end = _day_bounds(today)

    today_stmt = select(RawBatch).where(RawBatch.arrival_datetime >= start, RawBatch.arrival_datetime < end)
    today_batches = list((await db.scalars(today_stmt.order_by(desc(RawBatch.arrival_datetime)))).all())

    total_weight = sum(float(b.physical_weight_kg or 0) for b in today_batches)
    accepted = [b for b in today_batches if b.status in (BatchStatus.accepted.value, BatchStatus.accepted_with_discrepancy.value)]
    fats = [float(b.fat_percent) for b in today_batches if b.fat_percent is not None]
    proteins = [float(b.protein_percent) for b in today_batches if b.protein_percent is not None]

    # Разбивка по сортам (за сегодня)
    grade_counts: dict[str, int] = {}
    for b in today_batches:
        key = b.grade or "не определён"
        grade_counts[key] = grade_counts.get(key, 0) + 1
    grade_rows = [
        {"grade": g, "count": c, "pct": round(c * 100 / len(today_batches), 1) if today_batches else 0}
        for g, c in sorted(grade_counts.items(), key=lambda kv: -kv[1])
    ]

    # Разбивка по статусам
    status_counts: dict[str, int] = {}
    for b in today_batches:
        status_counts[b.status] = status_counts.get(b.status, 0) + 1
    status_rows = [
        {"status": s, "label": STATUS_LABELS.get(s, s), "count": c}
        for s, c in sorted(status_counts.items(), key=lambda kv: -kv[1])
    ]

    # Сумма начислений за сегодня и задолженность
    accrued_today = float(await db.scalar(
        select(func.coalesce(func.sum(Acceptance.total_amount), 0)).where(
            Acceptance.acceptance_date >= start, Acceptance.acceptance_date < end
        )
    ) or 0)
    balances = await bsvc.supplier_balances(db)
    debt_total = sum(float(r["debt_amount"] or 0) for r in balances)

    recent = list((await db.scalars(
        select(RawBatch).order_by(desc(RawBatch.arrival_datetime)).limit(10)
    )).all())

    # ---- Динамика за 14 дней и топ поставщиков (для графиков на дашборде) ----
    days = [today - timedelta(days=offset) for offset in range(13, -1, -1)]
    window_start = datetime.combine(days[0], datetime.min.time()).replace(tzinfo=settings.tz)
    window_batches = list((await db.scalars(
        select(RawBatch).where(RawBatch.arrival_datetime >= window_start)
    )).all())

    per_day = {day: 0.0 for day in days}
    per_supplier: dict[str, float] = {}
    for batch in window_batches:
        day = batch.arrival_datetime.astimezone(settings.tz).date()
        weight = float(batch.physical_weight_kg or 0)
        if day in per_day:
            per_day[day] += weight
        name = batch.supplier.name if batch.supplier else "—"
        per_supplier[name] = per_supplier.get(name, 0.0) + weight

    max_day = max(per_day.values() or [1]) or 1
    chart_days = [
        {"label": day.strftime("%d.%m"), "tonnes": round(per_day[day] / 1000, 2),
         "pct": round(per_day[day] / max_day * 100, 1)}
        for day in days
    ]
    top_suppliers = sorted(per_supplier.items(), key=lambda kv: -kv[1])[:5]
    max_sup = top_suppliers[0][1] if top_suppliers else 1
    supplier_rows = [
        {"name": name, "tonnes": round(weight / 1000, 2), "pct": round(weight / max_sup * 100, 1)}
        for name, weight in top_suppliers
    ]

    # Сравнение двух последних смен
    from app.models import Shift

    shift_rows = list((await db.scalars(select(Shift).order_by(Shift.id.desc()).limit(2))).all())
    shift_compare = []
    for shift in shift_rows:
        s_start = shift.opened_at
        s_end = shift.closed_at or datetime.now(settings.tz)
        cnt = int(await db.scalar(
            select(func.count()).select_from(RawBatch).where(
                RawBatch.arrival_datetime >= s_start, RawBatch.arrival_datetime <= s_end)
        ) or 0)
        weight = float(await db.scalar(
            select(func.coalesce(func.sum(RawBatch.physical_weight_kg), 0)).where(
                RawBatch.arrival_datetime >= s_start, RawBatch.arrival_datetime <= s_end)
        ) or 0)
        shift_compare.append({
            "title": s_start.astimezone(settings.tz).strftime("%d.%m %H:%M"),
            "count": cnt, "tonnes": round(weight / 1000, 1),
            "open": shift.is_open,
        })

    # Сравнение текущей недели с предыдущей
    now_local = datetime.now(settings.tz)
    this_week_start = (now_local - timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0)
    prev_week_start = this_week_start - timedelta(days=7)

    async def _week_stats(start, end):
        total_batches = int(await db.scalar(
            select(func.count()).select_from(RawBatch)
            .where(RawBatch.arrival_datetime >= start, RawBatch.arrival_datetime < end)
        ) or 0)
        weight = float(await db.scalar(
            select(func.coalesce(func.sum(RawBatch.physical_weight_kg), 0))
            .where(RawBatch.arrival_datetime >= start, RawBatch.arrival_datetime < end)
        ) or 0)
        extra = int(await db.scalar(
            select(func.count()).select_from(RawBatch)
            .where(RawBatch.arrival_datetime >= start, RawBatch.arrival_datetime < end,
                   RawBatch.grade == "экстра")
        ) or 0)
        return {"batches": total_batches, "tonnes": round(weight / 1000, 1),
                "extra": round(extra * 100 / total_batches, 1) if total_batches else 0.0}

    week_current = await _week_stats(this_week_start, now_local + timedelta(days=1))
    week_previous = await _week_stats(prev_week_start, this_week_start)
    week_compare = {
        "current": week_current,
        "previous": week_previous,
        "d_tonnes": round(week_current["tonnes"] - week_previous["tonnes"], 1),
        "d_batches": week_current["batches"] - week_previous["batches"],
        "d_extra": round(week_current["extra"] - week_previous["extra"], 1),
    }

    ctx = await _ctx(
        request, db, user,
        active_page="dashboard",
        today_batches=today_batches,
        today_count=len(today_batches),
        total_weight=round(total_weight, 1),
        accepted_count=len(accepted),
        avg_fat=round(sum(fats) / len(fats), 2) if fats else None,
        avg_protein=round(sum(proteins) / len(proteins), 2) if proteins else None,
        grade_rows=grade_rows,
        status_rows=status_rows,
        accrued_today=round(accrued_today, 2),
        debt_total=round(debt_total, 2),
        recent=recent,
        chart_days=chart_days,
        shift_compare=shift_compare,
        week_compare=week_compare,
        supplier_rows=supplier_rows,
        target_310=310.0,
        completion=round(min(total_weight / 1000 / 310 * 100, 100), 1),
    )
    return _page(request, "dashboard.html", ctx)


# ---------- Приёмка ----------
@router.get("/receiving", response_class=HTMLResponse, name="ui_receiving")
async def ui_receiving(request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None,
                       copy_id: int | None = Query(default=None),
                       day: str | None = Query(default=None)):
    if user is None:
        return _login_redirect()

    selected_day = today = datetime.now(settings.tz).date()
    if day:
        try:
            selected_day = date.fromisoformat(day)
        except ValueError:
            selected_day = today
    start, end = _day_bounds(selected_day)

    batches = list((await db.scalars(
        select(RawBatch)
        .where(RawBatch.arrival_datetime >= start, RawBatch.arrival_datetime < end)
        .order_by(desc(RawBatch.arrival_datetime))
    )).all())
    suppliers = list((await db.scalars(
        select(Supplier).where(Supplier.is_active.is_(True)).order_by(Supplier.name)
    )).all())

    ctx = await _ctx(
        request, db, user,
        active_page="receiving",
        batches=batches,
        suppliers=suppliers,
        selected_day=selected_day.isoformat(),
        selected_day_text=selected_day.strftime("%d.%m.%Y"),
        regions=REGIONS,
        day_total_weight=round(sum(float(b.physical_weight_kg or 0) for b in batches), 1),
        now_local=datetime.now(settings.tz).strftime("%Y-%m-%dT%H:%M"),
    )
    return _page(request, "receiving.html", ctx)


@router.get("/receiving/last", name="ui_receiving_last")
async def ui_receiving_last(db: AsyncSession = Depends(get_db), user: OptionalUser = None):
    """Открывает форму приёмки с последней партией («как вчера»)."""
    if user is None:
        return _login_redirect()
    from app.models import RawBatch

    last = await db.scalar(
        select(RawBatch).order_by(RawBatch.created_at.desc()).limit(1)
    )
    if last is None:
        return RedirectResponse("/ui/receiving", status_code=303)
    return RedirectResponse(f"/ui/receiving?copy={last.id}", status_code=303)


@router.post("/receiving", name="ui_receiving_create")
async def ui_receiving_create(
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: OptionalUser = None,
    supplier_id: int = Form(...),
    machine_number: str = Form(...),
    batch_no: str = Form(""),
    arrival_datetime: str = Form(""),
    declared_weight_kg: str = Form("0"),
    physical_weight_kg: str = Form(""),
    driver_name: str = Form(""),
    is_cooled: str | None = Form(None),
    is_delivered: str | None = Form(None),
    is_population_milk: str | None = Form(None),
    weight_source: str = Form("manual"),
    note: str = Form(""),
):
    if user is None:
        return _login_redirect()

    def _dec(value: str) -> Decimal | None:
        value = (value or "").replace(",", ".").strip()
        if not value:
            return None
        try:
            return Decimal(value)
        except Exception:  # noqa: BLE001
            return None

    arrival = None
    if arrival_datetime:
        try:
            arrival = datetime.fromisoformat(arrival_datetime)
        except ValueError:
            arrival = None
    if arrival is None:
        arrival = datetime.now(settings.tz)

    if not batch_no.strip():
        seq = int(await db.scalar(select(func.count()).select_from(RawBatch)) or 0) + 1
        batch_no = f"{datetime.now(settings.tz).year}-{seq:04d}"

    try:
        data = BatchCreate(
            supplier_id=supplier_id,
            machine_number=machine_number.strip(),
            batch_no=batch_no.strip(),
            arrival_datetime=arrival,
            declared_weight_kg=_dec(declared_weight_kg) or Decimal(0),
            physical_weight_kg=_dec(physical_weight_kg),
            driver_name=driver_name.strip() or None,
            is_cooled=bool(is_cooled),
            is_delivered=bool(is_delivered),
            is_population_milk=bool(is_population_milk),
            weight_source=weight_source or "manual",
            note=note.strip() or None,
        )
        batch = await bsvc.create_batch(db, data, user, _client_ip(request))
    except Exception as exc:  # noqa: BLE001 — показываем причину пользователю
        detail = getattr(exc, "detail", None) or "Не удалось зарегистрировать партию"
        return _back("/ui/receiving", err=str(detail))
    return _back("/ui/receiving", ok=f"Партия {batch.batch_no} зарегистрирована (статус: {STATUS_LABELS.get(batch.status, batch.status)})")


@router.get("/scan", response_class=HTMLResponse, name="ui_scan")
async def ui_scan(request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None):
    """Сканирование партии камерой (QR, Code 128) или ручной ввод номера."""
    if user is None:
        return _login_redirect()
    ctx = await _ctx(request, db, user, active_page="scan")
    return _page(request, "scan.html", ctx)


@router.get("/receiving/bulk", response_class=HTMLResponse, name="ui_receiving_bulk")
async def ui_receiving_bulk(request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None):
    """Массовый ввод: несколько машин в одной таблице."""
    if user is None:
        return _login_redirect()
    suppliers = list((await db.scalars(
        select(Supplier).where(Supplier.is_active.is_(True)).order_by(Supplier.name)
    )).all())
    ctx = await _ctx(request, db, user, active_page="receiving", suppliers=suppliers)
    return _page(request, "receiving_bulk.html", ctx)


@router.post("/receiving/bulk", name="ui_receiving_bulk_create")
async def ui_receiving_bulk_create(
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: OptionalUser = None,
    supplier_id: list[str] = Form(default=[]),
    machine_number: list[str] = Form(default=[]),
    batch_no: list[str] = Form(default=[]),
    declared_weight_kg: list[str] = Form(default=[]),
    physical_weight_kg: list[str] = Form(default=[]),
    is_cooled: list[str] = Form(default=[]),
    is_delivered: list[str] = Form(default=[]),
):
    """Регистрирует сразу несколько партий (табличный режим приёмки)."""
    if user is None:
        return _login_redirect()

    cooled_rows = {int(v) for v in is_cooled if str(v).isdigit()}
    delivered_rows = {int(v) for v in is_delivered if str(v).isdigit()}

    def _dec(value: str | None) -> Decimal | None:
        raw = (value or "").replace(",", ".").strip()
        if not raw:
            return None
        try:
            return Decimal(raw)
        except Exception:  # noqa: BLE001
            return None

    now = datetime.now(settings.tz)
    created, skipped, errors = 0, 0, []
    sequence = int(await db.scalar(select(func.count()).select_from(RawBatch)) or 0)

    for index in range(max(len(machine_number), len(supplier_id))):
        machine = (machine_number[index] if index < len(machine_number) else "").strip()
        sup_raw = (supplier_id[index] if index < len(supplier_id) else "").strip()
        if not machine or not sup_raw:
            skipped += 1
            continue
        try:
            supplier_pk = int(sup_raw)
        except ValueError:
            skipped += 1
            continue
        sequence += 1
        number = (batch_no[index] if index < len(batch_no) else "").strip() or f"{now.year}-{sequence:04d}"
        try:
            data = BatchCreate(
                supplier_id=supplier_pk,
                machine_number=machine,
                batch_no=number,
                arrival_datetime=now,
                declared_weight_kg=_dec(declared_weight_kg[index] if index < len(declared_weight_kg) else None) or Decimal(0),
                physical_weight_kg=_dec(physical_weight_kg[index] if index < len(physical_weight_kg) else None),
                is_cooled=index in cooled_rows,
                is_delivered=index in delivered_rows,
            )
            await bsvc.create_batch(db, data, user, _client_ip(request))
            created += 1
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{machine}: {getattr(exc, 'detail', exc)}")

    message = f"Зарегистрировано партий: {created}"
    if skipped:
        message += f", пустых строк пропущено: {skipped}"
    if errors:
        return _back("/ui/receiving/bulk", err=message + ". Ошибки: " + "; ".join(errors[:3]))
    return _back("/ui/receiving", ok=message)


# ---------- Лаборатория ----------
@router.get("/lab", response_class=HTMLResponse, name="ui_lab")
async def ui_lab(request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None):
    if user is None:
        return _login_redirect()

    queue = list((await db.scalars(
        select(RawBatch)
        .where(RawBatch.status.in_([BatchStatus.registered.value, BatchStatus.lab_control.value]))
        .order_by(RawBatch.arrival_datetime)
        .limit(60)
    )).all())
    recent = list((await db.scalars(
        select(RawBatch).where(RawBatch.quality_recorded_at.is_not(None))
        .order_by(desc(RawBatch.quality_recorded_at)).limit(15)
    )).all())
    norms = await db.scalar(select(QualityNorms).where(QualityNorms.is_active.is_(True)).order_by(desc(QualityNorms.effective_from)))

    ctx = await _ctx(request, db, user, active_page="lab", queue=queue, recent=recent,
                     norms=norms, queue_count=len(queue))
    return _page(request, "lab.html", ctx)


@router.post("/lab/{batch_id}/quality", name="ui_lab_quality")
async def ui_lab_quality(
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: OptionalUser = None,
    batch_id: int = 0,
    fat_percent: str = Form(""),
    protein_percent: str = Form(""),
    density: str = Form(""),
    acidity: str = Form(""),
    temperature: str = Form(""),
    purity_group: str = Form(""),
    somatic_cells: str = Form(""),
    kmafanm: str = Form(""),
    organoleptic: str = Form(""),
):
    if user is None:
        return _login_redirect()

    def _num(value: str):
        value = (value or "").replace(",", ".").strip()
        if not value:
            return None
        try:
            return float(value)
        except ValueError:
            return None

    payload = dict(
        fat_percent=_num(fat_percent),
        protein_percent=_num(protein_percent),
        density=_num(density),
        acidity=_num(acidity),
        temperature=_num(temperature),
        purity_group=int(float(purity_group)) if _num(purity_group) is not None else None,
        somatic_cells=_num(somatic_cells),
        kmafanm=_num(kmafanm),
        organoleptic=(organoleptic or "").strip() or None,
    )
    try:
        batch = await bsvc.get_batch(db, batch_id)
        result = await bsvc.apply_quality(db, batch, QualityIn(**payload), user, _client_ip(request))
    except Exception as exc:  # noqa: BLE001
        detail = getattr(exc, "detail", None) or "Не удалось сохранить показатели качества"
        return _back("/ui/lab", err=str(detail))

    ok = f"Партия {batch.batch_no}: сорт «{result.get('grade') or 'не определён'}», зачётный вес {result.get('credited_weight_kg')} кг"
    return _back("/ui/lab", ok=ok)


@router.post("/lab/{batch_id}/grade", name="ui_lab_grade")
async def ui_lab_grade(
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: OptionalUser = None,
    batch_id: int = 0,
    grade: str = Form(...),
    reason: str = Form(...),
):
    if user is None:
        return _login_redirect()
    try:
        batch = await bsvc.get_batch(db, batch_id)
        await bsvc.set_grade_manual(db, batch, GradeCorrectionIn(grade=grade, reason=reason), user, _client_ip(request))
    except Exception as exc:  # noqa: BLE001
        detail = getattr(exc, "detail", None) or "Не удалось изменить сорт"
        return _back("/ui/lab", err=str(detail))

    # Возврат партии (несортовое) — уведомляем ответственных
    if grade == "несортовое":
        import asyncio

        from app.services import notify as notify_service

        asyncio.create_task(notify_service.batch_returned(
            batch.batch_no, batch.supplier.name if batch.supplier else "—", reason
        ))
    return _back("/ui/lab", ok=f"Сорт партии {batch.batch_no} изменён вручную на «{grade}» (причина зафиксирована в аудите)")


# ---------- Экономист ----------
@router.get("/economics", response_class=HTMLResponse, name="ui_economics")
async def ui_economics(request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None):
    if user is None:
        return _login_redirect()

    total_acc, acceptances = await dsvc.find_acceptances(db, limit=40, offset=0)
    settlements = list((await db.scalars(
        select(Settlement).order_by(desc(Settlement.payment_date), desc(Settlement.id)).limit(30)
    )).all())
    balances = await bsvc.supplier_balances(db)
    receipts = list((await db.scalars(
        select(Receipt).order_by(desc(Receipt.receipt_date), desc(Receipt.id)).limit(30)
    )).all())
    discrepancies = list((await db.scalars(
        select(DiscrepancyAct).order_by(desc(DiscrepancyAct.created_at)).limit(30)
    )).all())

    accrued_total = sum(float(r["accrued_amount"] or 0) for r in balances)
    paid_total = sum(float(r["paid_amount"] or 0) for r in balances)
    debt_total = sum(float(r["debt_amount"] or 0) for r in balances)

    ctx = await _ctx(
        request, db, user, active_page="economics",
        acceptances=acceptances, acceptances_total=total_acc,
        settlements=settlements, receipts=receipts, discrepancies=discrepancies,
        balances=balances,
        accrued_total=round(accrued_total, 2),
        paid_total=round(paid_total, 2),
        debt_total=round(debt_total, 2),
        kind_labels=DISCREPANCY_KIND_LABELS,
    )
    return _page(request, "economics.html", ctx)


@router.post("/economics/acceptances/{acceptance_id}/confirm", name="ui_acceptance_confirm")
async def ui_acceptance_confirm(request: Request, db: AsyncSession = Depends(get_db),
                                user: OptionalUser = None, acceptance_id: int = 0):
    if user is None:
        return _login_redirect()
    from app.schemas.batches import AcceptanceConfirmIn
    try:
        acc = await dsvc.get_acceptance(db, acceptance_id)
        await dsvc.confirm_acceptance(db, acc, AcceptanceConfirmIn(confirmed=True), user, _client_ip(request))
    except Exception as exc:  # noqa: BLE001
        return _back("/ui/economics", err=str(getattr(exc, "detail", exc)))
    return _back("/ui/economics", ok=f"Акт {acc.doc_number} подтверждён")


@router.post("/economics/acceptances/{acceptance_id}/adjust", name="ui_acceptance_adjust")
async def ui_acceptance_adjust(request: Request, db: AsyncSession = Depends(get_db),
                               user: OptionalUser = None, acceptance_id: int = 0,
                               manual_adjustment: str = Form("0"), reason: str = Form(...)):
    if user is None:
        return _login_redirect()
    try:
        amount = Decimal((manual_adjustment or "0").replace(",", ".").strip() or "0")
        acc = await dsvc.get_acceptance(db, acceptance_id)
        await dsvc.adjust_acceptance(db, acc, AcceptanceAdjustIn(manual_adjustment=amount, reason=reason),
                                     user, _client_ip(request))
    except Exception as exc:  # noqa: BLE001
        return _back("/ui/economics", err=str(getattr(exc, "detail", exc)))
    return _back("/ui/economics", ok=f"Сумма акта {acc.doc_number} скорректирована на {manual_adjustment} BYN")


@router.post("/economics/settlements", name="ui_settlement_create")
async def ui_settlement_create(
    request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None,
    supplier_id: int = Form(...), period: str = Form(...), payment_date: str = Form(...),
    doc_number: str = Form(...), accrued_amount: str = Form("0"), paid_amount: str = Form("0"),
    note: str = Form(""),
):
    if user is None:
        return _login_redirect()
    try:
        data = SettlementCreate(
            supplier_id=supplier_id, period=period, payment_date=date.fromisoformat(payment_date),
            doc_number=doc_number,
            accrued_amount=Decimal((accrued_amount or "0").replace(",", ".")),
            paid_amount=Decimal((paid_amount or "0").replace(",", ".")),
            note=note or None,
        )
        await bsvc.settle_upsert(db, data, user, _client_ip(request))
    except Exception as exc:  # noqa: BLE001
        return _back("/ui/economics", err=str(getattr(exc, "detail", exc)))
    return _back("/ui/economics", ok="Запись взаиморасчёта добавлена")


# ---------- Поставщики ----------
@router.get("/suppliers", response_class=HTMLResponse, name="ui_suppliers")
async def ui_suppliers(request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None):
    if user is None:
        return _login_redirect()
    suppliers = list((await db.scalars(select(Supplier).order_by(desc(Supplier.is_active), Supplier.name))).all())
    balances = {r["supplier_id"]: r for r in await bsvc.supplier_balances(db)}
    ctx = await _ctx(request, db, user, active_page="suppliers", suppliers=suppliers,
                     balances=balances, regions=REGIONS)
    return _page(request, "suppliers.html", ctx)


@router.post("/suppliers", name="ui_supplier_create")
async def ui_supplier_create(
    request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None,
    name: str = Form(...), unp: str = Form(""), contract_number: str = Form(""),
    contract_date: str = Form(""), region: str = Form("Сморгонский"),
    supplier_type: str = Form("farm"), base_fat_percent: str = Form("3.4"),
    base_protein_percent: str = Form("3.0"), base_price_per_kg: str = Form("0"),
    phone: str = Form(""), address: str = Form(""),
):
    if user is None:
        return _login_redirect()

    def _dec(value: str, default: str = "0") -> Decimal:
        raw = (value or "").replace(",", ".").strip() or default
        try:
            return Decimal(raw)
        except Exception:  # noqa: BLE001
            return Decimal(default)

    try:
        data = SupplierCreate(
            name=name.strip(),
            unp=unp.strip() or None,
            contract_number=contract_number.strip() or None,
            contract_date=date.fromisoformat(contract_date) if contract_date else None,
            region=region, supplier_type=supplier_type,
            base_fat_percent=_dec(base_fat_percent, "3.4"),
            base_protein_percent=_dec(base_protein_percent, "3.0"),
            base_price_per_kg=_dec(base_price_per_kg, "0"),
            contacts={"phone": phone.strip(), "address": address.strip()} if (phone or address) else None,
        )
        supplier = await rsvc.create_supplier(db, data, user, _client_ip(request))
    except Exception as exc:  # noqa: BLE001
        detail = getattr(exc, "detail", None)
        if detail is None:
            detail = "Не удалось создать поставщика (возможно, УНП уже используется)"
        return _back("/ui/suppliers", err=str(detail))
    return _back("/ui/suppliers", ok=f"Поставщик «{supplier.name}» добавлен")


@router.post("/suppliers/{supplier_id}/toggle", name="ui_supplier_toggle")
async def ui_supplier_toggle(request: Request, db: AsyncSession = Depends(get_db),
                             user: OptionalUser = None, supplier_id: int = 0):
    if user is None:
        return _login_redirect()
    supplier = await db.get(Supplier, supplier_id)
    if supplier is None:
        return _back("/ui/suppliers", err="Поставщик не найден")
    supplier.is_active = not supplier.is_active
    await db.flush()
    return _back("/ui/suppliers", ok=("Поставщик восстановлен" if supplier.is_active else "Поставщик архивирован"))


# ---------- Отчёты ----------
@router.get("/reports", response_class=HTMLResponse, name="ui_reports")
async def ui_reports(request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None):
    if user is None:
        return _login_redirect()
    from app.reports.queries import BUILDERS, REPORT_TITLES
    cards = [
        {"key": k, "title": REPORT_TITLES[k],
         "desc": {
             "acceptances": "Все приёмки за период: поставщик, машина, вес, сорт, цена, сумма",
             "quality": "Жир, белок, соматические клетки, КМАФАнМ и кислотность по поставщикам",
             "settlements": "Начислено, выплачено и задолженность по каждому поставщику",
             "summary": "Объёмы поставок по районам, поставщикам и сортам",
             "discrepancies": "Партии с расхождениями по качеству или количеству",
             "traceability": "Связь партий сырья с партиями готовой продукции",
         }.get(k, ""),
         "icon": {
             "acceptances": "clipboard-data", "quality": "droplet-half",
             "settlements": "wallet2", "summary": "pie-chart",
             "discrepancies": "exclamation-triangle", "traceability": "diagram-3",
         }.get(k, "file-earmark-text")}
        for k in BUILDERS
    ]
    suppliers = list((await db.scalars(select(Supplier).order_by(Supplier.name))).all())
    ctx = await _ctx(request, db, user, active_page="reports", cards=cards,
                     suppliers=suppliers, regions=REGIONS,
                     today=datetime.now(settings.tz).strftime("%d.%m.%Y"))
    return _page(request, "reports.html", ctx)


# ---------- Интеграции ----------
@router.get("/integrations", response_class=HTMLResponse, name="ui_integrations")
async def ui_integrations(request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None):
    if user is None:
        return _login_redirect()
    logs = list((await db.scalars(
        select(IntegrationLog).order_by(desc(IntegrationLog.created_at)).limit(60)
    )).all())
    stats = []
    for system, title, icon, url in (
        ("1c", "1С «Заготовка молока»", "arrow-left-right", settings.one_c_url),
        ("counter", "Счётчики молока", "speedometer", settings.counters_url),
        ("warehouse", "Складской контур", "boxes", settings.warehouse_url),
        ("lab", "Лабораторное оборудование", "clipboard2-pulse", settings.lab_url),
    ):
        total = int(await db.scalar(
            select(func.count()).select_from(IntegrationLog).where(IntegrationLog.system == system)
        ) or 0)
        failed = int(await db.scalar(
            select(func.count()).select_from(IntegrationLog).where(
                IntegrationLog.system == system, IntegrationLog.status == "failed")
        ) or 0)
        stats.append({"system": system, "title": title, "icon": icon, "url": url or "",
                      "total": total, "failed": failed,
                      "configured": bool(url)})
    configured = sum(1 for item in stats if item["configured"])
    missing = [item["title"] for item in stats if not item["configured"]]
    ctx = await _ctx(request, db, user, active_page="integrations", logs=logs, stats=stats,
                     configured_count=configured, missing_systems=missing,
                     total_systems=len(stats))
    return _page(request, "integrations.html", ctx)


@router.post("/integrations/check", name="ui_integrations_check")
async def ui_integrations_check(request: Request, user: OptionalUser = None):
    """Проверка доступности внешних систем (без отправки документов)."""
    if user is None:
        return _login_redirect()
    import httpx

    targets = [
        ("1С", settings.one_c_url),
        ("счётчики", settings.counters_url),
        ("склад", settings.warehouse_url),
    ]
    results = []
    async with httpx.AsyncClient(timeout=4, follow_redirects=True) as client:
        for title, url in targets:
            if not url:
                results.append(f"{title}: не настроено")
                continue
            try:
                response = await client.get(url)
                results.append(f"{title}: {'ок' if response.status_code < 500 else 'ошибка ' + str(response.status_code)}")
            except Exception:  # noqa: BLE001
                results.append(f"{title}: недоступно")
    ok = all("ок" in item or "не настроено" in item for item in results)
    message = "; ".join(results)
    return _back("/ui/integrations", ok=("Проверка связи: " + message) if ok
                 else None, err=None if ok else ("Проверка связи: " + message))


@router.post("/integrations/{log_id}/resend", name="ui_integration_resend")
async def ui_integration_resend(request: Request, db: AsyncSession = Depends(get_db),
                                user: OptionalUser = None, log_id: int = 0):
    if user is None:
        return _login_redirect()
    from app.integrations.base import retry_integration
    entry = await db.get(IntegrationLog, log_id)
    if entry is None:
        return _back("/ui/integrations", err="Запись журнала не найдена")
    try:
        await retry_integration(db, entry, user=user, ip=_client_ip(request))
        await db.flush()
    except Exception as exc:  # noqa: BLE001
        return _back("/ui/integrations", err=str(getattr(exc, "detail", exc)))
    return _back("/ui/integrations", ok=f"Повторная отправка выполнена, статус: {entry.status}")


# ---------- Аудит ----------
@router.get("/audit", response_class=HTMLResponse, name="ui_audit")
async def ui_audit(request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None,
                   action: str | None = Query(None), entity_type: str | None = Query(None)):
    if user is None:
        return _login_redirect()
    stmt = select(AuditLog)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    rows = list((await db.scalars(stmt.order_by(desc(AuditLog.id)).limit(100))).all())
    actions = [r[0] for r in (await db.execute(select(AuditLog.action).distinct().order_by(AuditLog.action))).all()]
    entities = [r[0] for r in (await db.execute(select(AuditLog.entity_type).distinct().order_by(AuditLog.entity_type))).all()]
    ctx = await _ctx(request, db, user, active_page="audit", rows=rows,
                     actions=actions, entities=entities,
                     filter_action=action or "", filter_entity=entity_type or "")
    return _page(request, "audit.html", ctx)


# ---------- Нормы ----------
@router.get("/norms", response_class=HTMLResponse, name="ui_norms")
async def ui_norms(request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None):
    if user is None:
        return _login_redirect()
    norms_list = list((await db.scalars(
        select(QualityNorms).order_by(desc(QualityNorms.effective_from), desc(QualityNorms.id))
    )).all())
    active = next((n for n in norms_list if n.is_active), norms_list[0] if norms_list else None)
    ctx = await _ctx(request, db, user, active_page="norms", norms_list=norms_list, active_norms=active)
    return _page(request, "norms.html", ctx)


# ---------- Пользователи ----------
@router.get("/users", response_class=HTMLResponse, name="ui_users")
async def ui_users(request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None):
    if user is None:
        return _login_redirect()
    users = list((await db.scalars(select(User).order_by(desc(User.is_active), User.login))).all())

    # Фактическая матрица прав из БД (администратор имеет все права по определению)
    from app.models import RolePermission

    db_perms: dict[str, set[str]] = {}
    for role_name, perm in (await db.execute(select(RolePermission.role, RolePermission.permission))).all():
        db_perms.setdefault(role_name, set()).add(perm)

    role_rows = []
    for role_key, label in ROLE_LABELS.items():
        is_admin = role_key == UserRole.admin.value
        current = set(ALL_PERMISSIONS) if is_admin else db_perms.get(role_key, set())
        role_rows.append({
            "role": role_key.value,
            "label": label,
            "is_admin": is_admin,
            "permissions": sorted(current),
            "count": len(current),
        })

    ctx = await _ctx(request, db, user, active_page="users", users=users, role_rows=role_rows,
                     role_labels=ROLE_LABELS, roles=[r.value for r in UserRole],
                     all_permissions=ALL_PERMISSIONS, permission_labels=PERMISSION_LABELS)
    return _page(request, "users.html", ctx)


@router.get("/roles/{role}/edit", response_class=HTMLResponse, name="ui_role_edit")
async def ui_role_edit(request: Request, db: AsyncSession = Depends(get_db),
                       user: OptionalUser = None, role: str = ""):
    """Страница прав роли (без раскрывающихся блоков, работает без JS)."""
    if user is None:
        return _login_redirect()
    from app.models import RolePermission

    if role not in ROLE_LABELS:
        return _back("/ui/users", err="Роль не найдена")
    is_admin = role == UserRole.admin.value
    current = set(ALL_PERMISSIONS) if is_admin else set((await db.scalars(
        select(RolePermission.permission).where(RolePermission.role == role)
    )).all())
    row = {"role": role, "label": ROLE_LABELS[role], "is_admin": is_admin, "permissions": sorted(current)}
    ctx = await _ctx(request, db, user, active_page="users", row=row,
                     all_permissions=ALL_PERMISSIONS, permission_labels=PERMISSION_LABELS)
    return _page(request, "role_edit.html", ctx)


@router.post("/roles/{role}/permissions", name="ui_role_permissions")
async def ui_role_permissions(request: Request, db: AsyncSession = Depends(get_db),
                              user: OptionalUser = None, role: str = ""):
    """Изменение набора прав роли администратором (матрица хранится в БД)."""
    if user is None:
        return _login_redirect()
    if user.role != UserRole.admin.value:
        return _back("/ui/users", err="Изменять права ролей может только администратор")
    form = await request.form()
    permissions = [value for key, value in form.multi_items() if key == "permissions"]
    unknown = [p for p in permissions if p not in ALL_PERMISSIONS]
    if unknown:
        return _back("/ui/users", err=f"Неизвестные права: {', '.join(unknown)}")
    try:
        await rsvc.set_role_permissions(db, role, permissions, user, _client_ip(request))
    except Exception as exc:  # noqa: BLE001
        return _back("/ui/users", err=str(getattr(exc, "detail", exc)))
    return _back(f"/ui/roles/{role}/edit",
                 ok=f"Права роли «{ROLE_LABELS.get(role, role)}» обновлены: {len(permissions)} прав")


@router.post("/users", name="ui_user_create")
async def ui_user_create(request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None,
                         login: str = Form(...), password: str = Form(...),
                         full_name: str = Form(...), role: str = Form("receiver")):
    if user is None:
        return _login_redirect()
    try:
        await rsvc.create_user(db, UserCreate(login=login.strip(), password=password,
                                              full_name=full_name.strip(), role=role), user, _client_ip(request))
    except Exception as exc:  # noqa: BLE001
        return _back("/ui/users", err=str(getattr(exc, "detail", exc)))
    return _back("/ui/users", ok=f"Пользователь {login} создан")


@router.post("/users/{user_id}/toggle", name="ui_user_toggle")
async def ui_user_toggle(request: Request, db: AsyncSession = Depends(get_db),
                         user: OptionalUser = None, user_id: int = 0):
    if user is None:
        return _login_redirect()
    target = await db.get(User, user_id)
    if target is None:
        return _back("/ui/users", err="Пользователь не найден")
    if target.id == user.id:
        return _back("/ui/users", err="Нельзя деактивировать собственную учётную запись")
    target.is_active = not target.is_active
    await db.flush()
    return _back("/ui/users", ok=("Пользователь активирован" if target.is_active else "Пользователь деактивирован"))


@router.post("/batches/{batch_id}/send-1c", name="ui_batch_send_1c")
async def ui_batch_send_1c(request: Request, db: AsyncSession = Depends(get_db),
                           user: OptionalUser = None, batch_id: int = 0):
    """Передача партии в 1С из карточки (при отсутствии адреса — запись в журнал со статусом skipped)."""
    if user is None:
        return _login_redirect()
    from app.integrations.one_c import send_batch_to_1c

    try:
        batch = await bsvc.get_batch(db, batch_id)
        entry = await send_batch_to_1c(db, batch, user=user, ip=_client_ip(request))
    except Exception as exc:  # noqa: BLE001
        return _back(f"/ui/batches/{batch_id}", err=str(getattr(exc, "detail", exc)))
    if entry.status == "success":
        return _back(f"/ui/batches/{batch_id}", ok="Партия передана в 1С")
    if entry.status == "skipped":
        return _back(f"/ui/batches/{batch_id}",
                     err="1С не подключена (заглушка): задайте ONE_C_URL в .env. Обмен записан в журнал интеграции со статусом «skipped»")
    return _back(f"/ui/batches/{batch_id}",
                 err=f"1С не подтвердила обмен ({entry.error or 'нет ответа'}). Запись сохранена в журнале и будет повторена")


@router.post("/batches/{batch_id}/send-warehouse", name="ui_batch_send_warehouse")
async def ui_batch_send_warehouse(request: Request, db: AsyncSession = Depends(get_db),
                                  user: OptionalUser = None, batch_id: int = 0):
    """Передача принятой партии в складской контур сырья."""
    if user is None:
        return _login_redirect()
    from app.integrations.warehouse import send_to_warehouse

    try:
        batch = await bsvc.get_batch(db, batch_id)
        entry = await send_to_warehouse(db, batch, user=user, ip=_client_ip(request))
    except Exception as exc:  # noqa: BLE001
        return _back(f"/ui/batches/{batch_id}", err=str(getattr(exc, "detail", exc)))
    if entry.status == "success":
        return _back(f"/ui/batches/{batch_id}", ok="Партия передана в складской контур")
    if entry.status == "skipped":
        return _back(f"/ui/batches/{batch_id}",
                     err="Складской контур не подключён (заглушка): задайте WAREHOUSE_URL в .env")
    return _back(f"/ui/batches/{batch_id}",
                 err=f"Склад не подтвердил приём ({entry.error or 'нет ответа'}). Запись сохранена в журнале")


# ---------- Акты расхождений: ручное оформление и закрытие ----------
@router.get("/economics/discrepancies/new", response_class=HTMLResponse, name="ui_discrepancy_new")
async def ui_discrepancy_new(request: Request, db: AsyncSession = Depends(get_db),
                             user: OptionalUser = None):
    """Страница оформления акта расхождения (без раскрывающихся блоков)."""
    if user is None:
        return _login_redirect()
    batches = list((await db.scalars(
        select(RawBatch).order_by(desc(RawBatch.arrival_datetime)).limit(60)
    )).all())
    ctx = await _ctx(request, db, user, active_page="economics", batches=batches)
    return _page(request, "discrepancy_new.html", ctx)


@router.post("/economics/discrepancies", name="ui_discrepancy_create")
async def ui_discrepancy_create(
    request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None,
    batch_id: int = Form(...), kind: str = Form("quantity"), reason: str = Form(...),
    declared_value: str = Form(""), actual_value: str = Form(""), decision: str = Form(""),
):
    if user is None:
        return _login_redirect()
    from app.schemas.batches import DiscrepancyCreate

    try:
        act = await dsvc.create_discrepancy(db, DiscrepancyCreate(
            batch_id=batch_id, kind=kind, reason=reason,
            declared_value=declared_value.strip() or None,
            actual_value=actual_value.strip() or None,
            decision=decision.strip() or None,
        ), user, _client_ip(request))
    except Exception as exc:  # noqa: BLE001
        return _back("/ui/economics", err=str(getattr(exc, "detail", exc)))

    # Уведомление ответственным (Telegram/почта), если настроено
    import asyncio

    from app.services import notify as notify_service

    batch = await db.get(RawBatch, batch_id)
    # PDF акта прикладываем к уведомлению (если настроен Telegram)
    pdf_bytes = None
    try:
        from app.reports.render import render_document_pdf

        supplier_name = batch.supplier.name if batch is not None and batch.supplier else "—"
        pdf_lines = [
            f"Акт расхождения {act.act_number if act is not None else '—'}",
            f"Партия: {batch.batch_no if batch is not None else batch_id}",
            f"Поставщик: {supplier_name}",
            f"Машина: {batch.machine_number if batch is not None else '—'}",
            f"Причина: {reason}",
        ]
        pdf_rows = [
            ["Показатель", "Значение"],
            ["Тип расхождения", "количество" if kind == "quantity" else "качество"],
            ["По документам", declared_value.strip() or "—"],
            ["Фактически", actual_value.strip() or "—"],
            ["Решение", decision.strip() or "—"],
        ]
        pdf_bytes = render_document_pdf(
            "Акт расхождения", pdf_lines, pdf_rows,
            signatures=["Приёмщик ____________________", "Представитель поставщика ____________________"],
        )
    except Exception:  # noqa: BLE001 — без PDF уведомление всё равно уйдёт
        pdf_bytes = None

    asyncio.create_task(notify_service.discrepancy_created(
        act.act_number if act is not None else "—",
        batch.batch_no if batch is not None else str(batch_id),
        reason,
        kind,
        pdf_bytes,
    ))
    return _back("/ui/economics", ok="Акт расхождения оформлен")


@router.post("/economics/discrepancies/{act_id}/resolve", name="ui_discrepancy_resolve")
async def ui_discrepancy_resolve(
    request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None,
    act_id: int = 0, decision: str = Form(""), penalty_amount: str = Form(""),
    penalty_reason: str = Form(""),
):
    if user is None:
        return _login_redirect()
    from decimal import Decimal, InvalidOperation

    try:
        act = await dsvc.get_discrepancy(db, act_id)
        await dsvc.resolve_discrepancy(db, act, decision.strip() or None, user, _client_ip(request))
        # Удержание (штраф) по расхождению
        if penalty_amount.strip():
            try:
                amount = Decimal(penalty_amount.replace(",", "."))
            except InvalidOperation:
                return _back("/ui/economics", err="Сумма удержания указана неверно")
            act.penalty_amount = amount
            act.penalty_reason = penalty_reason.strip() or None
            await db.flush()
    except Exception as exc:  # noqa: BLE001
        return _back("/ui/economics", err=str(getattr(exc, "detail", exc)))
    return _back("/ui/economics", ok=f"Акт {act.act_number} закрыт")


@router.post("/economics/settlements/{settlement_id}/delete", name="ui_settlement_delete")
async def ui_settlement_delete(request: Request, db: AsyncSession = Depends(get_db),
                               user: OptionalUser = None, settlement_id: int = 0):
    if user is None:
        return _login_redirect()
    from app.audit import write_audit
    from app.services.batches import snapshot

    st = await db.get(Settlement, settlement_id)
    if st is None:
        return _back("/ui/economics", err="Запись взаиморасчёта не найдена")
    old = snapshot(st)
    await db.delete(st)
    await db.flush()
    await write_audit(db, user=user, action="settlement.delete", entity_type="settlements",
                      entity_id=settlement_id, old_value=old, ip_address=_client_ip(request))
    return _back("/ui/economics", ok="Запись взаиморасчёта удалена")


# ---------- Партии готовой продукции ----------
@router.get("/production", response_class=HTMLResponse, name="ui_production")
async def ui_production(request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None):
    if user is None:
        return _login_redirect()
    from app.models import ProductBatch

    products = list((await db.scalars(
        select(ProductBatch).order_by(desc(ProductBatch.production_date), desc(ProductBatch.id)).limit(50)
    )).all())
    raw_batches = list((await db.scalars(
        select(RawBatch).where(RawBatch.status.in_([BatchStatus.accepted.value, BatchStatus.accepted_with_discrepancy.value]))
        .order_by(desc(RawBatch.arrival_datetime)).limit(100)
    )).all())
    ctx = await _ctx(request, db, user, active_page="production", products=products,
                     raw_batches=raw_batches, today_iso=datetime.now(settings.tz).date().isoformat())
    return _page(request, "production.html", ctx)


@router.post("/production", name="ui_production_create")
async def ui_production_create(
    request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None,
    batch_number: str = Form(...), product_name: str = Form(...), production_date: str = Form(...),
    line: str = Form(""), quantity_kg: str = Form(...), raw_batch_ids: list[int] = Form(default=[]),
):
    if user is None:
        return _login_redirect()
    from app.schemas.misc import ProductBatchCreate

    try:
        data = ProductBatchCreate(
            batch_number=batch_number.strip(),
            product_name=product_name.strip(),
            production_date=date.fromisoformat(production_date),
            line=line.strip() or None,
            quantity_kg=Decimal((quantity_kg or "0").replace(",", ".")),
            raw_batch_ids=list(raw_batch_ids),
        )
        pb = await bsvc.product_batch_create(db, data, user, _client_ip(request))
    except Exception as exc:  # noqa: BLE001
        return _back("/ui/production", err=str(getattr(exc, "detail", exc)))
    return _back("/ui/production", ok=f"Партия продукции {pb.batch_number} зарегистрирована")


# ---------- Прослеживаемость ----------
@router.get("/traceability", response_class=HTMLResponse, name="ui_traceability")
async def ui_traceability(
    request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None,
    raw_batch_id: int | None = Query(default=None), product_batch_id: int | None = Query(default=None),
):
    if user is None:
        return _login_redirect()
    from app.models import ProductBatch

    result = None
    error = None
    try:
        if raw_batch_id:
            result = await bsvc.traceability(db, raw_batch_id)
            result["mode"] = "raw"
        elif product_batch_id:
            result = await bsvc.product_traceability(db, product_batch_id)
            result["mode"] = "product"
    except Exception as exc:  # noqa: BLE001
        error = str(getattr(exc, "detail", exc))

    products = list((await db.scalars(
        select(ProductBatch).order_by(desc(ProductBatch.production_date)).limit(100)
    )).all())
    raw_batches = list((await db.scalars(
        select(RawBatch).order_by(desc(RawBatch.arrival_datetime)).limit(100)
    )).all())

    ctx = await _ctx(request, db, user, active_page="traceability", result=result, error=error,
                     products=products, raw_batches=raw_batches,
                     selected_raw=raw_batch_id, selected_product=product_batch_id)
    return _page(request, "traceability.html", ctx)


# ---------- Нормы качества: новая версия ----------
@router.post("/norms", name="ui_norms_create")
async def ui_norms_create(
    request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None,
    name: str = Form(...), document: str = Form("СТБ 1598-2006"),
    effective_from: str = Form(...), effective_to: str = Form(""), norms_json: str = Form(...),
):
    if user is None:
        return _login_redirect()
    import json as _json

    try:
        payload = _json.loads(norms_json)
        if not isinstance(payload, dict) or not payload.get("grades"):
            raise ValueError("В нормативах должен быть ключ \"grades\" со списком сортов")
        data = NormsIn(
            name=name.strip(),
            document=document.strip() or "СТБ 1598-2006",
            effective_from=date.fromisoformat(effective_from),
            effective_to=date.fromisoformat(effective_to) if effective_to else None,
            norms=payload,
        )
        norms = await rsvc.create_norms(db, data, user, _client_ip(request))
    except Exception as exc:  # noqa: BLE001
        detail = getattr(exc, "detail", None) or str(exc)
        return _back("/ui/norms", err=f"Не удалось сохранить нормативы: {detail}")
    return _back("/ui/norms", ok=f"Создана версия нормативов «{norms.name}»")


# ---------- Поставщики: редактирование ----------
@router.get("/suppliers/{supplier_id}/edit", response_class=HTMLResponse, name="ui_supplier_edit")
async def ui_supplier_edit(request: Request, db: AsyncSession = Depends(get_db),
                           user: OptionalUser = None, supplier_id: int = 0):
    """Страница редактирования поставщика (не зависит от модальных окон)."""
    if user is None:
        return _login_redirect()
    supplier = await db.get(Supplier, supplier_id)
    if supplier is None:
        return _back("/ui/suppliers", err="Поставщик не найден")
    ctx = await _ctx(request, db, user, active_page="suppliers", supplier=supplier, regions=REGIONS)
    return _page(request, "supplier_edit.html", ctx)


@router.post("/suppliers/{supplier_id}", name="ui_supplier_update")
async def ui_supplier_update(
    request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None,
    supplier_id: int = 0, name: str = Form(...), unp: str = Form(""), contract_number: str = Form(""),
    contract_date: str = Form(""), region: str = Form("Сморгонский"), supplier_type: str = Form("farm"),
    base_fat_percent: str = Form("3.4"), base_protein_percent: str = Form("3.0"),
    base_price_per_kg: str = Form("0"), phone: str = Form(""), address: str = Form(""),
):
    if user is None:
        return _login_redirect()
    from app.schemas.suppliers import SupplierUpdate

    def _dec(value: str, default: str = "0") -> Decimal:
        raw = (value or "").replace(",", ".").strip() or default
        try:
            return Decimal(raw)
        except Exception:  # noqa: BLE001
            return Decimal(default)

    supplier = await db.get(Supplier, supplier_id)
    if supplier is None:
        return _back("/ui/suppliers", err="Поставщик не найден")
    try:
        data = SupplierUpdate(
            name=name.strip(),
            unp=unp.strip() or None,
            contract_number=contract_number.strip() or None,
            contract_date=date.fromisoformat(contract_date) if contract_date else None,
            region=region, supplier_type=supplier_type,
            base_fat_percent=_dec(base_fat_percent, "3.4"),
            base_protein_percent=_dec(base_protein_percent, "3.0"),
            base_price_per_kg=_dec(base_price_per_kg, "0"),
            contacts={"phone": phone.strip(), "address": address.strip()} if (phone or address) else None,
        )
        await rsvc.update_supplier(db, supplier, data, user, _client_ip(request))
    except Exception as exc:  # noqa: BLE001
        return _back("/ui/suppliers", err=str(getattr(exc, "detail", exc)))
    return _back("/ui/suppliers", ok=f"Карточка поставщика «{supplier.name}» обновлена")


# ---------- Пользователи: редактирование и смена пароля ----------
@router.get("/users/{user_id}/edit", response_class=HTMLResponse, name="ui_user_edit")
async def ui_user_edit(request: Request, db: AsyncSession = Depends(get_db),
                       user: OptionalUser = None, user_id: int = 0):
    """Страница редактирования учётной записи (не зависит от модальных окон)."""
    if user is None:
        return _login_redirect()
    account = await db.get(User, user_id)
    if account is None:
        return _back("/ui/users", err="Пользователь не найден")
    ctx = await _ctx(request, db, user, active_page="users", account=account,
                     role_labels=ROLE_LABELS, roles=[r.value for r in UserRole])
    return _page(request, "user_edit.html", ctx)


@router.post("/users/{user_id}", name="ui_user_update")
async def ui_user_update(
    request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None,
    user_id: int = 0, full_name: str = Form(...), role: str = Form(...), password: str = Form(""),
):
    if user is None:
        return _login_redirect()
    from app.schemas.auth import UserUpdate

    target = await db.get(User, user_id)
    if target is None:
        return _back("/ui/users", err="Пользователь не найден")
    try:
        data = UserUpdate(full_name=full_name.strip(), role=role, password=password or None)
        await rsvc.update_user(db, target, data, user, _client_ip(request))
    except Exception as exc:  # noqa: BLE001
        return _back("/ui/users", err=str(getattr(exc, "detail", exc)))
    return _back("/ui/users", ok=f"Учётная запись {target.login} обновлена")


@router.post("/profile/password", name="ui_password_change")
async def ui_password_change(
    request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None,
    old_password: str = Form(...), new_password: str = Form(...),
):
    if user is None:
        return _login_redirect()
    from app.audit import write_audit
    from app.security import hash_password

    if not verify_password(user.password_hash, old_password):
        return _back("/ui/users", err="Текущий пароль указан неверно")
    if len(new_password) < 8:
        return _back("/ui/users", err="Новый пароль должен содержать не менее 8 символов")
    if new_password == old_password:
        return _back("/ui/users", err="Новый пароль совпадает с текущим")
    user.password_hash = hash_password(new_password)
    await db.flush()
    await write_audit(db, user=user, action="user.change_password", entity_type="users",
                      entity_id=user.id, new_value={"password_changed": True}, ip_address=_client_ip(request))
    return _back("/ui/users", ok="Пароль изменён")


# ---------- Лабораторный журнал ----------
@router.get("/lab/journal", response_class=HTMLResponse, name="ui_lab_journal")
async def ui_lab_journal(request: Request, db: AsyncSession = Depends(get_db), user: OptionalUser = None,
                         batch_id: int | None = Query(default=None)):
    if user is None:
        return _login_redirect()
    from app.models import QualityIndicator

    stmt = select(QualityIndicator).order_by(desc(QualityIndicator.recorded_at), desc(QualityIndicator.id)).limit(300)
    if batch_id:
        stmt = stmt.where(QualityIndicator.batch_id == batch_id)
    rows = list((await db.scalars(stmt)).all())
    ctx = await _ctx(request, db, user, active_page="lab_journal", rows=rows, selected_batch=batch_id)
    return _page(request, "lab_journal.html", ctx)


@router.get("/batches/{batch_id}/label", response_class=HTMLResponse, name="ui_batch_label")
async def ui_batch_label(request: Request, db: AsyncSession = Depends(get_db),
                         user: OptionalUser = None, batch_id: int = 0):
    """Печатная этикетка партии: QR-код, штрихкод, ключевые реквизиты."""
    if user is None:
        return _login_redirect()
    try:
        batch = await bsvc.get_batch(db, batch_id)
    except Exception:  # noqa: BLE001
        return _back("/ui/receiving", err="Партия не найдена")
    ctx = await _ctx(request, db, user, active_page="batch", batch=batch,
                     printed_at=datetime.now(settings.tz).strftime("%d.%m.%Y %H:%M"))
    return _page(request, "label.html", ctx)


# ---------- Карточка партии ----------
@router.get("/batches/{batch_id}", response_class=HTMLResponse, name="ui_batch_detail")
async def ui_batch_detail(request: Request, db: AsyncSession = Depends(get_db),
                          user: OptionalUser = None, batch_id: int = 0):
    if user is None:
        return _login_redirect()
    try:
        batch = await bsvc.get_batch(db, batch_id)
    except Exception:  # noqa: BLE001
        return _back("/ui/receiving", err="Партия не найдена")
    from app.services import calculation as calc
    result = calc.calculate(batch, batch.supplier, batch.grade)
    audit_rows = list((await db.scalars(
        select(AuditLog).where(AuditLog.entity_id == str(batch.id),
                               AuditLog.entity_type == "raw_batches")
        .order_by(desc(AuditLog.id)).limit(30)
    )).all())
    prev_id = await db.scalar(select(RawBatch.id).where(RawBatch.id < batch.id)
                              .order_by(desc(RawBatch.id)).limit(1))
    next_id = await db.scalar(select(RawBatch.id).where(RawBatch.id > batch.id)
                              .order_by(RawBatch.id).limit(1))
    ctx = await _ctx(request, db, user, active_page="batch", batch=batch, calc=result,
                     audit_rows=audit_rows, prev_id=prev_id, next_id=next_id)
    return _page(request, "batch_detail.html", ctx)


# ---------- Сброс пароля по почте ----------
@router.get("/forgot-password", response_class=HTMLResponse, name="ui_forgot_password")
async def ui_forgot_password(request: Request):
    return _page(request, "forgot_password.html", {"theme": _theme_from_cookie(request), "csrf_token": request.cookies.get(CSRF_COOKIE, "")})


@router.post("/forgot-password", name="ui_forgot_password_submit")
async def ui_forgot_password_submit(request: Request, db: AsyncSession = Depends(get_db),
                                    login: str = Form("")):
    from app.models import PasswordReset, UserNotification
    from app.services import notify as notify_service
    from app.services.password_reset import expires_at, make_token

    ip = _client_ip(request)
    try:
        check_login_rate_limit(ip)
    except Exception:  # noqa: BLE001
        return _page(request, "forgot_password.html",
                     {"theme": _theme_from_cookie(request),
                      "error": "Слишком много запросов. Попробуйте через 5 минут."}, status_code=429)

    login_value = login.strip()
    user = await db.scalar(select(User).where(User.login == login_value))
    if user is not None and user.is_active:
        notification = await db.scalar(
            select(UserNotification).where(UserNotification.user_id == user.id)
        )
        email = notification.email if notification else None
        if email:
            raw, token_hash = make_token()
            db.add(PasswordReset(user_id=user.id, token_hash=token_hash,
                                 expires_at=expires_at(), ip_address=ip))
            await db.flush()
            base = str(request.base_url).rstrip("/")
            link = f"{base}/ui/reset-password?token={raw}"
            await notify_service.send_email(
                email,
                "Сброс пароля — Учёт поставок сырья",
                f"Для смены пароля перейдите по ссылке (действует 60 минут):\n{link}\n\n"
                "Если вы не запрашивали сброс, просто проигнорируйте письмо.",
            )

    # Ответ одинаковый, чтобы не раскрывать существование логина и наличие почты
    return _page(request, "forgot_password.html",
                 {"theme": _theme_from_cookie(request),
                  "sent": True,
                  "message": "Если у пользователя указана почта в разделе «Мои уведомления», "
                             "письмо со ссылкой отправлено."})


@router.get("/reset-password", response_class=HTMLResponse, name="ui_reset_password")
async def ui_reset_password(request: Request, token: str = ""):
    return _page(request, "reset_password.html",
                 {"theme": _theme_from_cookie(request), "token": token, "csrf_token": request.cookies.get(CSRF_COOKIE, "")})


@router.post("/reset-password", name="ui_reset_password_submit")
async def ui_reset_password_submit(request: Request, db: AsyncSession = Depends(get_db),
                                   token: str = Form(""),
                                   password: str = Form(...),
                                   password2: str = Form(...)):
    from datetime import timezone as _tz

    from app.audit import write_audit
    from app.models import PasswordReset, User
    from app.security import hash_password
    from app.services.password_reset import hash_token

    token = token.strip()
    if len(password) < 8:
        return _page(request, "reset_password.html",
                     {"theme": _theme_from_cookie(request), "token": token,
                      "error": "Пароль должен быть не короче 8 символов"}, status_code=400)
    if password != password2:
        return _page(request, "reset_password.html",
                     {"theme": _theme_from_cookie(request), "token": token,
                      "error": "Пароли не совпадают"}, status_code=400)

    row = await db.scalar(select(PasswordReset).where(PasswordReset.token_hash == hash_token(token)))
    if row is None or row.used_at is not None or row.expires_at < datetime.now(_tz.utc):
        return _page(request, "reset_password.html",
                     {"theme": _theme_from_cookie(request), "token": token,
                      "error": "Ссылка недействительна или устарела. Запросите новую."}, status_code=400)

    user = await db.get(User, row.user_id)
    if user is None or not user.is_active:
        return _page(request, "reset_password.html",
                     {"theme": _theme_from_cookie(request), "token": token,
                      "error": "Пользователь не найден"}, status_code=400)

    user.password_hash = hash_password(password)
    row.used_at = datetime.now(_tz.utc)
    await db.flush()
    await write_audit(db, user=user, action="auth.password_reset", entity_type="users",
                      entity_id=user.id, new_value={"via": "email"}, ip_address=_client_ip(request))
    return RedirectResponse("/ui/login?ok=Пароль+изменён.+Войдите+с+новым+паролем", status_code=303)


# ---------- Заявка на доступ ----------
@router.get("/request-access", response_class=HTMLResponse, name="ui_request_access")
async def ui_request_access(request: Request):
    return _page(request, "request_access.html",
                 {"theme": _theme_from_cookie(request),
                  "csrf_token": request.cookies.get(CSRF_COOKIE, "")})


@router.post("/request-access", name="ui_request_access_submit")
async def ui_request_access_submit(
    request: Request,
    db: AsyncSession = Depends(get_db),
    full_name: str = Form(...),
    position: str = Form(...),
    email: str = Form(...),
    phone: str = Form(""),
    desired_role: str = Form("receiver"),
    note: str = Form(""),
):
    from app.models import RegistrationRequest, UserRole

    ip = _client_ip(request)
    try:
        check_login_rate_limit(ip)
    except Exception:  # noqa: BLE001
        return _page(request, "request_access.html",
                     {"theme": _theme_from_cookie(request),
                      "csrf_token": request.cookies.get(CSRF_COOKIE, ""),
                      "error": "Слишком много заявок. Попробуйте через 5 минут.",
                      "form": {"full_name": full_name, "position": position, "email": email,
                               "phone": phone, "desired_role": desired_role, "note": note}}, status_code=429)

    full_name = full_name.strip()
    position = position.strip()
    email = email.strip().lower()
    note = note.strip()
    if len(full_name) < 3 or len(position) < 2 or "@" not in email or "." not in email.split("@")[-1]:
        return _page(request, "request_access.html",
                     {"theme": _theme_from_cookie(request),
                      "csrf_token": request.cookies.get(CSRF_COOKIE, ""),
                      "error": "Заполните ФИО, должность и корректную почту",
                      "form": {"full_name": full_name, "position": position, "email": email,
                               "phone": phone, "desired_role": desired_role, "note": note}}, status_code=400)

    allowed_roles = {role.value for role in UserRole if role.value != UserRole.admin.value}
    if desired_role not in allowed_roles:
        desired_role = UserRole.receiver.value

    exists = await db.scalar(
        select(RegistrationRequest).where(
            RegistrationRequest.email == email, RegistrationRequest.status == "pending"
        )
    )
    if exists is None:
        db.add(RegistrationRequest(
            full_name=full_name[:255], position=position[:255], email=email[:255],
            phone=phone.strip()[:64] or None, desired_role=desired_role, note=note or None,
            status="pending",
        ))
        await db.flush()

        from app.services import notify as notify_service

        await notify_service.notify(
            "Новая заявка на доступ",
            f"ФИО: {full_name}\nДолжность: {position}\nПочта: {email}\n"
            f"Желаемая роль: {desired_role}\nРассмотреть: /ui/requests",
            event="requests",
        )

    return _page(request, "request_access.html",
                 {"theme": _theme_from_cookie(request),
                  "csrf_token": request.cookies.get(CSRF_COOKIE, ""),
                  "sent": True,
                  "message": "Заявка отправлена. Администратор рассмотрит её и пришлёт данные для входа на указанную почту."})

@router.post("/login/2fa", name="ui_login_2fa")
async def ui_login_2fa(request: Request, db: AsyncSession = Depends(get_db),
                       totp_code: str = Form(""), remember: str = Form("")):
    """Второй шаг входа: проверка кода приложения-аутентификатора."""
    from app.models import User
    from app.services.totp import verify as verify_totp

    token = request.cookies.get("milk_2fa_pending")
    payload = decode_token(token) if token else None
    if not payload:
        return _login_redirect("Сессия входа истекла, введите пароль заново")
    try:
        user_id = int(payload.get("sub", "0"))
    except (TypeError, ValueError):
        return _login_redirect("Сессия входа истекла, введите пароль заново")

    user = await db.get(User, user_id)
    if user is None or not user.is_active or not user.totp_enabled:
        return _login_redirect("Сессия входа истекла, введите пароль заново")

    if not verify_totp(user.totp_secret, totp_code):
        register_login_failure(_client_ip(request))
        return _page(request, "login.html",
                     {"error": "Неверный код. Проверьте время на телефоне",
                      "last_login": user.login, "need_totp": True,
                      "theme": _theme_from_cookie(request)}, status_code=401)

    register_login_success(_client_ip(request))
    remember_me = remember.strip().lower() in ("on", "1", "true", "yes")
    response = await _issue_session(request, db, user, remember_me)
    response.delete_cookie("milk_2fa_pending")
    return response
