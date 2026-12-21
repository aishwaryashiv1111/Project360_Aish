import logging
import os

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import models  # noqa: F401  (register tables)
from .config import settings
from .db import Base, SessionLocal, engine, ensure_columns
from .routers import auth, billing, crm, exports, finance, ops, platform, pmo, sales, sso, timesheets
from .services import controls, crm_service, sales_service, sow_service  # noqa: F401  (register event handlers)

logging.basicConfig(level=logging.INFO)
_api_docs = settings.environment != "production"  # no API docs or schema on a production instance
app = FastAPI(title="Project 360 API", version="1.0.0", redoc_url=None,
              docs_url="/api/docs" if _api_docs else None, openapi_url="/api/openapi.json" if _api_docs else None,
              description="Sandhata Lead-to-Cash platform: CRM, PMO, SOW, PO, forecast, timesheet reconciliation, invoicing and reporting.")
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])

for r in [exports.router, exports.bill_to_router, auth.router, auth.users, crm.router, pmo.router, timesheets.router, timesheets.employees_router, timesheets.holidays_router,
          timesheets.leaves_router, timesheets.roster_crud, timesheets.jobcode_crud, billing.router, platform.reports,
          platform.integrations, platform.admin, platform.entities_router, platform.fx_router, platform.ratecard_router,
          sales.router, sales.hooks,
          ops.router, ops.hooks, ops.budgets_router, sso.router, finance.router]:
    app.include_router(r, prefix="/api")
app.include_router(sales.rules_router, prefix="/api", dependencies=[Depends(sales.follow_ups_on)])
app.include_router(sales.comms_router, prefix="/api")  # each route checks CONVERSATIONS=on
app.include_router(sales.templates_router, prefix="/api", dependencies=[Depends(sales.conversations_on)])


def check_production_config():
    """Refuse to start a production instance with development defaults."""
    if settings.environment != "production":
        return
    problems = []
    known = ("dev-only-change-me", "replace-with-a-long-random-string-at-least-32-chars")  # defaults and .env.example
    if settings.jwt_secret in known or len(settings.jwt_secret) < 32:
        problems.append("JWT_SECRET must be a random string of at least 32 characters")
    if settings.seed_demo:
        problems.append("SEED_DEMO must be false (demo users have a published password)")
    if "*" in settings.cors_origins:
        problems.append("CORS_ORIGINS must list the app's own address, not *")
    if settings.database_url.startswith("sqlite"):
        problems.append("DATABASE_URL must point to PostgreSQL")
    if problems:
        raise RuntimeError("Unsafe production configuration: " + "; ".join(problems))


def bootstrap_admin():
    """First start of an empty production database: create the admin from ADMIN_EMAIL / ADMIN_PASSWORD."""
    from .models import User
    from .security import hash_password
    if not (settings.admin_email and settings.admin_password):
        return
    with SessionLocal() as db:
        if not db.query(User).filter(User.email == settings.admin_email.lower()).first():
            db.add(User(email=settings.admin_email.lower(), name="Administrator", role="admin", title="Administrator",
                        password_hash=hash_password(settings.admin_password)))
            db.commit()


@app.middleware("http")
async def security_headers(request, call_next):
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if settings.environment == "production":
        resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    if not request.url.path.startswith("/api/docs"):  # Swagger UI loads its assets from a CDN
        resp.headers.setdefault("Content-Security-Policy", "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
                                "style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'")
    return resp


@app.on_event("startup")
def startup():
    check_production_config()
    Base.metadata.create_all(engine)
    added = ensure_columns()
    if added:
        logging.getLogger("p360").info("Database upgraded, added columns: %s", ", ".join(added))
    from .seed import seed, seed_sales_reference
    with SessionLocal() as db:
        if settings.seed_demo:
            seed(db)
        seed_sales_reference(db, demo=settings.seed_demo)  # also upgrades an existing database
        from .seed import seed_target_reference
        seed_target_reference(db, demo=settings.seed_demo)
    bootstrap_admin()
    from . import scheduler
    scheduler.start()


@app.get("/api/health")
def health():
    return {"status": "ok", "zoho_mode": settings.zoho_mode, "telephony_mode": settings.telephony_mode,
            "whatsapp_mode": settings.whatsapp_mode, "db": settings.database_url.split(":")[0]}


def ui_file(dist: str, path: str) -> str:
    """The file under dist for a UI path, or index.html (SPA routes). Never a file outside dist."""
    root = os.path.realpath(dist)
    f = os.path.realpath(os.path.join(root, path))
    if path and os.path.commonpath([root, f]) == root and os.path.isfile(f):
        return f
    return os.path.join(root, "index.html")


# Development and Codespaces: serve the built React app (frontend/dist) when present, so one port runs everything.
# The Docker images serve the UI from the frontend container (nginx) instead.
DIST = os.getenv("FRONTEND_DIST", os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "dist"))
if os.path.isdir(DIST):
    app.mount("/assets", StaticFiles(directory=os.path.join(DIST, "assets")), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            from fastapi import HTTPException
            raise HTTPException(404, "Not found")
        return FileResponse(ui_file(DIST, path))
