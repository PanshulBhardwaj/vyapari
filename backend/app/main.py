import logging

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.config import get_settings
from app.db import get_db
from app.deps import require_platform_admin
from app.models import Invoice, Organization, User
from app.routers import analytics, auth, billing, gst, invoices, organizations, vendors
from app.security import rate_limiter
from app.services.llm import active_provider

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("vyaparai")
settings = get_settings()

app = FastAPI(title="VyaparAI API", version="1.0.0",
              docs_url=None if settings.is_production else "/api/docs", redoc_url=None, openapi_url=None if settings.is_production else "/api/openapi.json")

app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
                   allow_methods=["GET", "POST", "PATCH", "DELETE"], allow_headers=["Authorization", "Content-Type", "X-Org-Id", "Idempotency-Key"])


@app.middleware("http")
async def guard(request: Request, call_next):
    cl = request.headers.get("content-length")
    if cl and cl.isdigit() and int(cl) > settings.max_request_bytes:
        return JSONResponse({"detail": "Request too large"}, status_code=413)
    ip = request.client.host if request.client else "unknown"
    if request.url.path.startswith("/api/") and not rate_limiter.hit(f"global:{ip}", settings.rate_limit_default_per_minute):
        return JSONResponse({"detail": "Too many requests"}, status_code=429)
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if settings.is_production:
        response.headers.setdefault("Strict-Transport-Security", "max-age=63072000; includeSubDomains")
    return response


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=getattr(exc, "headers", None))


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    errors = [{"field": ".".join(str(p) for p in e.get("loc", [])[1:]), "message": e.get("msg", "Invalid value")} for e in exc.errors()]
    return JSONResponse({"detail": "Some fields are invalid", "errors": errors}, status_code=422)


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse({"detail": "Something went wrong. Please try again."}, status_code=500)


P = settings.api_prefix
for r in (auth.router, auth.security_router, organizations.router, invoices.router, invoices.files_router, gst.router, vendors.router,
          analytics.router, analytics.assistant_router, analytics.audit_router, billing.router):
    app.include_router(r, prefix=P)


@app.on_event("startup")
def recover_interrupted_jobs():
    """In-process jobs die when the dev server restarts (e.g. --reload). Re-queue anything left mid-way.
    With Celery, unfinished tasks are redelivered by the broker instead (acks_late)."""
    if settings.use_celery or settings.app_env == "test":
        return
    try:
        from app.db import SessionLocal
        from app.jobs import enqueue_invoice
        from app.models import InvoiceStatus

        db = SessionLocal()
        ids = [str(i) for i in db.scalars(select(Invoice.id).where(Invoice.status.in_([InvoiceStatus.uploaded, InvoiceStatus.processing]))).all()]
        db.close()
        for i in ids:
            enqueue_invoice(i)
        if ids:
            log.info("Re-queued %d interrupted invoice job(s)", len(ids))
    except Exception:
        log.exception("Could not recover interrupted jobs")


@app.get(f"{P}/health")
def health():
    return {"status": "ok", "llm_provider": active_provider(), "demo_mode": settings.demo_mode}


@app.get(f"{P}/admin/stats")
def admin_stats(_: User = Depends(require_platform_admin), db: Session = Depends(get_db)):
    """Platform-administrator only. Aggregate counts, no tenant data."""
    return {"users": db.scalar(select(func.count()).select_from(User)), "organizations": db.scalar(select(func.count()).select_from(Organization)),
            "invoices": db.scalar(select(func.count()).select_from(Invoice))}
