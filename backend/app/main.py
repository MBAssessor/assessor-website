import logging
import re
import time
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import inspect, text

from .api.v1.endpoints.ops import public_readiness
from .api.v1.router import api_router
from .core.config import settings
from .core.logging import clear_request_context, set_request_context, setup_logging
from .core.request_body_limit import RequestBodyLimitMiddleware
from .core.security_hardening import hit_rate_limit
from .db.session import Base, engine
from .db.startup_bootstrap import bootstrap_development_schema, require_preparation_review_only
from . import models as _models  # noqa: F401
from .workers.em_vartai_sync_job import EmVartaiSyncSchedulerHandle, start_em_vartai_sync_scheduler
from .workers.remote_poll_scheduler import RemotePollSchedulerHandle, start_remote_poll_scheduler

setup_logging(level=settings.LOG_LEVEL, fmt=settings.LOG_FORMAT)
logger = logging.getLogger(__name__)

app = FastAPI(title="Assessor API", version="0.1.0", debug=False)
app.state.remote_poll_scheduler = None
app.state.em_vartai_sync_scheduler = None


def _cors_origins() -> list[str]:
    raw = (settings.CORS_ALLOW_ORIGINS or "").strip()
    if raw:
        return [origin.strip() for origin in raw.split(",") if origin.strip()]

    if settings.ENV.lower() == "dev":
        return ["http://localhost:5173"]
    # Prod fallback: no wildcard with credentials, no implicit cross-origin.
    return []


app.add_middleware(
    RequestBodyLimitMiddleware,
    max_bytes=settings.REQUEST_BODY_MAX_BYTES,
    route_limits={
        ("POST", "/api/auth/login"): settings.LOGIN_REQUEST_BODY_MAX_BYTES,
    },
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_credentials=settings.CORS_ALLOW_CREDENTIALS,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix="/api")


_SUBMISSIONS_CREATE_RE = re.compile(r"^/api/orders/\d+/submissions$")
_DOWNLOAD_RE = re.compile(
    r"^/api/(documents/\d+/download|submissions/\d+/artifacts/.+|admin/inbound_messages/\d+/attachments/\d+/content|record-templates/[^/]+/attachments/[^/]+/content|admin/draft_documents/[^/]+/register_original)$"
)
# Classify the route shape, leaving integer validation to FastAPI. Its accepted
# integer spellings include +1, so digits-only matching would bypass guards.
_RECORD_ATTACHMENT_CONTENT_RE = re.compile(r"^/api/record-templates/[^/]+/attachments/[^/]+/content$")
_DOCUMENT_REGISTER_ORIGINAL_RE = re.compile(r"^/api/admin/draft_documents/[^/]+/register_original$")


@app.middleware("http")
async def request_context_middleware(request: Request, call_next):
    request_id = str(uuid4())
    started = time.perf_counter()
    request.state.request_id = request_id
    set_request_context(
        request_id=request_id,
        user_id=None,
        path=request.url.path,
        method=request.method,
    )
    response = None
    try:
        response = await call_next(request)
        return response
    except Exception:
        duration_ms = int((time.perf_counter() - started) * 1000)
        logger.exception(
            "http_request_error",
            extra={
                "status_code": 500,
                "duration_ms": duration_ms,
            },
        )
        raise
    finally:
        if response is not None:
            duration_ms = int((time.perf_counter() - started) * 1000)
            logger.info(
                "http_request_completed",
                extra={
                    "status_code": int(response.status_code),
                    "duration_ms": duration_ms,
                },
            )
        clear_request_context()
        if response is not None:
            response.headers["X-Request-Id"] = request_id


@app.middleware("http")
async def security_guard_middleware(request: Request, call_next):
    path = request.url.path
    method = request.method.upper()
    ip = request.client.host if request.client else "unknown"
    session_token = request.cookies.get("assessor_session")
    user_key = session_token or ip

    # Rate limits (single-server in-memory)
    if method == "POST" and path == "/api/auth/login":
        if hit_rate_limit(
            bucket=f"login:{ip}",
            limit=settings.RATE_LIMIT_LOGIN_LIMIT,
            window_seconds=settings.RATE_LIMIT_LOGIN_WINDOW_SECONDS,
        ):
            return JSONResponse(status_code=429, content={"detail": "Rate limit exceeded"})

    if method == "POST" and _SUBMISSIONS_CREATE_RE.match(path):
        if hit_rate_limit(
            bucket=f"submissions:{user_key}",
            limit=settings.RATE_LIMIT_SUBMISSIONS_LIMIT,
            window_seconds=settings.RATE_LIMIT_SUBMISSIONS_WINDOW_SECONDS,
        ):
            return JSONResponse(status_code=429, content={"detail": "Rate limit exceeded"})

    if method == "POST" and path == "/api/accounting/export":
        if hit_rate_limit(
            bucket=f"accounting_export:{user_key}",
            limit=settings.RATE_LIMIT_ACCOUNTING_EXPORT_LIMIT,
            window_seconds=settings.RATE_LIMIT_ACCOUNTING_EXPORT_WINDOW_SECONDS,
        ):
            return JSONResponse(status_code=429, content={"detail": "Rate limit exceeded"})

    if method == "GET" and _DOWNLOAD_RE.match(path):
        if not session_token:
            return JSONResponse(status_code=401, content={"detail": "Auth required"})
        if hit_rate_limit(
            bucket=f"download:{user_key}",
            limit=settings.RATE_LIMIT_DOWNLOAD_LIMIT,
            window_seconds=settings.RATE_LIMIT_DOWNLOAD_WINDOW_SECONDS,
        ):
            return JSONResponse(status_code=429, content={"detail": "Rate limit exceeded"})

    response = await call_next(request)

    # Security headers
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    csp = "default-src 'self'; frame-ancestors 'none';"
    if (_DOCUMENT_REGISTER_ORIGINAL_RE.match(path) and response.status_code == 200
            and response.headers.get("content-type", "").split(";", 1)[0].strip() == "application/pdf"):
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["Cache-Control"] = "no-store"
        csp = "default-src 'none'; frame-ancestors 'self'; sandbox"
    elif _RECORD_ATTACHMENT_CONTENT_RE.match(path):
        csp = "default-src 'none'; frame-ancestors 'none'; sandbox"
    elif path in {"/docs", "/redoc"} or path.startswith("/docs/") or path.startswith("/redoc/"):
        csp = (
            "default-src 'self'; frame-ancestors 'none'; "
            "style-src 'self' https://cdn.jsdelivr.net 'unsafe-inline'; "
            "script-src 'self' https://cdn.jsdelivr.net;"
        )
    response.headers["Content-Security-Policy"] = csp
    return response


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    request_id = getattr(request.state, "request_id", str(uuid4()))
    logger.exception("Unhandled server error", extra={"request_id": request_id})
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error", "request_id": request_id},
    )


def _ensure_clients_columns() -> None:
    # Dialect-agnostic guard: keep startup safe on both SQLite and PostgreSQL.
    with engine.begin() as conn:
        insp = inspect(conn)
        if "clients" not in set(insp.get_table_names()):
            return
        col_names = {str(c.get("name")) for c in insp.get_columns("clients")}

        if "country_code" not in col_names:
            conn.execute(text("ALTER TABLE clients ADD COLUMN country_code TEXT"))
        if "postal_code" not in col_names:
            conn.execute(text("ALTER TABLE clients ADD COLUMN postal_code TEXT"))
        if "city" not in col_names:
            conn.execute(text("ALTER TABLE clients ADD COLUMN city TEXT"))


@app.on_event("startup")
def on_startup() -> None:
    require_preparation_review_only(settings)
    # Legacy/dev bootstrap only: canonical PostgreSQL schema must come from SQL
    # migrations, not ORM metadata creation. We still load the canonical model
    # registry first so Base.metadata is deterministic and not populated via
    # endpoint import side effects.
    applied = bootstrap_development_schema(engine, Base.metadata, _ensure_clients_columns, settings)
    if applied:
        logger.warning(
            "dev_db_self_heal_applied",
            extra={"changes_count": len(applied), "changes": applied},
        )
    handle = start_remote_poll_scheduler()
    if isinstance(handle, RemotePollSchedulerHandle):
        app.state.remote_poll_scheduler = handle
    sync_handle = start_em_vartai_sync_scheduler()
    if isinstance(sync_handle, EmVartaiSyncSchedulerHandle):
        app.state.em_vartai_sync_scheduler = sync_handle
    if settings.FX_REFERENCE_ENABLED:
        from .services.customs_fx import refresh_reference

        outcome = refresh_reference()
        if not outcome['ok']:
            logger.warning('fx_reference_daily_check_failed', extra={'reason': outcome['reason']})


@app.on_event("shutdown")
def on_shutdown() -> None:
    handle = getattr(app.state, "remote_poll_scheduler", None)
    if isinstance(handle, RemotePollSchedulerHandle):
        handle.stop(timeout_seconds=5)
        app.state.remote_poll_scheduler = None
    sync_handle = getattr(app.state, "em_vartai_sync_scheduler", None)
    if isinstance(sync_handle, EmVartaiSyncSchedulerHandle):
        sync_handle.stop(timeout_seconds=5)
        app.state.em_vartai_sync_scheduler = None


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/readiness")
def readiness():
    return public_readiness()
