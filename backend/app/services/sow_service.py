import re
from datetime import date, datetime

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..models import (Account, Deal, Entity, ForecastLine, Milestone, Project, PurchaseOrder, Sow, SowTemplate, User)
from . import events
from .common import r2

MERGE_FIELDS = ["client_name", "client_requester", "account_head", "deal_name", "deal_value", "currency",
                "project_code", "project_name", "sow_number", "sow_title", "start_date", "end_date",
                "billing_model", "entity_name", "today", "parent_sow_number"]

TRANSITIONS = {
    "Draft": ["In Review"],
    "In Review": ["Approved", "Draft"],
    "Approved": ["Sent to Client", "Draft"],
    "Sent to Client": ["Signed", "Draft"],
    "Signed": [],
}


def render(text: str, ctx: dict) -> str:
    return re.sub(r"{{\s*(\w+)\s*}}", lambda m: str(ctx.get(m.group(1), m.group(0))), text or "")


def merge_context(db: Session, project: Project, sow_number: str, title: str, billing_model: str,
                  start: date | None, end: date | None, parent: Sow | None = None) -> dict:
    account = db.get(Account, project.account_id)
    deal = db.get(Deal, project.deal_id) if project.deal_id else None
    head = db.get(User, account.account_head_id) if account and account.account_head_id else None
    entity = db.query(Entity).filter(Entity.code == project.entity_code).first()
    return {
        "client_name": account.name if account else "", "client_requester": (deal.client_requester if deal else "") or "",
        "account_head": head.name if head else "", "deal_name": deal.name if deal else "",
        "deal_value": f"{deal.amount:,.2f}" if deal else "", "currency": project.currency,
        "project_code": project.code, "project_name": project.name, "sow_number": sow_number, "sow_title": title,
        "start_date": start.isoformat() if start else "TBC", "end_date": end.isoformat() if end else "TBC",
        "billing_model": billing_model, "entity_name": entity.name if entity else "",
        "today": date.today().isoformat(), "parent_sow_number": parent.number if parent else "",
    }


def next_number(db: Session, project: Project, parent: Sow | None) -> str:
    if parent:
        n = db.query(Sow).filter(Sow.parent_sow_id == parent.id).count() + 1
        return f"{parent.number}-EXT{n}"
    account = db.get(Account, project.account_id)
    short = re.sub(r"[^A-Z]", "", (account.name if account else "X").upper())[:4] or "X"
    seq = db.query(Sow).count() + 1
    return f"SOW-{short}-{datetime.utcnow():%Y}-{seq:04d}"


def create_sow(db: Session, project: Project, template: SowTemplate | None, title: str, value: float,
               start: date | None, end: date | None, parent: Sow | None, billing_model: str | None, user: User) -> Sow:
    if parent and parent.project_id != project.id:
        raise HTTPException(400, "Extension SOW must belong to the same project as its parent")
    bm = billing_model or (template.billing_model if template else (parent.billing_model if parent else "Time & Material"))
    number = next_number(db, project, parent)
    ctx = merge_context(db, project, number, title, bm, start, end, parent)
    if template:
        sections = [{"title": s["title"], "body": render(s.get("body", ""), ctx)} for s in template.sections]
    elif parent:
        sections = [dict(s) for s in parent.sections]
    else:
        sections = [{"title": "Scope", "body": ""}]
    sow = Sow(number=number, project_id=project.id, template_id=template.id if template else parent.template_id if parent else None,
              parent_sow_id=parent.id if parent else None, sow_type="Extension" if parent else "New", title=title,
              billing_model=bm, currency=project.currency, entity_code=project.entity_code, value=value or 0,
              start_date=start, end_date=end, status="Draft", sections=sections,
              history=[{"at": datetime.utcnow().isoformat(), "by": user.name, "from": None, "to": "Draft", "comment": "Created"}])
    db.add(sow)
    db.flush()
    if parent:  # carry the team over from the previous SOW's forecast, with fresh mandays
        for fl in db.query(ForecastLine).filter(ForecastLine.sow_id == parent.id):
            db.add(ForecastLine(sow_id=sow.id, role=fl.role, employee_id=fl.employee_id, team=fl.team, location=fl.location,
                                bill_rate_day=fl.bill_rate_day, cost_rate_day=fl.cost_rate_day, mandays={},
                                grade=fl.grade, fte=fl.fte))
    return sow


SOW_APPROVERS = ("PMO Lead", "PMO Head")  # titles that may approve a SOW (story #3)


def transition(db: Session, sow: Sow, to: str, user: User, comment: str | None = None, fieldglass_sow_id: str | None = None) -> Sow:
    if to not in TRANSITIONS.get(sow.status, []):
        raise HTTPException(400, f"Cannot move SOW from {sow.status} to {to}")
    if to == "Approved" and user.role != "admin" and (user.role != "pmo" or (user.title or "") not in SOW_APPROVERS):
        raise HTTPException(403, f"A SOW must be approved by: {', '.join(SOW_APPROVERS)}")
    if to in ("Approved", "Sent to Client", "Signed"):
        from .controls import assert_rates_cleared
        assert_rates_cleared(db, sow)
    if to == "Signed" and not (fieldglass_sow_id or sow.fieldglass_sow_id or comment):
        raise HTTPException(400, "Record the client reference (e.g. Fieldglass SOW ID) or a comment when marking Signed")
    if fieldglass_sow_id:
        sow.fieldglass_sow_id = fieldglass_sow_id
    old = sow.status
    sow.status = to
    if to == "Draft" and old != "Draft":
        sow.version += 1
    sow.history = list(sow.history or []) + [{"at": datetime.utcnow().isoformat(), "by": user.name, "from": old, "to": to, "comment": comment}]
    events.emit(db, "sow.status_changed", {"sow_id": sow.id, "from": old, "to": to})
    if to == "Signed":
        events.emit(db, "sow.signed", {"sow_id": sow.id, "project_id": sow.project_id, "value": sow.value})
    return sow


@events.on("sow.signed")
def raise_po_request(db: Session, payload: dict):
    sow = db.get(Sow, payload["sow_id"])
    if db.query(PurchaseOrder).filter(PurchaseOrder.sow_id == sow.id).first():
        return
    db.add(PurchaseOrder(sow_id=sow.id, status="Requested", amount=sow.value, currency=sow.currency,
                         requested_on=date.today(), next_follow_up=date.today(),
                         notes="Auto-raised on SOW signature. Awaiting PO from client procurement (e.g. SAP Ariba)."))
    project = db.get(Project, sow.project_id)
    if project and not project.start_date:
        project.start_date, project.end_date = sow.start_date, sow.end_date


def forecast_summary(db: Session, sow: Sow) -> dict:
    """Mandays, revenue, cost and margin per month. A line with days but no day cost (cost 0, e.g. imported from a rate
    card without costs) is counted in cost_not_set, and the margin of the SOW and of its months is then None: a cost of
    0 would show a false 100% margin."""
    lines = db.query(ForecastLine).filter(ForecastLine.sow_id == sow.id).all()
    months: dict[str, dict] = {}
    uncosted = 0
    for fl in lines:
        no_cost = not fl.cost_rate_day
        counted = False
        for m, days in (fl.mandays or {}).items():
            d = float(days or 0)
            row = months.setdefault(m, {"month": m, "mandays": 0, "revenue": 0, "cost": 0, "cost_not_set": 0})
            row["mandays"] += d
            row["revenue"] += d * fl.bill_rate_day
            row["cost"] += d * (fl.cost_rate_day or 0)
            if no_cost and d:
                row["cost_not_set"] += 1
                counted = True
        uncosted += counted
    rows = []
    for m in sorted(months):
        row = months[m]
        if row["cost_not_set"]:
            row["margin"] = row["margin_pct"] = None
        else:
            row["margin"] = row["revenue"] - row["cost"]
            row["margin_pct"] = r2(row["margin"] / row["revenue"] * 100) if row["revenue"] else 0
        rows.append({k: r2(v) if isinstance(v, float) else v for k, v in row.items()})
    rev = sum(r["revenue"] for r in rows)
    cost = sum(r["cost"] for r in rows)
    return {"months": rows, "total_mandays": r2(sum(r["mandays"] for r in rows)), "revenue": r2(rev), "cost": r2(cost),
            "margin": None if uncosted else r2(rev - cost),
            "margin_pct": None if uncosted else (r2((rev - cost) / rev * 100) if rev else 0), "cost_not_set": uncosted,
            "sow_value": sow.value, "variance_to_sow": r2(rev - (sow.value or 0)),
            "milestones_total": r2(sum(m.amount for m in db.query(Milestone).filter(Milestone.sow_id == sow.id)))}
