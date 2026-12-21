from datetime import date, datetime

from fastapi import APIRouter, Body, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import (
    Account,
    Deal,
    ForecastLine,
    Invoice,
    Milestone,
    PmoIntake,
    PoChase,
    Project,
    PurchaseOrder,
    Sow,
    SowTemplate,
    User,
)
from ..security import audit, can_see_cost, current_user, require
from ..services import controls, events, sow_service
from ..services.common import get_or_404, r2
from ..services.invoice_service import po_consumed
from .crud import apply, coerce

router = APIRouter(tags=["pmo"])
PMO = ("pmo",)
PMO_FIN = ("pmo", "finance")


def _names(db):
    return {u.id: u.name for u in db.query(User)}


# ================================================================ intakes
@router.get("/pmo/intakes")
def intakes(db: Session = Depends(get_db), user=Depends(current_user)):
    names = _names(db)
    out = []
    for i in db.query(PmoIntake).order_by(PmoIntake.id.desc()):
        d = db.get(Deal, i.deal_id)
        acc = db.get(Account, d.account_id)
        proj = db.get(Project, i.project_id) if i.project_id else None
        out.append({**i.to_dict(), "deal_name": d.name, "account": acc.name, "amount": d.amount, "currency": d.currency,
                    "service_line": d.service_line, "crm_source": d.crm_source or "project360",
                    "account_head": names.get(d.account_head_id), "client_requester": d.client_requester,
                    "deal_type": d.deal_type, "pm": names.get(i.pm_id), "project_code": proj.code if proj else None})
    return out


@router.post("/pmo/intakes/{intake_id}/accept")
def accept_intake(intake_id: int, data: dict = Body(default={}), db: Session = Depends(get_db), user=Depends(require(*PMO))):
    i = get_or_404(db, PmoIntake, intake_id)
    if i.status != "New":
        raise HTTPException(400, f"Intake already {i.status}")
    i.status, i.accepted_at = "Accepted", datetime.utcnow()
    i.pm_id = data.get("pm_id") or user.id
    if data.get("notes"):
        i.notes = (i.notes or "") + "\n" + data["notes"]
    proj = db.get(Project, i.project_id)
    proj.pm_id = i.pm_id
    events.emit(db, "intake.accepted", {"intake_id": i.id, "project_id": proj.id, "pm_id": i.pm_id})
    audit(db, user, "accept", "PmoIntake", i.id)
    db.commit()
    return i.to_dict()


@router.post("/pmo/intakes/{intake_id}/reject")
def reject_intake(intake_id: int, data: dict = Body(default={}), db: Session = Depends(get_db), user=Depends(require(*PMO))):
    i = get_or_404(db, PmoIntake, intake_id)
    i.status, i.notes = "Rejected", (i.notes or "") + f"\nRejected: {data.get('reason', '')}"
    audit(db, user, "reject", "PmoIntake", i.id)
    db.commit()
    return i.to_dict()


# ================================================================ projects
PROJECT_FIELDS = ["name", "pm_id", "status", "currency", "entity_code", "start_date", "end_date", "service_line"]


@router.get("/projects")
def projects(db: Session = Depends(get_db), user=Depends(current_user)):
    names = _names(db)
    out = []
    for p in db.query(Project).order_by(Project.id.desc()):
        sows = db.query(Sow).filter(Sow.project_id == p.id).all()
        out.append({**p.to_dict(), "account": p.account.name, "pm": names.get(p.pm_id), "sow_count": len(sows),
                    "contract_value": r2(sum(s.value for s in sows if s.status == "Signed"))})
    return out


@router.post("/projects")
def create_project(data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*PMO))):
    """Manual project (e.g. internal or migrated work without a CRM deal)."""
    if not data.get("name") or not data.get("account_id"):
        raise HTTPException(422, "name and account_id are required")
    p = Project(code="TMP", account_id=data["account_id"], **coerce(Project, data, PROJECT_FIELDS))
    db.add(p)
    db.flush()
    p.code = f"P360-{datetime.utcnow():%Y}-{p.id:04d}"
    db.commit()
    return p.to_dict()


@router.get("/projects/{project_id}")
def project(project_id: int, db: Session = Depends(get_db), user=Depends(current_user)):
    p = get_or_404(db, Project, project_id)
    names = _names(db)
    sows = db.query(Sow).filter(Sow.project_id == p.id).order_by(Sow.id).all()
    out = {**p.to_dict(), "account": p.account.name, "pm": names.get(p.pm_id), "sows": [sow_dict(db, s, brief=True) for s in sows]}
    if can_see_cost(user):  # invoices are never shown to sales (story #3)
        out["invoices"] = [i.to_dict() for i in db.query(Invoice).filter(Invoice.project_id == p.id).order_by(Invoice.id.desc())]
    return out


@router.put("/projects/{project_id}")
def update_project(project_id: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*PMO))):
    p = apply(get_or_404(db, Project, project_id), data, PROJECT_FIELDS)
    audit(db, user, "update", "Project", p.id)
    db.commit()
    return p.to_dict()


# ================================================================ SOW templates
TEMPLATE_FIELDS = ["name", "account_id", "billing_model", "description", "sections", "active"]


@router.get("/sow-templates")
def templates(db: Session = Depends(get_db), user=Depends(current_user)):
    accs = {a.id: a.name for a in db.query(Account)}
    return [{**t.to_dict(), "account": accs.get(t.account_id)} for t in db.query(SowTemplate).order_by(SowTemplate.name)]


@router.get("/sow-templates/merge-fields")
def merge_fields(user=Depends(current_user)):
    return sow_service.MERGE_FIELDS


@router.get("/sow-templates/{tid}")
def template(tid: int, db: Session = Depends(get_db), user=Depends(current_user)):
    return get_or_404(db, SowTemplate, tid).to_dict()


@router.post("/sow-templates")
def create_template(data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*PMO))):
    if not data.get("name"):
        raise HTTPException(422, "name is required")
    t = SowTemplate(**coerce(SowTemplate, data, TEMPLATE_FIELDS))
    db.add(t)
    db.flush()
    audit(db, user, "create", "SowTemplate", t.id)
    db.commit()
    return t.to_dict()


@router.put("/sow-templates/{tid}")
def update_template(tid: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*PMO))):
    t = apply(get_or_404(db, SowTemplate, tid), data, TEMPLATE_FIELDS)
    audit(db, user, "update", "SowTemplate", t.id)
    db.commit()
    return t.to_dict()


@router.post("/sow-templates/{tid}/clone")
def clone_template(tid: int, db: Session = Depends(get_db), user=Depends(require(*PMO))):
    t = get_or_404(db, SowTemplate, tid)
    c = SowTemplate(name=f"{t.name} (copy)", account_id=t.account_id, billing_model=t.billing_model,
                    description=t.description, sections=[dict(s) for s in t.sections])
    db.add(c)
    db.commit()
    return c.to_dict()


# ================================================================ SOWs
SOW_EDIT_FIELDS = ["title", "value", "start_date", "end_date", "billing_model", "sections", "fieldglass_sow_id", "entity_code", "currency"]


def sow_dict(db: Session, s: Sow, brief: bool = False) -> dict:
    p = db.get(Project, s.project_id)
    d = s.to_dict()
    d["project_code"], d["project_name"] = p.code, p.name
    d["account"] = p.account.name
    d["account_id"] = p.account_id
    parent = db.get(Sow, s.parent_sow_id) if s.parent_sow_id else None
    d["parent_number"] = parent.number if parent else None
    pos = db.query(PurchaseOrder).filter(PurchaseOrder.sow_id == s.id).all()
    d["po_status"] = pos[-1].status if pos else None
    d["po_number"] = next((x.po_number for x in pos if x.po_number), None)
    from ..models import BillToCompany
    from ..services.client_outputs import fy_label
    d["fy"] = fy_label(s)
    d["spoc_name"] = (db.get(User, s.spoc_id).name if s.spoc_id and db.get(User, s.spoc_id) else None)
    bt = db.get(BillToCompany, s.bill_to_id) if s.bill_to_id else None
    d["bill_to_name"] = bt.name if bt else None
    if brief:
        d.pop("sections", None)
        d.pop("history", None)
        return d
    d["milestones"] = [m.to_dict() for m in db.query(Milestone).filter(Milestone.sow_id == s.id).order_by(Milestone.due_date)]
    d["forecast_lines"] = [f.to_dict() for f in db.query(ForecastLine).filter(ForecastLine.sow_id == s.id).order_by(ForecastLine.id)]
    d["forecast"] = sow_service.forecast_summary(db, s)
    d["purchase_orders"] = [po_dict(db, x) for x in pos]
    d["invoices"] = [i.to_dict() for i in db.query(Invoice).filter(Invoice.sow_id == s.id).order_by(Invoice.id.desc())]
    d["extensions"] = [{"id": e.id, "number": e.number, "status": e.status} for e in db.query(Sow).filter(Sow.parent_sow_id == s.id)]
    d["allowed_transitions"] = sow_service.TRANSITIONS.get(s.status, [])
    return d


@router.get("/sows")
def sows(status: str | None = None, db: Session = Depends(get_db), user=Depends(current_user)):
    q = db.query(Sow)
    if status:
        q = q.filter(Sow.status == status)
    return [sow_dict(db, s, brief=True) for s in q.order_by(Sow.id.desc())]


@router.get("/sows/{sow_id}")
def sow(sow_id: int, db: Session = Depends(get_db), user=Depends(current_user)):
    return hide_cost(sow_dict(db, get_or_404(db, Sow, sow_id)), user)


FORECAST_COST_KEYS = ("cost", "margin", "margin_pct", "cost_not_set")


def hide_forecast_cost(summary: dict, user) -> dict:
    """Forecast summary without cost and margin, for users who may not see costs (story #3)."""
    if can_see_cost(user):
        return summary
    out = {k: v for k, v in summary.items() if k not in FORECAST_COST_KEYS}
    out["months"] = [{k: v for k, v in m.items() if k not in FORECAST_COST_KEYS} for m in summary.get("months", [])]
    return out


def hide_cost(d: dict, user) -> dict:
    """SOW detail without day costs, cost, margin or invoices, for users who may not see costs (sales)."""
    if can_see_cost(user):
        return d
    d = dict(d)
    d.pop("invoices", None)
    d["purchase_orders"] = [hide_invoiced(x, user) for x in d.get("purchase_orders", [])]
    d["forecast_lines"] = [{k: v for k, v in f.items() if k not in ("cost_rate_day", "cost_currency")} for f in d.get("forecast_lines", [])]
    if "forecast" in d:
        d["forecast"] = hide_forecast_cost(d["forecast"], user)
    return d


@router.post("/sows")
def create_sow(data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*PMO))):
    """Create a SOW from a template (new) or from a parent SOW (extension)."""
    project = get_or_404(db, Project, int(data.get("project_id") or 0))
    template = get_or_404(db, SowTemplate, int(data["template_id"])) if data.get("template_id") else None
    parent = get_or_404(db, Sow, int(data["parent_sow_id"])) if data.get("parent_sow_id") else None
    vals = coerce(Sow, data, ["start_date", "end_date"])
    s = sow_service.create_sow(db, project, template, data.get("title") or project.name, float(data.get("value") or 0),
                               vals.get("start_date"), vals.get("end_date"), parent, data.get("billing_model"), user)
    audit(db, user, "create", "Sow", s.id)
    db.commit()
    return sow_dict(db, s)


@router.put("/sows/{sow_id}")
def update_sow(sow_id: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*PMO))):
    s = get_or_404(db, Sow, sow_id)
    if s.status == "Signed" and set(data) - {"fieldglass_sow_id"}:  # BR-03
        raise HTTPException(400, "Signed SOWs are locked. Create an extension SOW for changes.")
    if s.status not in ("Draft", "Signed") and set(data) - {"fieldglass_sow_id"}:
        raise HTTPException(400, f"SOW is {s.status}; send it back to Draft to edit")
    apply(s, data, SOW_EDIT_FIELDS)
    audit(db, user, "update", "Sow", s.id)
    db.commit()
    return sow_dict(db, s)


@router.post("/sows/{sow_id}/transition")
def sow_transition(sow_id: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*PMO_FIN))):
    s = sow_service.transition(db, get_or_404(db, Sow, sow_id), data.get("to"), user, data.get("comment"), data.get("fieldglass_sow_id"))
    audit(db, user, "transition", "Sow", s.id, {"to": s.status})
    db.commit()
    return sow_dict(db, s)


@router.get("/sows/{sow_id}/document")
def sow_document(sow_id: int, db: Session = Depends(get_db), user=Depends(current_user)):
    """Printable HTML of the SOW (browser 'Save as PDF')."""
    from fastapi.responses import HTMLResponse

    from ..services.common import h
    s = get_or_404(db, Sow, sow_id)
    d = sow_dict(db, s)
    ms = "".join(f"<tr><td>{h(m['name'])}</td><td>{h(m['due_date'])}</td><td style='text-align:right'>{m['amount']:,.2f}</td></tr>" for m in d["milestones"])
    rc = "".join(f"<tr><td>{h(f['role'])}</td><td>{h(f['location'])}</td><td style='text-align:right'>{f['bill_rate_day']:,.2f}</td>"
                 f"<td style='text-align:right'>{sum(float(v or 0) for v in (f['mandays'] or {}).values()):g}</td></tr>" for f in d["forecast_lines"])
    secs = "".join(f"<h2>{i}. {h(x['title'])}</h2><div>{h(x.get('body')).replace(chr(10), '<br>')}</div>"
                   for i, x in enumerate(s.sections or [], 1))
    body = f"""<!doctype html><html><head><meta charset=utf-8><meta http-equiv=Content-Security-Policy content="default-src 'none'; style-src 'unsafe-inline'"><title>{h(s.number)}</title><style>
body{{font-family:Georgia,serif;max-width:800px;margin:40px auto;color:#222;line-height:1.5}} h1{{font-size:22px}} h2{{font-size:16px;margin-top:24px}}
table{{border-collapse:collapse;width:100%;margin:8px 0}} td,th{{border:1px solid #ccc;padding:6px;font-size:13px}} .meta td{{border:none;padding:2px 8px 2px 0}}</style></head><body>
<h1>Statement of Work — {h(s.title)}</h1><table class=meta><tr><td><b>SOW number</b></td><td>{h(s.number)} (v{h(s.version)})</td></tr>
<tr><td><b>Client</b></td><td>{h(d['account'])}</td></tr><tr><td><b>Project</b></td><td>{h(d['project_code'])} · {h(d['project_name'])}</td></tr>
<tr><td><b>Term</b></td><td>{h(s.start_date or 'TBC')} to {h(s.end_date or 'TBC')}</td></tr><tr><td><b>Commercials</b></td><td>{h(s.billing_model)} · {h(s.currency)} {s.value:,.2f}</td></tr>
<tr><td><b>Status</b></td><td>{h(s.status)}</td></tr></table>{secs}
{'<h2>Milestones</h2><table><tr><th>Milestone</th><th>Due</th><th>Amount</th></tr>' + ms + '</table>' if ms else ''}
{'<h2>Rate card</h2><table><tr><th>Role</th><th>Location</th><th>Day rate</th><th>Mandays</th></tr>' + rc + '</table>' if rc else ''}
</body></html>"""
    return HTMLResponse(body)


# ================================================================ milestones
MS_FIELDS = ["name", "amount", "due_date"]


@router.post("/sows/{sow_id}/milestones")
def add_milestone(sow_id: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*PMO))):
    get_or_404(db, Sow, sow_id)
    m = Milestone(sow_id=sow_id, **coerce(Milestone, data, MS_FIELDS))
    db.add(m)
    db.commit()
    return m.to_dict()


@router.put("/milestones/{mid}")
def update_milestone(mid: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*PMO))):
    m = get_or_404(db, Milestone, mid)
    if m.status == "Invoiced":
        raise HTTPException(400, "Invoiced milestones cannot be edited")
    apply(m, data, MS_FIELDS)
    db.commit()
    return m.to_dict()


@router.delete("/milestones/{mid}")
def delete_milestone(mid: int, db: Session = Depends(get_db), user=Depends(require(*PMO))):
    m = get_or_404(db, Milestone, mid)
    if m.status == "Invoiced":
        raise HTTPException(400, "Invoiced milestones cannot be deleted")
    db.delete(m)
    db.commit()
    return {"ok": True}


@router.post("/milestones/{mid}/complete")
def complete_milestone(mid: int, data: dict = Body(default={}), db: Session = Depends(get_db), user=Depends(require(*PMO))):
    m = get_or_404(db, Milestone, mid)
    if m.status != "Planned":
        raise HTTPException(400, f"Milestone is {m.status}")
    m.status, m.completed_on = "Completed", date.today()
    events.emit(db, "milestone.completed", {"milestone_id": m.id, "sow_id": m.sow_id, "amount": m.amount})
    db.commit()
    return m.to_dict()


# ================================================================ forecast (resource loading with cost)
FL_FIELDS = ["role", "employee_id", "team", "location", "bill_rate_day", "cost_rate_day", "mandays", "grade", "fte"]


@router.post("/sows/{sow_id}/forecast")
def add_forecast_line(sow_id: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*PMO))):
    s = get_or_404(db, Sow, sow_id)
    if s.status == "Signed":
        raise HTTPException(400, "Signed SOW forecast is locked; use an extension SOW")
    if not data.get("role"):
        raise HTTPException(422, "role is required")
    f = ForecastLine(sow_id=sow_id, **coerce(ForecastLine, data, FL_FIELDS))
    db.add(f)
    db.flush()
    controls.check_rate(db, f, user)  # below the rate card -> Finance approval
    db.commit()
    return f.to_dict()


@router.put("/forecast/{fid}")
def update_forecast_line(fid: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*PMO))):
    f = get_or_404(db, ForecastLine, fid)
    s = db.get(Sow, f.sow_id)
    allowed = FL_FIELDS if s.status != "Signed" else ["employee_id", "team"]
    apply(f, data, allowed)
    # a line with a class takes the rate valid in its first month, so its months matter too
    if ({"bill_rate_day", "role", "location", "grade"} & set(data) or ("mandays" in data and f.grade)) and s.status != "Signed":
        controls.check_rate(db, f, user)
    db.commit()
    return f.to_dict()


@router.delete("/forecast/{fid}")
def delete_forecast_line(fid: int, db: Session = Depends(get_db), user=Depends(require(*PMO))):
    f = get_or_404(db, ForecastLine, fid)
    if db.get(Sow, f.sow_id).status == "Signed":
        raise HTTPException(400, "Signed SOW forecast is locked")
    db.delete(f)
    db.commit()
    return {"ok": True}


@router.post("/sows/{sow_id}/forecast/upload")
async def upload_forecast(sow_id: int, sheet: str | None = None, file: UploadFile = File(...), db: Session = Depends(get_db),
                          user=Depends(require(*PMO))):
    """Forecast workbook (the forecast template) for this SOW, priced from the rate card (E06-S04). Replaces the SOW's
    forecast and creates or updates its milestones. Draft SOWs only: a Signed SOW needs a new version (extension SOW)."""
    from ..services import forecast_import as fi
    s = get_or_404(db, Sow, sow_id)
    if s.status == "Signed":
        raise HTTPException(409, "This SOW is Signed and locked. Start a new version (extension SOW) and upload the forecast there.")
    if s.status != "Draft":
        raise HTTPException(409, f"This SOW is {s.status}. Send it back to Draft (a new version) to upload its forecast.")
    raw = await file.read()
    if len(raw) > fi.MAX_BYTES:
        raise HTTPException(422, "The file is larger than 10 MB.")
    try:
        result = fi.import_forecast(db, s, raw, user, sheet)
    except fi.UploadError as e:
        db.rollback()
        raise HTTPException(422, str(e)) from e
    audit(db, user, "forecast_upload", "Sow", s.id, {
        "file": file.filename, "sheet": result["sheet"], "applied": result["applied"], "lines_read": result["lines_read"],
        "lines_created": result["lines_created"], "skipped": len(result["skipped"]), "replaced_lines": result["replaced_lines"],
        "total_mandays": result["total_mandays"], "total_value": result["total_value"], "currency": result["currency"],
        "milestones_created": result["milestones"]["created"], "milestones_updated": result["milestones"]["updated"]})
    db.commit()
    return result


@router.get("/sows/{sow_id}/forecast")
def forecast(sow_id: int, db: Session = Depends(get_db), user=Depends(current_user)):
    return hide_forecast_cost(sow_service.forecast_summary(db, get_or_404(db, Sow, sow_id)), user)


# ================================================================ purchase orders
PO_FIELDS = ["po_number", "amount", "currency", "client_contact", "valid_to", "next_follow_up", "notes", "status", "issued_by"]


PO_INVOICED_KEYS = ("consumed", "remaining")


def hide_invoiced(d: dict, user) -> dict:
    """A PO without the amounts invoiced against it, for users who may not see invoices (sales, story #3)."""
    return d if can_see_cost(user) else {k: v for k, v in d.items() if k not in PO_INVOICED_KEYS}


def po_dict(db: Session, po: PurchaseOrder) -> dict:
    s = db.get(Sow, po.sow_id)
    p = db.get(Project, s.project_id)
    consumed = po_consumed(db, po)
    d = po.to_dict()
    d.update(sow_number=s.number, sow_title=s.title, project_code=p.code, account=p.account.name,
             consumed=r2(consumed), remaining=r2(po.amount - consumed),
             overdue_follow_up=bool(po.next_follow_up and po.next_follow_up < date.today() and po.status in ("Requested", "Awaiting Client Approval")),
             days_waiting=(date.today() - po.requested_on).days if po.requested_on and po.status != "Received" else None)
    return d


@router.get("/purchase-orders")
def pos(db: Session = Depends(get_db), user=Depends(current_user)):
    return [hide_invoiced(po_dict(db, p), user) for p in db.query(PurchaseOrder).order_by(PurchaseOrder.id.desc())]


@router.get("/purchase-orders/{po_id}")
def po(po_id: int, db: Session = Depends(get_db), user=Depends(current_user)):
    p = get_or_404(db, PurchaseOrder, po_id)
    names = _names(db)
    return {**hide_invoiced(po_dict(db, p), user), "chases": [{**c.to_dict(), "user": names.get(c.user_id)} for c in
                                         db.query(PoChase).filter(PoChase.po_id == p.id).order_by(PoChase.id.desc())]}


@router.post("/purchase-orders")
def create_po(data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*PMO_FIN))):
    s = get_or_404(db, Sow, int(data.get("sow_id") or 0))
    p = PurchaseOrder(sow_id=s.id, requested_on=date.today(), currency=s.currency, **coerce(PurchaseOrder, data, PO_FIELDS))
    p.amount = p.amount or s.value
    db.add(p)
    db.flush()
    events.emit(db, "po.requested", {"po_id": p.id, "sow_id": s.id})
    db.commit()
    return po_dict(db, p)


@router.put("/purchase-orders/{po_id}")
def update_po(po_id: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*PMO_FIN))):
    p = get_or_404(db, PurchaseOrder, po_id)
    if p.status == "Received":  # value and validity of a received PO change only through an approval
        change = {k: data[k] for k in ("amount", "valid_to") if k in data and str(data[k] or "") != str(getattr(p, k) or "")}
        if change:
            a = controls.request(db, "po_change", "PurchaseOrder", p.id,
                                 f"Change PO {p.po_number}: " + ", ".join(f"{k} {getattr(p, k)} → {v}" for k, v in change.items()),
                                 user, reason=data.get("reason"), payload=change)
            apply(p, {k: v for k, v in data.items() if k not in change}, [f for f in PO_FIELDS if f != "status"])
            db.commit()
            return {**po_dict(db, p), "approval_id": a.id, "message": "PO value/validity change sent for Finance approval"}
    p = apply(p, data, [f for f in PO_FIELDS if f != "status"])
    db.commit()
    return po_dict(db, p)


@router.post("/purchase-orders/{po_id}/chase")
def chase_po(po_id: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*PMO_FIN))):
    p = get_or_404(db, PurchaseOrder, po_id)
    if p.status not in ("Requested", "Awaiting Client Approval"):
        raise HTTPException(400, f"PO is {p.status}; nothing to chase")
    c = PoChase(po_id=p.id, user_id=user.id, **coerce(PoChase, data, ["channel", "contact", "notes", "next_follow_up"]))
    db.add(c)
    p.status = "Awaiting Client Approval"
    p.next_follow_up = c.next_follow_up or p.next_follow_up
    events.emit(db, "po.chased", {"po_id": p.id, "next_follow_up": str(p.next_follow_up)})
    db.commit()
    return po(po_id, db, user)


@router.post("/purchase-orders/{po_id}/receive")
def receive_po(po_id: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*PMO_FIN))):
    p = get_or_404(db, PurchaseOrder, po_id)
    if not data.get("po_number"):
        raise HTTPException(422, "Client PO number (e.g. SAP Ariba PO) is required")
    apply(p, data, ["po_number", "amount", "valid_to", "received_on", "issued_by"])
    p.status = "Received"
    p.received_on = p.received_on or date.today()
    p.next_follow_up = None
    s = db.get(Sow, p.sow_id)
    proj = db.get(Project, s.project_id)
    if proj.status == "Initiated":
        proj.status = "Active"
    events.emit(db, "po.received", {"po_id": p.id, "po_number": p.po_number, "sow_id": s.id, "amount": p.amount})
    audit(db, user, "receive", "PurchaseOrder", p.id)
    db.commit()
    return po_dict(db, p)


@router.post("/purchase-orders/{po_id}/status")
def po_status(po_id: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*PMO_FIN))):
    p = get_or_404(db, PurchaseOrder, po_id)
    if data.get("status") not in ("Rejected", "Closed", "Requested"):
        raise HTTPException(400, "Use /receive to mark received; status can be Rejected, Closed or Requested")
    p.status = data["status"]
    db.commit()
    return po_dict(db, p)
