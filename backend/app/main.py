import logging
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import models  # noqa: F401  (register tables)
from .config import settings
from .db import Base, SessionLocal, engine, ensure_columns
from .routers import auth, billing, crm, platform, pmo, sales, timesheets
from .services import crm_service, sales_service, sow_service  # noqa: F401  (register event handlers)

logging.basicConfig(level=logging.INFO)
app = FastAPI(title="Project 360 API", version="1.0.0", docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None,
              description="Sandhata Lead-to-Cash platform: CRM, PMO, SOW, PO, forecast, timesheet reconciliation, invoicing and reporting.")
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])

for r in [auth.router, auth.users, crm.router, pmo.router, timesheets.router, timesheets.employees_router, timesheets.holidays_router,
          timesheets.leaves_router, timesheets.roster_crud, timesheets.jobcode_crud, billing.router, platform.reports,
          platform.integrations, platform.admin, platform.entities_router, platform.fx_router, platform.ratecard_router,
          sales.router, sales.hooks, sales.templates_router, sales.rules_router]:
    app.include_router(r, prefix="/api")


@app.on_event("startup")
def startup():
    Base.metadata.create_all(engine)
    added = ensure_columns()
    if added:
        logging.getLogger("p360").info("Database upgraded, added columns: %s", ", ".join(added))
    from .seed import seed, seed_sales_reference
    with SessionLocal() as db:
        if settings.seed_demo:
            seed(db)
        seed_sales_reference(db, demo=settings.seed_demo)  # also upgrades an existing database


@app.get("/api/health")
def health():
    return {"status": "ok", "zoho_mode": settings.zoho_mode, "telephony_mode": settings.telephony_mode,
            "whatsapp_mode": settings.whatsapp_mode, "db": settings.database_url.split(":")[0]}


# Serve the built React app (frontend/dist) when present, so one container/port runs everything.
DIST = os.getenv("FRONTEND_DIST", os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "dist"))
if os.path.isdir(DIST):
    app.mount("/assets", StaticFiles(directory=os.path.join(DIST, "assets")), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            from fastapi import HTTPException
            raise HTTPException(404, "Not found")
        f = os.path.normpath(os.path.join(DIST, path))
        if not f.startswith(os.path.normpath(DIST)):
            f = ""
        return FileResponse(f if path and os.path.isfile(f) else os.path.join(DIST, "index.html"))
