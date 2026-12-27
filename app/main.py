import os
from contextlib import asynccontextmanager
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.routes import router
from app.api.v1.shared import resolve_scoped_company_id
from app.config import get_cors_origins, settings
from app.db.models import Company, Tenant
from app.db.reset import seed_demo_if_empty
from app.db.session import get_db, init_db
from app.ingestion.compatibility import get_compatibility_matrix
from app.ingestion.otlp_handler import (
    MAX_PAYLOAD_SIZE_BYTES,
    IngestionError,
    process_otlp_http_bytes,
)
from app.ingestion.rate_limit import check_ingest_rate_limit
from app.ingestion.redaction import sanitize_for_logging
from app.ingestion.worker import default_ingestion_queue, should_process_async
from app.security.audit import record_audit_log
from app.security.auth import (
    AuthenticatedContext,
    Role,
    check_public_demo_write_access,
    ensure_organization,
    require_roles,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize database schema and optional idempotent demo seed on startup."""
    init_db()
    if settings.SEED_DEMO_ON_EMPTY:
        seed_demo_if_empty()
    yield


app = FastAPI(
    title=settings.PROJECT_NAME,
    description=settings.PROJECT_SLOGAN,
    version=settings.VERSION,
    docs_url="/api/docs",
    lifespan=lifespan,
)

_cors_origins = get_cors_origins()
if _cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_credentials=(_cors_origins != ["*"]),
        allow_methods=["*"],
        allow_headers=["*"],
    )


@app.middleware("http")
async def public_demo_readonly_middleware(request: Request, call_next):
    if settings.PUBLIC_DEMO_READONLY and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        db_provider = app.dependency_overrides.get(get_db, get_db)
        db_gen = db_provider()
        db = next(db_gen)
        try:
            blocked = check_public_demo_write_access(request, db)
            if blocked is not None:
                return blocked
        finally:
            try:
                next(db_gen, None)
            except Exception:
                db.close()
    return await call_next(request)


@app.get("/health")
def health_check(db: Session = Depends(get_db)):
    """Readiness & liveness check verifying FastAPI and database connectivity."""
    try:
        db.execute(text("SELECT 1"))
        return {
            "status": "ok",
            "database": "ok",
            "version": settings.VERSION,
            "mode": "public_demo_readonly" if settings.PUBLIC_DEMO_READONLY else "standard",
        }
    except SQLAlchemyError as exc:
        return JSONResponse(
            status_code=503,
            content={
                "status": "degraded",
                "database": "unavailable",
                "detail": sanitize_for_logging(str(exc)),
            },
        )

# Mount static assets & Jinja2 template engine
_ui_dir = os.path.join(os.path.dirname(__file__), "ui")
static_dir = os.path.join(_ui_dir, "static")
templates_dir = os.path.join(_ui_dir, "templates")

if os.path.exists(static_dir):
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

templates = Jinja2Templates(directory=templates_dir)

app.include_router(router)


@app.post("/v1/traces")
async def otlp_traces_endpoint(
    request: Request,
    background_tasks: BackgroundTasks,
    ctx: AuthenticatedContext = Depends(require_roles(Role.ADMIN, Role.AUDITOR, Role.INGEST_KEY)),
    db: Session = Depends(get_db),
):
    """
    Standard OpenTelemetry OTLP HTTP/JSON trace ingestion endpoint.
    Enforces rate limiting, computes pre-redaction SHA-256 digest of exact raw payload bytes,
    scrubs secrets/PII before storage, and routes large batches to async background processing (202).
    """
    check_ingest_rate_limit(ctx)
    raw_bytes = await request.body()
    content_type = request.headers.get("content-type", "application/json")
    company_id = request.headers.get("x-company-id") or request.query_params.get("company_id")
    if company_id:
        try:
            company_id = resolve_scoped_company_id(db, company_id, ctx)
        except HTTPException as exc:
            return JSONResponse(status_code=exc.status_code, content={"error": exc.detail, "status": "FAILED"})

    ct_clean = content_type.split(";")[0].strip().lower()
    is_json_ct = ct_clean in ["application/json", "application/x-json", "text/json", ""]
    max_otlp_bytes = min(MAX_PAYLOAD_SIZE_BYTES, settings.MAX_UPLOAD_BYTES)
    if (
        is_json_ct
        and len(raw_bytes) <= max_otlp_bytes
        and should_process_async(raw_bytes)
    ):
        effective_company_id = company_id
        if not effective_company_id:
            first_comp = db.query(Company).filter(Company.org_id == ctx.org_id).first()
            if first_comp:
                effective_company_id = first_comp.id
            else:
                ensure_organization(db, ctx.org_id)
                t = Tenant(name=f"Default Tenant ({ctx.org_id})")
                db.add(t)
                db.flush()
                c = Company(org_id=ctx.org_id, tenant_id=t.id, name="OTLP Ingestion Target")
                db.add(c)
                db.commit()
                db.refresh(c)
                effective_company_id = c.id

        queued = default_ingestion_queue.enqueue_ingestion(
            background_tasks=background_tasks,
            engine=db.get_bind(),
            db=db,
            raw_bytes=raw_bytes,
            content_type=content_type,
            org_id=ctx.org_id,
            company_id=effective_company_id,
            project_id=None,
            filename="otlp_traces.json",
            actor_ctx=ctx,
        )
        return JSONResponse(status_code=202, content=queued)

    try:
        res = process_otlp_http_bytes(
            db,
            raw_bytes,
            content_type=content_type,
            company_id=company_id,
            org_id=ctx.org_id,
        )
        red_summary = res.redaction_summary or {"redacted_field_count": 0, "redaction_categories": []}
        record_audit_log(
            db,
            ctx,
            action="INGEST_TELEMETRY",
            resource_type="payload_provenance",
            resource_id=str(company_id or (res.trace_ids[0] if res.trace_ids else "otlp")),
            payload_sha256=res.payload_hash,
            details={
                "traces_count": res.traces_count,
                "spans_count": res.spans_count,
                "redacted_field_count": red_summary.get("redacted_field_count", 0),
            },
        )
        return JSONResponse(status_code=200, content=res.to_dict())
    except IngestionError as ie:
        return JSONResponse(
            status_code=ie.status_code,
            content={"error": sanitize_for_logging(ie.message), "status": "FAILED"},
        )
    except Exception as exc:
        return JSONResponse(
            status_code=500,
            content={"error": f"Internal ingestion error: {sanitize_for_logging(str(exc))}", "status": "FAILED"},
        )


@app.get("/v1/compatibility")
def get_otlp_compatibility_matrix():
    """
    Returns the OpenTelemetry GenAI integration compatibility matrix.
    """
    return get_compatibility_matrix()


@app.get("/")
def serve_landing_page(request: Request):
    """Serves Experience A: The Public Marketing Landing Page."""
    landing_path = os.path.join(templates_dir, "landing.html")
    if os.path.exists(landing_path):
        return templates.TemplateResponse(
            request=request,
            name="landing.html",
            context={
                "active_page": "landing",
                "demo_video_url": settings.DEMO_VIDEO_URL,
                "demo_audio_url": settings.DEMO_AUDIO_URL,
            },
        )
    index_path = os.path.join(templates_dir, "index.html")
    if os.path.exists(index_path):
        return templates.TemplateResponse(
            request=request,
            name="index.html",
            context={
                "demo_video_url": settings.DEMO_VIDEO_URL,
                "demo_audio_url": settings.DEMO_AUDIO_URL,
            },
        )
    return {
        "name": settings.PROJECT_NAME,
        "slogan": settings.PROJECT_SLOGAN,
        "version": settings.VERSION,
        "docs_url": "/api/docs",
    }


@app.get("/product")
def serve_product_page(request: Request):
    return templates.TemplateResponse(request=request, name="product.html", context={"active_page": "product"})


@app.get("/capabilities")
def serve_capabilities_page(request: Request):
    return templates.TemplateResponse(request=request, name="capabilities.html", context={"active_page": "capabilities"})


@app.get("/how-it-works")
def serve_how_it_works_page(request: Request):
    return templates.TemplateResponse(request=request, name="how_it_works.html", context={"active_page": "how_it_works"})


@app.get("/trust")
def serve_trust_page(request: Request):
    return templates.TemplateResponse(request=request, name="trust.html", context={"active_page": "trust"})


@app.get("/docs")
@app.get("/docs-hub")
def serve_docs_hub(request: Request):
    return templates.TemplateResponse(request=request, name="docs.html", context={"active_page": "docs"})


@app.get("/get-started")
def serve_get_started_page(request: Request):
    return templates.TemplateResponse(request=request, name="get_started.html", context={"active_page": "get_started"})


@app.get("/cockpit")
def serve_legacy_cockpit(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "demo_video_url": settings.DEMO_VIDEO_URL,
            "demo_audio_url": settings.DEMO_AUDIO_URL,
        },
    )


@app.get("/app")
@app.get("/app/{full_path:path}")
def serve_application_workspace(full_path: str = ""):
    path = os.path.join(templates_dir, "app.html")
    if os.path.exists(path):
        return FileResponse(path, media_type="text/html")
    index_path = os.path.join(templates_dir, "index.html")
    return FileResponse(index_path, media_type="text/html")


@app.get("/api/info")
def root_info():
    return {
        "name": settings.PROJECT_NAME,
        "slogan": settings.PROJECT_SLOGAN,
        "version": settings.VERSION,
        "docs_url": "/api/docs",
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
