"""Точка входа FastAPI: приложение «Учёт поставок сырья».

Запуск локально::

    uvicorn app.main:app --reload

После запуска доступны:
* Swagger UI — http://127.0.0.1:8000/docs
* ReDoc — http://127.0.0.1:8000/redoc
* Веб-интерфейс — http://127.0.0.1:8000/ui
"""
from __future__ import annotations

import asyncio
import logging
import re
import secrets
import uuid
from contextlib import asynccontextmanager
from typing import AsyncIterator
from urllib.parse import parse_qs

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import BaseHTTPMiddleware
from prometheus_client import CONTENT_TYPE_LATEST, make_asgi_app
from prometheus_client import Counter, Histogram

from app.config import settings
from app.db import SessionFactory, ping
from app.security import (
    CSRF_COOKIE,
    CSRF_FIELD,
    CSRF_HEADER,
    SESSION_COOKIE,
    issue_csrf_token,
    verify_csrf,
)

from app.routers import auth, audit, batches, documents, integrations, norms, production, reports, settlements, suppliers, ui

logger = logging.getLogger("app")
logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO))
# httpx пишет полный URL запроса, а в нём токен бота — не допускаем утечку в журнал
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

# Метрики Prometheus
REQUEST_COUNT = Counter(
    "milk_http_requests_total", "Всего HTTP-запросов", ["method", "endpoint", "status"]
)
REQUEST_LATENCY = Histogram(
    "milk_http_request_duration_seconds", "Длительность HTTP-запроса", ["method", "endpoint"]
)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Жизненный цикл: схема и справочники, фоновый повтор интеграций."""
    from app.bootstrap import bootstrap
    from app.db import engine

    await bootstrap(engine)
    logger.info("База готова: %s", settings.database_url)

    # Фоновый цикл повторов неудачных исходящих обменов
    from app.integrations.base import retry_loop
    retry_task = asyncio.create_task(retry_loop(settings.integration_retry_seconds))
    logger.info("Фоновый цикл повторов интеграций запущен (интервал %s с)", settings.integration_retry_seconds)

    # Команды Telegram-бота (/today, /debt, /plan) — только если бот настроен.
    # В тестах и при MILK_NO_BOT=1 не запускаем, чтобы не ходить в сеть.
    bot_task = None
    import os as _os
    import sys as _sys
    if settings.telegram_bot_token and settings.telegram_chat_id \
            and not _os.getenv("MILK_NO_BOT") and "pytest" not in _sys.modules:
        from app.services.telegram_bot import polling_loop
        bot_task = asyncio.create_task(polling_loop())
        logger.info("Telegram-бот: приём команд запущен")

    alerts_task = None
    quality_task = None
    debt_task = None
    digest_task = None
    if settings.telegram_bot_token and settings.telegram_chat_id and not _os.getenv("MILK_NO_BOT") \
            and "pytest" not in _sys.modules:
        from app.services.alerts import stuck_watch_loop
        alerts_task = asyncio.create_task(stuck_watch_loop())
        from app.services.alerts import debt_watch_loop, quality_watch_loop
        quality_task = asyncio.create_task(quality_watch_loop())
        debt_task = asyncio.create_task(debt_watch_loop())
        from app.services.notify import digest_loop
        digest_task = asyncio.create_task(digest_loop())
        logger.info("Контроль зависших партий запущен (порог 15 мин)")

    try:
        yield
    finally:
        retry_task.cancel()
        if alerts_task is not None:
            alerts_task.cancel()
        if quality_task is not None:
            quality_task.cancel()
        if debt_task is not None:
            debt_task.cancel()
        if digest_task is not None:
            digest_task.cancel()
        if bot_task is not None:
            bot_task.cancel()
            try:
                await bot_task
            except asyncio.CancelledError:
                pass
        try:
            await retry_task
        except asyncio.CancelledError:
            pass
        from app.integrations.base import close_http_client
        await close_http_client()
        logger.info("Приложение остановлено")


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description="Оперативный учёт поставок молока-сырья для «Сморгонские молочные продукты»",
    lifespan=lifespan,
    openapi_url="/openapi.json",
    docs_url="/docs",
    redoc_url="/redoc",
)

# CORS
origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins if origins != ["*"] else ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------- CSRF- middleware ----------
class CSRFMiddleware:
    """Защита cookie-сессий двойной cookie-CSRF проверкой (чистый ASGI).

    Реализовано на уровне ASGI, а не BaseHTTPMiddleware, чтобы тело формы
    оставалось доступным обработчику: тело буферизуется, проверяется токен
    и затем передаётся дальше без потерь.

    Для API (заголовок Authorization: Bearer) проверка не требуется.
    Проверяются только изменяющие методы POST/PUT/PATCH/DELETE под /api/ и /ui/,
    кроме /ui/login и /api/auth/login (там сессии ещё нет).
    """

    EXEMPT = {"/ui/login", "/api/auth/login"}
    MUTATING = {"POST", "PUT", "PATCH", "DELETE"}

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = scope["method"].upper()
        path = scope.get("path", "")
        if method not in self.MUTATING or path in self.EXEMPT:
            await self.app(scope, receive, send)
            return
        if not (path.startswith("/api/") or path.startswith("/ui")):
            await self.app(scope, receive, send)
            return

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        cookie_header = headers.get("cookie", "")
        has_session = any(
            part.strip().startswith(f"{SESSION_COOKIE}=") for part in cookie_header.split(";")
        )
        if not has_session or headers.get("authorization", "").lower().startswith("bearer "):
            await self.app(scope, receive, send)
            return

        # Буферизуем тело запроса, чтобы проверить форму и передать данные дальше.
        body = b""
        while True:
            message = await receive()
            if message["type"] == "http.request":
                body += message.get("body", b"")
                if not message.get("more_body", False):
                    break
            elif message["type"] == "http.disconnect":
                return

        csrf_value = headers.get("x-csrf-token")
        content_type = headers.get("content-type", "").lower()
        if not csrf_value and ("application/x-www-form-urlencoded" in content_type):
            try:
                parsed = parse_qs(body.decode("utf-8", errors="replace"))
                csrf_value = (parsed.get(CSRF_FIELD) or [None])[0]
            except Exception:  # noqa: BLE001 — некорректная форма
                csrf_value = None
        elif not csrf_value and "multipart/form-data" in content_type:
            # Форма с файлом: токен — обычное текстовое поле внутри multipart.
            match = re.search(rb'name="csrf_token"\r\n\r\n([A-Za-z0-9_\-]+)', body)
            csrf_value = match.group(1).decode("ascii") if match else None

        csrf_cookie = None
        for part in cookie_header.split(";"):
            name, _, value = part.strip().partition("=")
            if name == CSRF_COOKIE:
                csrf_cookie = value
                break
        if not csrf_cookie or not csrf_value or not secrets.compare_digest(csrf_cookie, csrf_value):
            if path.startswith("/ui") and "text/html" in headers.get("accept", ""):
                from fastapi.responses import HTMLResponse

                page = HTMLResponse(
                    "<!doctype html><html lang='ru'><meta charset='utf-8'>"
                    "<meta name='viewport' content='width=device-width, initial-scale=1'>"
                    "<title>Форма устарела</title>"
                    "<style>body{font-family:system-ui,Segoe UI,sans-serif;background:#f6f7f8;"
                    "display:grid;place-items:center;min-height:100vh;margin:0;color:#1f2937}"
                    ".box{background:#fff;border:1px solid #e5e7eb;border-radius:16px;padding:28px 26px;"
                    "max-width:420px;text-align:center;box-shadow:0 12px 30px rgba(15,23,42,.08)}"
                    "h1{font-size:19px;margin:0 0 8px}p{font-size:14px;color:#6b7280;margin:0 0 18px}"
                    "a{display:inline-block;background:#0f5a46;color:#fff;text-decoration:none;"
                    "padding:10px 16px;border-radius:10px;font-size:14px}</style>"
                    "<div class='box'><h1>Форма устарела</h1>"
                    "<p>Сессия обновилась. Обновите страницу и повторите действие — "
                    "данные формы при этом не сохранятся.</p>"
                    "<a href='/ui' onclick='history.back();return false'>Вернуться назад</a>"
                    "<div style='margin-top:12px'><a href='/ui' style='background:none;color:#0f5a46;padding:0'>На главную</a></div>"
                    "</div></html>",
                    status_code=403,
                )
                await page(scope, receive, send)
                return
            response = JSONResponse(status_code=403, content={"message": "Недействительный CSRF-токен"})
            await response(scope, receive, send)
            return

        sent = False

        async def replay_receive():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)


app.add_middleware(CSRFMiddleware)


# ---------- Проверка прав в веб-интерфейсе ----------
def ui_required_permission(method: str, path: str) -> str | None:
    """Какое право нужно для страницы/действия веб-интерфейса (None — только вход)."""
    method = method.upper()
    if path.rstrip("/") in ("/ui", "") or path in ("/ui/login", "/ui/logout"):
        return None
    if path.startswith("/ui/batches/"):
        return "integrations:write" if method == "POST" else "batches:read"
    if path.startswith("/ui/receiving"):
        return "batches:write" if method == "POST" else "batches:read"
    if path.startswith("/ui/lab/journal"):
        return "batches:read"
    if path.startswith("/ui/lab"):
        if method == "POST":
            return "batches:grade" if path.rstrip("/").endswith("/grade") else "batches:lab"
        return "batches:read"
    if path.startswith("/ui/economics/discrepancies"):
        return "discrepancies:write" if method == "POST" else "discrepancies:read"
    if path.startswith("/ui/economics/acceptances/"):
        return "acceptances:confirm" if path.rstrip("/").endswith("/confirm") else "acceptances:write"
    if path.startswith("/ui/economics/settlements"):
        return "settlements:write"
    if path.startswith("/ui/economics"):
        return "acceptances:read"
    if path.startswith("/ui/production"):
        return "production:write" if method == "POST" else "production:read"
    if path.startswith("/ui/traceability"):
        return "batches:read"
    if path.startswith("/ui/plan"):
        return "acceptances:write" if method == "POST" else "acceptances:read"
    if path.startswith("/ui/analytics"):
        return "reports:read"
    if path.startswith("/ui/backups") or path.startswith("/ui/settings") or path.startswith("/ui/system"):
        return "users:write"
    if path.startswith("/ui/metrics"):
        return "reports:read"
    if path.startswith("/ui/sessions"):
        return "users:write"
    if path.startswith("/ui/requests"):
        return "users:write"
    if path.startswith("/ui/activity"):
        return "users:write"
    if path.startswith("/ui/board"):
        return "batches:read"
    if path.startswith("/ui/shift"):
        return "batches:write" if method == "POST" else "batches:read"
    if path.startswith("/ui/import"):
        return "suppliers:write" if method == "POST" else "suppliers:read"
    if path.startswith("/ui/labels"):
        return "batches:read"
    if path.startswith("/ui/scan"):
        return "batches:read"
    if path.startswith("/ui/profile/"):
        return None
    if path.startswith("/ui/suppliers"):
        return "suppliers:write" if method == "POST" else "suppliers:read"
    if path.startswith("/ui/reports"):
        return "reports:read"
    if path.startswith("/ui/integrations"):
        return "integrations:write" if method == "POST" else "integrations:read"
    if path.startswith("/ui/audit"):
        return "audit:read"
    if path.startswith("/ui/norms"):
        return "norms:write" if method == "POST" else "norms:read"
    if path.startswith("/ui/users"):
        return "users:write" if method == "POST" else "users:read"
    if path.startswith("/ui/roles/"):
        return "users:write"
    return None


class UIPermissionMiddleware(BaseHTTPMiddleware):
    """Разграничение доступа к страницам и действиям интерфейса по матрице прав.

    API защищено зависимостями FastAPI; здесь проверяются именно HTML-маршруты,
    чтобы пользователь с ограниченными правами не мог открыть чужой раздел.
    """

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if not path.startswith("/ui"):
            return await call_next(request)
        permission = ui_required_permission(request.method, path)
        if permission is None:
            return await call_next(request)

        token = request.cookies.get(SESSION_COOKIE)
        if not token:
            return await call_next(request)  # обработчик перенаправит на вход

        from app.db import SessionFactory
        from app.security import _load_user_by_token, has_permission

        async with SessionFactory() as session:
            user = await _load_user_by_token(session, token)
            if user is None:
                return await call_next(request)
            allowed = await has_permission(session, user.role, permission)

        if not allowed:
            from app.routers.ui import templates

            return templates.TemplateResponse(
                request, "error.html",
                {"code": 403, "title": "Недостаточно прав",
                 "message": f"Раздел недоступен для вашей роли. Требуется право «{permission}». "
                            f"Обратитесь к администратору, если доступ необходим.",
                 "user": {"full_name": user.full_name, "role": user.role}},
                status_code=403,
            )
        return await call_next(request)


app.add_middleware(UIPermissionMiddleware)


# ---------- Запрет кэширования страниц ----------
@app.middleware("http")
async def no_cache_html(request: Request, call_next):
    """HTML не кэшируется, чтобы не показывать устаревшие данные."""
    response = await call_next(request)
    content_type = response.headers.get("content-type", "")
    if content_type.startswith("text/html"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
    return response


# ---------- Ограничение служебных адресов по IP ----------
@app.middleware("http")
async def restrict_service_paths(request: Request, call_next):
    """Документация API и метрики доступны только с разрешённых адресов."""
    path = request.url.path
    protected = (
        path in ("/docs", "/redoc", "/openapi.json")
        or path.startswith("/docs/")
        or path == "/metrics"
    )
    if protected:
        allowed = {ip.strip() for ip in settings.docs_allowed_ips.split(",") if ip.strip()}
        host = request.client.host if request.client else ""
        if host not in allowed and host != "testclient":
            from fastapi.responses import PlainTextResponse

            return PlainTextResponse("Доступ ограничен", status_code=403)
    return await call_next(request)


# ---------- Метрики ----------
@app.middleware("http")
async def metrics_middleware(request: Request, call_next):
    """Счётчик запросов и гистограмма длительности (кроме /metrics и /static)."""
    path = request.url.path
    if path.startswith("/static") or path == "/metrics":
        return await call_next(request)
    method = request.method
    with REQUEST_LATENCY.labels(method=method, endpoint=path).time():
        response = await call_next(request)
    REQUEST_COUNT.labels(method=method, endpoint=path, status=str(response.status_code)).inc()
    return response


app.mount("/metrics", make_asgi_app())
import os as _os
_static_dir = str(settings.static_dir)
_os.makedirs(_static_dir, exist_ok=True)
from fastapi.staticfiles import StaticFiles
app.mount("/static", StaticFiles(directory=_static_dir), name="static")


# ---------- Роутеры ----------
app.include_router(auth.router)
app.include_router(auth.users_router)
app.include_router(auth.roles_router)
app.include_router(suppliers.router)
app.include_router(batches.router)
app.include_router(batches.lab_router)
app.include_router(batches.drafts_router)
app.include_router(documents.router)
app.include_router(settlements.router)
app.include_router(reports.router)
app.include_router(norms.router)
app.include_router(production.router)
app.include_router(integrations.router)
app.include_router(integrations.log_router)
app.include_router(audit.router)
app.include_router(ui.router)

from app.routers import exports as exports_router  # noqa: E402
from app.routers import scales as scales_router  # noqa: E402
from app.routers import ui_extra  # noqa: E402

app.include_router(exports_router.router)
app.include_router(scales_router.router)
app.include_router(ui_extra.extra_router)

from app.routers import ui_tools  # noqa: E402
app.include_router(ui_tools.tools_router)


# ---------- Обработчики исключений ----------
@app.exception_handler(IntegrityError)
async def integrity_handler(request: Request, exc: IntegrityError):
    return JSONResponse(status_code=409, content={"message": "Нарушение уникальности данных"})


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    return JSONResponse(status_code=exc.status_code, content={"message": str(exc.detail)}, headers=exc.headers)


from fastapi.exceptions import RequestValidationError


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError):
    try:
        errors = exc.errors()
    except Exception:  # noqa: BLE001 — защита от несовместимой версии
        errors = []
    simplified = [
        {"loc": ".".join(str(p) for p in err.get("loc", ())), "msg": err.get("msg", ""), "type": err.get("type", "")}
        for err in errors
    ]
    return JSONResponse(status_code=422, content={"message": "Ошибка валидации", "errors": simplified})


@app.exception_handler(Exception)
async def unhandled_handler(request: Request, exc: Exception):
    error_id = str(uuid.uuid4())
    logger.exception("Необработанная ошибка [%s] %s %s", error_id, request.method, request.url.path)
    return JSONResponse(status_code=500, content={"message": "Внутренняя ошибка сервера", "error_id": error_id})


# ---------- Health / root ----------
@app.get("/health", tags=["Сервис"], summary="Проверка работоспособности")
async def health():
    """Проверка БД: {status, db}."""
    return {"status": "ok", "db": await ping()}


@app.get("/", include_in_schema=False)
async def root():
    """Перенаправление на веб-интерфейс."""
    from fastapi.responses import RedirectResponse
    return RedirectResponse(url="/ui")