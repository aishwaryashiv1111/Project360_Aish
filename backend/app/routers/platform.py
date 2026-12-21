import csv
import io
import secrets
from datetime import date, timedelta

from fastapi import APIRouter, Body, Depends, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..integrations import zoho
from ..models import (
    AuditLog,
    Deal,
    Entity,
    Event,
    FxRate,
    IntegrationRun,
    Invoice,
    Project,
    RateCard,
    Sow,
    User,
    Webhook,
)
from ..security import audit, current_user, require, strip_cost
from ..services import events, report_service
from ..services.common import get_or_404
from .crud import crud_router

reports = APIRouter(prefix="/reports", tags=["reports"])
integrations = APIRouter(prefix="/integrations", tags=["integrations"])
admin = APIRouter(prefix="/admin", tags=["admin"])

entities_router = crud_router(Entity, "/admin/entities", ["code", "name", "currency", "tax_name", "tax_rate", "invoice_prefix",
                                                          "next_invoice_no", "payment_terms_days", "accounting_system",
                                                          "accounting_tax_code", "accounting_account_code", "accounting_org_id"], ("finance",), ("code", "name"))
fx_router = crud_router(FxRate, "/admin/fx-rates", ["currency", "rate_to_reporting"], ("finance",), ("currency", "rate_to_reporting"))
ratecard_router = crud_router(RateCard, "/rate-cards", ["grade", "role", "location", "currency", "bill_rate_day", "cost_rate_day",
                                                       "valid_from", "valid_to"],
                              ("finance", "pmo"), ("role",), order=RateCard.role, strip=strip_cost)


@ratecard_router.post("/upload")
async def upload_rate_card(file: UploadFile = File(...), db: Session = Depends(get_db), user=Depends(require("finance", "pmo"))):
    """Rate card (.xlsx or CSV): Class, Role, Location, Currency, Day Rate, Valid From, Valid To (E06-S04). Uploading again
    updates rows in place. New rows have no day cost (0, reported as cost_not_set) until Finance adds it."""
    from ..services import forecast_import as fi
    from ..services import reference_upload as ru
    raw = await file.read()
    if len(raw) > fi.MAX_BYTES:
        raise HTTPException(422, "The file is larger than 10 MB.")
    try:
        result = fi.upload_rate_card(db, ru.read_table(raw, file.filename))
    except ru.UploadError as e:
        db.rollback()
        raise HTTPException(422, str(e)) from e
    audit(db, user, "upload", "RateCard", None, {"file": file.filename, "rows": result["rows"], "created": result["created"],
                                                  "updated": result["updated"], "unchanged": result["unchanged"],
                                                  "skipped": len(result["skipped"]), "cost_not_set": result["cost_not_set"]})
    db.commit()
    return result

VIEW = ("management", "finance", "pmo", "sales")
FINANCIAL_ROLES = ("admin", "management", "finance", "pmo")


# ------------------------------------------------------------ reports
@reports.get("/dashboard")
def dashboard(year: int | None = None, db: Session = Depends(get_db), user=Depends(current_user)):
    d = report_service.dashboard(db, year or date.today().year)
    if user.role not in FINANCIAL_ROLES:  # same rule as /reports/pnl: no company financials for sales
        for k in ("revenue_ytd", "cost_ytd", "gross_margin_ytd", "margin_pct_ytd", "unbilled_wip", "margin_pct_incl_unbilled",
                  "revenue_forecast", "receivables", "dso_days", "utilisation_pct"):
            d["kpis"].pop(k, None)
        d.update(monthly=[], top_projects=[], aging=[], restricted=True)
    return d


@reports.get("/monthly")
def monthly(year: int | None = None, db: Session = Depends(get_db), user=Depends(require("management", "finance", "pmo"))):
    return {"currency": settings.reporting_currency, "rows": report_service.monthly(db, year or date.today().year)}


@reports.get("/pnl")
def pnl(year: int | None = None, db: Session = Depends(get_db), user=Depends(require("management", "finance", "pmo"))):
    return report_service.pnl(db, year)


@reports.get("/pipeline")
def pipeline(db: Session = Depends(get_db), user=Depends(require(*VIEW))):
    return report_service.pipeline(db)


@reports.get("/receivables")
def receivables(db: Session = Depends(get_db), user=Depends(require("management", "finance", "pmo"))):
    return report_service.receivables(db)


@reports.get("/export/{name}.csv")
def export_csv(name: str, year: int | None = None, db: Session = Depends(get_db), user=Depends(require("management", "finance", "pmo"))):
    y = year or date.today().year
    rows = {"pnl": lambda: report_service.pnl(db, y)["projects"], "monthly": lambda: report_service.monthly(db, y),
            "pipeline": lambda: report_service.pipeline(db)["stages"], "receivables": lambda: report_service.receivables(db)["invoices"]}
    if name not in rows:
        raise HTTPException(404, "Unknown report")
    data = rows[name]()
    buf = io.StringIO()
    if data:
        w = csv.DictWriter(buf, fieldnames=list(data[0].keys()))
        w.writeheader()
        w.writerows(data)
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f"attachment; filename=project360_{name}_{y}.csv"})


# ------------------------------------------------------------ integrations
@integrations.get("/status")
def status(db: Session = Depends(get_db), user=Depends(current_user)):
    runs = db.query(IntegrationRun).order_by(IntegrationRun.id.desc()).limit(30).all()
    live_ready = bool(settings.zoho_client_id and settings.zoho_client_secret and settings.zoho_refresh_token)
    return {
        "zoho_mode": settings.zoho_mode, "live_credentials_present": live_ready,
        "zoho_people": {"base_url": settings.zoho_people_url},
        "zoho_analytics": {"base_url": settings.zoho_analytics_url, "workspace_set": bool(settings.zoho_analytics_workspace_id),
                           "ctr_view_set": bool(settings.zoho_analytics_ctr_view_id)},
        "runs": [r.to_dict() for r in runs], "event_types": events.EVENT_TYPES,
        "exotel": {"mode": settings.telephony_mode, "subdomain": settings.exotel_subdomain, "caller_id": settings.exotel_caller_id or None,
                   "configured": bool(settings.exotel_api_key and settings.exotel_api_token and settings.exotel_sid and settings.exotel_caller_id),
                   "recording": settings.call_recording, "webhook_token_set": bool(settings.exotel_webhook_token),
                   "callback_url": f"{settings.public_base_url}/api/webhooks/exotel?token=<EXOTEL_WEBHOOK_TOKEN>" if settings.public_base_url else None},
        "whatsapp": {"mode": settings.whatsapp_mode, "graph_version": settings.whatsapp_graph_version,
                     "configured": bool(settings.whatsapp_token and settings.whatsapp_phone_number_id),
                     "app_secret_set": bool(settings.whatsapp_app_secret), "verify_token_set": bool(settings.whatsapp_verify_token),
                     "webhook_url": f"{settings.public_base_url}/api/webhooks/whatsapp" if settings.public_base_url else None},
        "public_base_url": settings.public_base_url or None,
    }


def _client_tables(db: Session) -> dict:
    """The datasets behind the SOW tracker, client timesheet packs and invoice register, for Zoho Analytics dashboards."""
    from ..services import client_outputs as co

    def flat(rows):
        return [{k: (v.isoformat() if isinstance(v, date) else v) for k, v in r.items()} for r in rows]

    last = (date.today().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    packs = []
    for s in db.query(Sow).filter(Sow.status == "Signed"):
        for row in co.timesheet_pack(db, s, last)["detail"]:
            packs.append({"sow_number": s.number, "month": last, **row})
    return {"sow_tracker": flat(co.sow_tracker_rows(db)), "invoice_register": flat(co.invoice_register_rows(db)),
            "timesheet_pack": packs}


@integrations.post("/zoho-analytics/push")
def push_analytics(data: dict = Body(default={}), db: Session = Depends(get_db), user=Depends(require("finance", "pmo"))):
    y = int(data.get("year") or date.today().year)
    pnl = report_service.pnl(db, y)
    tables = {
        "deals": [{k: v for k, v in d.to_dict().items()} for d in db.query(Deal)],
        "projects": [p.to_dict() for p in db.query(Project)],
        "invoices": [{k: v for k, v in i.to_dict().items() if k != "lines"} for i in db.query(Invoice)],
        "pnl": pnl["projects"], "monthly": report_service.monthly(db, y),
        **_client_tables(db),
    }
    try:
        result = zoho.analytics_push(db, tables)
    except zoho.ZohoError as e:
        zoho.record_run(db, "zoho_analytics_push", "error", {"error": str(e)})
        db.commit()
        raise HTTPException(502, str(e)) from e
    zoho.record_run(db, "zoho_analytics_push", "success", result)
    events.emit(db, "analytics.pushed", result)
    db.commit()
    return result


@integrations.post("/zoho-people/employees")
def sync_employees(db: Session = Depends(get_db), user=Depends(require("pmo"))):
    from ..models import Employee
    try:
        rows = zoho.people_fetch_employees()
    except zoho.ZohoError as e:
        raise HTTPException(502, str(e)) from e
    from ..models import PayrollCost
    from ..services.finance_service import monthly_ctc
    created = ctc_updates = 0
    month = date.today().strftime("%Y-%m")
    for r in rows:
        ctc = r.pop("_ctc", None)
        if not r.get("emp_code"):
            continue
        emp = db.query(Employee).filter(Employee.emp_code == r["emp_code"]).first()
        if not emp:
            emp = Employee(**r)
            db.add(emp)
            db.flush()
            created += 1
        try:
            ctc = float(str(ctc).replace(",", "")) if ctc not in (None, "") else None
        except ValueError:
            ctc = None
        if ctc:  # monthly CTC from Zoho People: stored only when it changes, then carried forward
            cur = monthly_ctc(db, emp, month)
            if not cur or abs(cur[0] - ctc) > 0.5:
                p = db.query(PayrollCost).filter(PayrollCost.employee_id == emp.id, PayrollCost.month == month).first() or PayrollCost(employee_id=emp.id, month=month)
                p.ctc, p.currency, p.source = ctc, "INR" if (emp.location or "India") == "India" else "GBP", "zoho_people"
                db.add(p)
                ctc_updates += 1
    zoho.record_run(db, "zoho_people_employees", "success", {"fetched": len(rows), "created": created, "ctc_updates": ctc_updates})
    db.commit()
    return {"mode": settings.zoho_mode, "fetched": len(rows), "created": created,
            "note": "Mock mode returns no employees; seed data is already loaded." if settings.zoho_mode != "live" else None}


@integrations.get("/webhooks")
def list_hooks(db: Session = Depends(get_db), user=Depends(require("admin"))):
    return [h.to_dict() for h in db.query(Webhook)]


@integrations.post("/webhooks")
def add_hook(data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require("admin"))):
    if not str(data.get("url", "")).startswith(("http://", "https://")):
        raise HTTPException(422, "url must be http(s)")
    h = Webhook(url=data["url"], events=data.get("events") or ["*"], secret=data.get("secret") or secrets.token_hex(16))
    db.add(h)
    db.commit()
    return h.to_dict()


@integrations.delete("/webhooks/{hid}")
def del_hook(hid: int, db: Session = Depends(get_db), user=Depends(require("admin"))):
    db.delete(get_or_404(db, Webhook, hid))
    db.commit()
    return {"ok": True}


@integrations.get("/events")
def list_events(limit: int = 100, db: Session = Depends(get_db), user=Depends(require("pmo", "finance", "management"))):
    return [e.to_dict() for e in db.query(Event).order_by(Event.id.desc()).limit(min(limit, 500))]


# ------------------------------------------------------------ admin
@admin.get("/audit")
def audit_log(limit: int = 200, db: Session = Depends(get_db), user=Depends(require("admin", "finance"))):
    names = {u.id: u.name for u in db.query(User)}
    return [{**a.to_dict(), "user": names.get(a.user_id)} for a in db.query(AuditLog).order_by(AuditLog.id.desc()).limit(min(limit, 1000))]
