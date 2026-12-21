"""Target-architecture API: Zoho CRM sync, accounting posting, approvals, exceptions, onboarding, utilisation, budgets."""
import logging
from datetime import date

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..integrations import zoho_crm
from ..models import SERVICE_LINES, Approval, Budget, Invoice, OnboardingTask, Project, User
from ..security import audit, can_see_cost, current_user, require
from ..services import controls, exceptions, invoice_service, report_service
from ..services.common import get_or_404
from .crud import crud_router

log = logging.getLogger(__name__)

router = APIRouter(tags=["operations"])
hooks = APIRouter(prefix="/webhooks", tags=["provider webhooks"])
budgets_router = crud_router(Budget, "/budgets", ["year", "month", "service_line", "revenue", "cost"], ("finance",),
                             ("year", "month", "service_line"), order=Budget.month, read_roles=("finance", "management", "pmo"))  # as /reports/budget


@router.get("/app-config")
def app_config(user=Depends(current_user)):
    return {"crm_source": settings.crm_source, "service_lines": SERVICE_LINES, "environment": settings.environment,
            "modes": {"zoho_crm": settings.zoho_crm_mode, "accounting": settings.accounting_mode, "zoho": settings.zoho_mode,
                      "telephony": settings.telephony_mode, "whatsapp": settings.whatsapp_mode},
            "smtp": bool(settings.smtp_host), "sso": bool(settings.oidc_discovery_url and settings.oidc_client_id),
            "features": {"follow_ups": settings.follow_ups_enabled, "conversations": settings.conversations_enabled}}


# ------------------------------------------------------------------ Zoho CRM
@router.post("/integrations/zoho-crm/sync")
def crm_sync(db: Session = Depends(get_db), user=Depends(require("sales", "pmo", "management", "finance"))):
    try:
        out = zoho_crm.sync(db)
    except Exception as e:  # ZohoError / network
        db.rollback()
        log.warning("Zoho CRM sync failed: %s", e)
        raise HTTPException(502, "Zoho CRM sync failed. Try again later; the error is in the server log.") from e
    audit(db, user, "sync", "zoho_crm", None, {"deals": out["deals"]})
    db.commit()
    return out


@hooks.post("/zoho-crm")
async def crm_webhook(request: Request, token: str = "", db: Session = Depends(get_db)):
    """Zoho CRM workflow rule (Deal stage = Closed Won) -> webhook with the deal id, so the PMO gets it at once."""
    if (settings.zoho_crm_webhook_token or zoho_crm.live()) and token != settings.zoho_crm_webhook_token:
        raise HTTPException(401, "Bad token")
    ctype = request.headers.get("content-type", "")
    body = await request.json() if "json" in ctype else dict(await request.form())
    deal_id = body.get("deal_id") or body.get("id") or request.query_params.get("deal_id")
    if not deal_id:
        raise HTTPException(422, "deal_id missing")
    res = zoho_crm.upsert_deal(db, zoho_crm.fetch_deal(str(deal_id)))
    db.commit()
    return res


# ------------------------------------------------------------------ accounting
@router.post("/invoices/{inv_id}/post-accounting")
def post_accounting(inv_id: int, db: Session = Depends(get_db), user=Depends(require("finance", "pmo"))):
    res = invoice_service.post_to_accounting(db, get_or_404(db, Invoice, inv_id), user)
    audit(db, user, "post_accounting", "Invoice", inv_id, res)
    db.commit()
    return res


@router.post("/integrations/accounting/sync-payments")
def sync_payments(db: Session = Depends(get_db), user=Depends(require("finance"))):
    out = invoice_service.sync_payments(db)
    db.commit()
    return {"mode": settings.accounting_mode, **out}


@router.post("/invoices/{inv_id}/write-off")
def write_off(inv_id: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require("finance", "pmo"))):
    inv = get_or_404(db, Invoice, inv_id)
    if inv.status in ("Paid", "Cancelled"):
        raise HTTPException(400, f"Invoice is {inv.status}")
    if not (data.get("reason") or "").strip():
        raise HTTPException(422, "A reason is required for a write-off")
    a = controls.request(db, "write_off", "Invoice", inv.id, f"Write off {inv.number or 'draft invoice'}: {inv.currency} {inv.total:,.2f}",
                         user, reason=data["reason"], payload={"total": inv.total, "currency": inv.currency})
    db.commit()
    return {"approval_id": a.id, "status": a.status, "message": "Write-off requested; Finance or Management must approve it."}


# ------------------------------------------------------------------ approvals
@router.get("/approvals")
def approvals(status: str = "Pending", db: Session = Depends(get_db), user=Depends(current_user)):
    names = {u.id: u.name for u in db.query(User)}
    q = db.query(Approval)
    if status != "all":
        q = q.filter(Approval.status == status)
    return [{**a.to_dict(), "requested_by_name": names.get(a.requested_by), "decided_by_name": names.get(a.decided_by),
             "can_decide": user.role in controls.APPROVERS and (a.requested_by != user.id or user.role == "admin")}
            for a in q.order_by(Approval.id.desc()).limit(300) if a.kind != "write_off" or can_see_cost(user)]  # write-offs hold invoice totals


@router.post("/approvals/{aid}/decide")
def decide(aid: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(current_user)):
    a = controls.decide(db, get_or_404(db, Approval, aid), user, bool(data.get("approve")), data.get("comment"))
    audit(db, user, "decide", "Approval", a.id, {"status": a.status})
    db.commit()
    return a.to_dict()


# ------------------------------------------------------------------ exceptions
@router.get("/exceptions")
def get_exceptions(area: str | None = None, db: Session = Depends(get_db), user=Depends(current_user)):
    rows = exceptions.compute(db)
    if area:
        rows = [r for r in rows if r["area"] == area]
    if user.role == "sales":  # sales sees its own area plus PMO hand-offs, not finance detail
        rows = [r for r in rows if r["area"] in ("Sales", "PMO")]
    db.commit()
    return {"summary": exceptions.summary(rows), "items": rows}


@router.post("/exceptions/digest")
def digest(db: Session = Depends(get_db), user=Depends(require("pmo", "finance"))):
    out = exceptions.send_digest(db)
    db.commit()
    return out


# ------------------------------------------------------------------ onboarding
@router.get("/projects/{pid}/onboarding")
def onboarding(pid: int, db: Session = Depends(get_db), user=Depends(current_user)):
    out = controls.onboarding_summary(db, get_or_404(db, Project, pid))
    db.commit()
    return out


@router.post("/projects/{pid}/onboarding/{tid}")
def tick(pid: int, tid: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require("pmo"))):
    t = get_or_404(db, OnboardingTask, tid)
    if t.project_id != pid:
        raise HTTPException(404, "Task not on this project")
    if t.auto:
        raise HTTPException(400, "This step is ticked automatically from project data")
    from datetime import datetime
    t.done = bool(data.get("done"))
    t.done_at, t.done_by = (datetime.utcnow(), user.id) if t.done else (None, None)
    out = controls.onboarding_summary(db, get_or_404(db, Project, pid))
    db.commit()
    return out


# ------------------------------------------------------------------ reports
FIN = ("management", "finance", "pmo")


@router.get("/reports/utilisation")
def utilisation(month: str | None = None, db: Session = Depends(get_db), user=Depends(require(*FIN))):
    return report_service.utilisation(db, month or date.today().strftime("%Y-%m"))


@router.get("/reports/budget")
def budget(year: int | None = None, db: Session = Depends(get_db), user=Depends(require(*FIN))):
    return report_service.budget_vs_actual(db, year or date.today().year)
