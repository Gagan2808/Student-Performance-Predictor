"""FastAPI application factory.

Run locally:   python -m student_platform.launcher start      (or start.bat on Windows)
Production:    uvicorn student_platform.main:app --host 0.0.0.0 --port $PORT
"""

from __future__ import annotations

import hashlib
import logging
import os
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__, app_settings, ml_service
from .db import get_db, init_db
from .logging_setup import configure_logging
from .monitoring import metrics
from .routers import admin, ai, apps, auth, notifications, student
from .settings import get_settings

STATIC_DIR = Path(__file__).resolve().parent / "static"
# Files the service worker keeps for offline start-up. Only public static files: never API responses.
PWA_SHELL = [
    "css/app.css",
    "js/app.js",
    "js/charts.js",
    "js/pwa.js",
    "favicon.svg",
    "icons/icon-192.png",
    "icons/icon-512.png",
    "offline.html",
    "js/offline.js",
    "js/ai.js",  # AI Brain add-on
    "css/ai.css",
]


def static_fingerprint() -> str:
    """Hash of the website's files; a new value makes installed copies offer an update."""
    digest = hashlib.sha256()
    for name in ["index.html", "manifest.webmanifest", "sw.js", *PWA_SHELL]:
        path = STATIC_DIR / name
        if path.exists():
            digest.update(name.encode() + path.read_bytes())
    return digest.hexdigest()[:16]


UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
log = logging.getLogger("student_platform")

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; font-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'; "
    "object-src 'none'"
)


class ConfigurationError(RuntimeError):
    pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    settings = get_settings()
    for problem in settings.problems:
        log.warning("Configuration: %s", problem)
    if settings.is_production and any("SECRET_KEY" in p for p in settings.problems):
        raise ConfigurationError("Refusing to start in production without a strong SECRET_KEY.")
    init_db()
    bootstrap_admin()
    ml_service.get_models()  # load (or train once) before the first request
    log.info(
        "Student Platform %s started (%s, %s)",
        __version__,
        settings.env,
        "SQLite" if settings.is_sqlite else "PostgreSQL",
    )
    yield
    log.info("Student Platform stopped")


def bootstrap_admin() -> None:
    """Create the first administrator from INITIAL_ADMIN_EMAIL / INITIAL_ADMIN_PASSWORD (host secrets).

    For cloud hosts without a terminal. Does nothing once any administrator exists.
    """
    email = os.environ.get("INITIAL_ADMIN_EMAIL", "").strip().lower()
    password = os.environ.get("INITIAL_ADMIN_PASSWORD", "")
    if not email or not password:
        return
    from email_validator import EmailNotValidError, validate_email

    from .db import session_scope
    from .models import User
    from .security import hash_password, password_problems

    with session_scope() as db:
        if db.query(User).filter_by(role="admin").count():
            return
        try:
            email = validate_email(email, check_deliverability=False).normalized.lower()
        except EmailNotValidError as exc:
            log.error("INITIAL_ADMIN_EMAIL is not a valid email address: %s", exc)
            return
        problems = password_problems(password, email)
        if problems:
            log.error("INITIAL_ADMIN_PASSWORD rejected: %s", " ".join(problems))
            return
        user = db.query(User).filter_by(email=email).first()
        if user:
            user.role, user.is_active = "admin", True
        else:
            db.add(User(email=email, full_name="Administrator", password_hash=hash_password(password), role="admin"))
    log.warning("Created the first administrator (%s). Remove INITIAL_ADMIN_PASSWORD from the host settings.", email)


def _friendly_validation(exc: RequestValidationError) -> str:
    parts = []
    for err in exc.errors():
        field = ".".join(str(p) for p in err.get("loc", []) if p not in ("body", "query", "path"))
        msg = err.get("msg", "invalid value").removeprefix("Value error, ")
        parts.append(f"{field.replace('_', ' ')}: {msg}" if field else msg)
    return "Please check: " + "; ".join(parts)


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Student Performance Platform",
        version=__version__,
        lifespan=lifespan,
        docs_url=None if settings.is_production else "/api/docs",
        redoc_url=None,
        openapi_url=None if settings.is_production else "/api/openapi.json",
    )

    @app.middleware("http")
    async def guard_and_observe(request: Request, call_next):
        request_id = uuid.uuid4().hex[:12]
        start = time.perf_counter()
        path = request.url.path

        # CSRF protection for the cookie-based session: state-changing API calls must come from
        # our own JavaScript (custom header) and, when the browser sends an Origin, from our origin.
        if request.method in UNSAFE_METHODS and path.startswith("/api/"):
            origin = request.headers.get("origin")
            if request.headers.get("x-requested-with") != "XMLHttpRequest" or (
                origin and urlparse(origin).netloc != request.headers.get("host")
            ):
                return JSONResponse({"detail": "Request blocked (missing or invalid CSRF header)."}, status_code=403)

        try:
            response = await call_next(request)
        except Exception:
            log.exception("Unhandled error on %s %s (request %s)", request.method, path, request_id)
            response = JSONResponse(
                {"detail": f"Something went wrong on our side. Reference: {request_id}"}, status_code=500
            )
        duration = (time.perf_counter() - start) * 1000
        metrics.record(response.status_code, duration)
        if response.status_code >= 500:
            log.error(
                "%s %s -> %s (%.0f ms, request %s)", request.method, path, response.status_code, duration, request_id
            )
        elif duration > 1000:
            log.warning("Slow request %s %s took %.0f ms", request.method, path, duration)

        response.headers["X-Request-ID"] = request_id
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        if settings.cookie_secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response

    index_html = (
        (STATIC_DIR / "index.html")
        .read_text(encoding="utf-8")
        .replace('href="/static/css/', f'href="/v/{static_fingerprint()}/static/css/')
        .replace('src="/static/js/', f'src="/v/{static_fingerprint()}/static/js/')
    )

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_request: Request, exc: RequestValidationError):
        return JSONResponse({"detail": _friendly_validation(exc)}, status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def http_handler(request: Request, exc: StarletteHTTPException):
        if exc.status_code == 404 and not request.url.path.startswith("/api/"):
            return HTMLResponse(index_html, headers={"Cache-Control": "no-cache"})  # the app shows its own 404
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)

    @app.get("/api/health", tags=["system"])
    def health(db: Session = Depends(get_db)):
        checks = {}
        try:
            db.execute(text("SELECT 1"))
            checks["database"] = "ok"
        except Exception:
            log.exception("Health check: database unavailable")
            checks["database"] = "error"
        try:
            ml_service.get_models()
            checks["model"] = "ok"
        except Exception:
            log.exception("Health check: model unavailable")
            checks["model"] = "error"
        ok = all(v == "ok" for v in checks.values())
        return JSONResponse(
            {"status": "ok" if ok else "error", "version": __version__, **checks}, status_code=200 if ok else 503
        )

    @app.get("/api/public-config", tags=["system"])
    def public_config(db: Session = Depends(get_db)):
        s = app_settings.get_all(db)
        return {
            "registration_open": s["registration_open"],
            "announcement": s["announcement"],
            "email_enabled": get_settings().email_enabled,
            "environment": get_settings().env,
        }

    app.include_router(auth.router)
    app.include_router(student.router)
    app.include_router(admin.router)
    app.include_router(apps.router)
    app.include_router(apps.admin)
    app.include_router(notifications.router)
    app.include_router(ai.router)  # AI Brain add-on (separate routes under /api/ai)

    fingerprint = static_fingerprint()
    sw_source = (STATIC_DIR / "sw.js").read_text(encoding="utf-8").replace("__VERSION__", fingerprint)

    @app.get("/sw.js", include_in_schema=False)
    def service_worker():
        # Served from the site root so it controls the whole site; always revalidated so updates are noticed.
        return Response(
            sw_source,
            media_type="text/javascript",
            headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
        )

    @app.get("/manifest.webmanifest", include_in_schema=False)
    def manifest():
        return FileResponse(
            STATIC_DIR / "manifest.webmanifest",
            media_type="application/manifest+json",
            headers={"Cache-Control": "no-cache"},
        )

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    # Versioned copy of the same files: every website update changes the address of its scripts and styles,
    # so phones, browsers and installed apps can never keep running an old cached script.
    app.mount(f"/v/{fingerprint}/static", StaticFiles(directory=STATIC_DIR), name="static-versioned")

    @app.get("/", include_in_schema=False)
    def index():
        return HTMLResponse(index_html, headers={"Cache-Control": "no-cache"})

    return app


app = create_app()
