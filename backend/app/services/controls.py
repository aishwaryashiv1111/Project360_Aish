"""Controls from the SLT deck: maker-checker approvals, onboarding checklist, rate-card checks."""
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..models import (Approval, ForecastLine, Invoice, JobCodeMap, OnboardingTask, PmoIntake, Project, PurchaseOrder,
                      RateCard, RosterEntry, Sow, User)
from . import events

APPROVERS = ("finance", "management", "admin")


# ------------------------------------------------------------------ approvals
def request(db: Session, kind: str, entity: str, entity_id: int, title: str, user: User, reason: str | None = None,
            payload: dict | None = None) -> Approval:
    existing = db.query(Approval).filter(Approval.kind == kind, Approval.entity == entity, Approval.entity_id == entity_id,
                                         Approval.status == "Pending").first()
    if existing:  # one open request per item: refresh it
        existing.title, existing.reason, existing.payload = title, reason or existing.reason, payload or existing.payload
        return existing
    a = Approval(kind=kind, entity=entity, entity_id=entity_id, title=title, reason=reason, payload=payload or {},
                 requested_by=user.id if user else None)
    db.add(a)
    db.flush()
    events.emit(db, "approval.requested", {"approval_id": a.id, "kind": kind, "title": title})
    return a


def decide(db: Session, a: Approval, user: User, approve: bool, comment: str | None) -> Approval:
    if a.status != "Pending":
        raise HTTPException(400, f"Already {a.status}")
    if user.role not in APPROVERS:
        raise HTTPException(403, "Only Finance or Management can decide approvals")
    if a.requested_by == user.id and user.role != "admin":
        raise HTTPException(403, "You can't approve your own request (maker-checker)")
    a.status, a.decided_by, a.decided_at, a.comment = ("Approved" if approve else "Rejected"), user.id, datetime.utcnow(), comment
    if a.kind == "rate_exception":
        fl = db.get(ForecastLine, a.entity_id)
        if fl:
            fl.rate_status = a.status
    elif a.kind == "po_change" and approve:
        po = db.get(PurchaseOrder, a.entity_id)
        for k in ("amount", "valid_to"):
            if k in a.payload and a.payload[k] is not None:
                from .common import parse_date
                setattr(po, k, parse_date(a.payload[k]) if k == "valid_to" else float(a.payload[k]))
    elif a.kind == "write_off" and approve:
        inv = db.get(Invoice, a.entity_id)
        if inv and inv.status not in ("Paid", "Cancelled"):
            inv.status = "Cancelled"
            inv.override_reason = f"Written off: {a.reason or ''} (approved by {user.name})"
    events.emit(db, "approval.decided", {"approval_id": a.id, "kind": a.kind, "status": a.status})
    return a


# ------------------------------------------------------------------ rate card check (non-standard rates)
def check_rate(db: Session, fl: ForecastLine, user: User | None):
    sow = db.get(Sow, fl.sow_id)
    card = db.query(RateCard).filter(RateCard.role == fl.role, RateCard.location == fl.location, RateCard.currency == sow.currency).first()
    fl.standard_rate_day = card.bill_rate_day if card else None
    if card and fl.bill_rate_day + 0.005 < card.bill_rate_day:
        approved = db.query(Approval).filter(Approval.kind == "rate_exception", Approval.entity_id == fl.id,
                                             Approval.status == "Approved").order_by(Approval.id.desc()).first()
        if approved and abs(float(approved.payload.get("rate", -1)) - fl.bill_rate_day) < 0.005:
            fl.rate_status = "Approved"  # same rate as already approved
        else:
            fl.rate_status = "Pending"
            pct = (1 - fl.bill_rate_day / card.bill_rate_day) * 100
            request(db, "rate_exception", "ForecastLine", fl.id,
                    f"{sow.number}: {fl.role} at {sow.currency} {fl.bill_rate_day:,.0f}/day, {pct:.0f}% below rate card {card.bill_rate_day:,.0f}",
                    user, payload={"sow_id": sow.id, "role": fl.role, "rate": fl.bill_rate_day, "standard": card.bill_rate_day})
    else:
        fl.rate_status = "Standard"
        for a in db.query(Approval).filter(Approval.kind == "rate_exception", Approval.entity_id == fl.id, Approval.status == "Pending"):
            a.status, a.comment = "Rejected", "Withdrawn: rate now meets the rate card"


def assert_rates_cleared(db: Session, sow: Sow):
    bad = [f for f in db.query(ForecastLine).filter(ForecastLine.sow_id == sow.id) if f.rate_status in ("Pending", "Rejected")]
    if bad:
        raise HTTPException(400, f"{len(bad)} resource line(s) are below the rate card and need Finance approval first "
                                 f"({', '.join(f.role for f in bad[:3])})")


# ------------------------------------------------------------------ onboarding checklist
ONBOARDING = [
    ("sow_signed", "SOW signed", True),
    ("po_received", "Client PO received", True),
    ("people_codes", "Project and job codes created in Zoho People", False),
    ("job_codes_mapped", "Job codes mapped to the SOW in Project 360", True),
    ("team_rostered", "Team rostered on the account", True),
    ("client_access", "Client system access and IDs issued to the team", False),
    ("procurement_setup", "Client procurement portal set up (e.g. Fieldglass / Ariba)", False),
    ("billing_contact", "Billing contact and invoice address confirmed", False),
]


def ensure_onboarding(db: Session, project: Project):
    have = {t.key for t in db.query(OnboardingTask).filter(OnboardingTask.project_id == project.id)}
    for i, (key, title, auto) in enumerate(ONBOARDING):
        if key not in have:
            db.add(OnboardingTask(project_id=project.id, key=key, title=title, sort=i, auto=auto, done=False))
    db.flush()


def refresh_onboarding(db: Session, project: Project) -> list[OnboardingTask]:
    ensure_onboarding(db, project)
    sows = db.query(Sow).filter(Sow.project_id == project.id).all()
    sow_ids = [s.id for s in sows] or [-1]
    facts = {
        "sow_signed": any(s.status == "Signed" for s in sows),
        "po_received": db.query(PurchaseOrder).filter(PurchaseOrder.sow_id.in_(sow_ids), PurchaseOrder.status == "Received").count() > 0,
        "job_codes_mapped": db.query(JobCodeMap).filter(JobCodeMap.sow_id.in_(sow_ids)).count() > 0,
        "team_rostered": db.query(RosterEntry).filter(RosterEntry.sow_id.in_(sow_ids)).count() > 0,
    }
    tasks = db.query(OnboardingTask).filter(OnboardingTask.project_id == project.id).order_by(OnboardingTask.sort).all()
    for t in tasks:
        if t.auto:
            if facts.get(t.key) and not t.done:
                t.done, t.done_at = True, datetime.utcnow()
            elif not facts.get(t.key) and t.done:
                t.done, t.done_at = False, None
    return tasks


def onboarding_summary(db: Session, project: Project) -> dict:
    tasks = refresh_onboarding(db, project)
    done = sum(1 for t in tasks if t.done)
    return {"tasks": [t.to_dict() for t in tasks], "done": done, "total": len(tasks), "ready_for_billing": done == len(tasks)}


@events.on("intake.accepted")
def _onboarding_on_accept(db: Session, payload: dict):
    p = db.get(Project, payload["project_id"])
    if p:
        ensure_onboarding(db, p)
