"""Controls from the SLT deck: maker-checker approvals, onboarding checklist, rate-card checks."""
from datetime import date, datetime

from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..models import (
    Approval,
    ForecastLine,
    Invoice,
    JobCodeMap,
    OnboardingTask,
    Project,
    PurchaseOrder,
    RateCard,
    RosterEntry,
    Sow,
    User,
)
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
    if a.requested_by == user.id:  # maker-checker applies to everyone, admin included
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
def norm(v) -> str:
    """Matching form of a class, role or location: no spaces at the ends, any case."""
    return str(v or "").strip().casefold()


def valid_on(card: RateCard, on: date | None) -> bool:
    return on is None or ((card.valid_from is None or card.valid_from <= on) and (card.valid_to is None or card.valid_to >= on))


def find_rate(db: Session, role: str, location: str, currency: str, grade: str | None = None, on: date | None = None,
              cards: list[RateCard] | None = None) -> RateCard | None:
    """The rate card row for a forecast line. A line with a class (E06-S04) matches class, role and location ignoring
    spaces at the ends and case, in the currency, valid on `on` (the latest Valid From wins). A line without a class
    keeps the original exact match on role and location against rows without a class."""
    if not norm(grade):
        return db.query(RateCard).filter(RateCard.role == role, RateCard.location == location, RateCard.currency == currency,
                                         or_(RateCard.grade.is_(None), RateCard.grade == "")).first()
    rows = cards if cards is not None else db.query(RateCard).all()
    found = [c for c in rows if (norm(c.grade), norm(c.role), norm(c.location)) == (norm(grade), norm(role), norm(location))
             and c.currency == currency and valid_on(c, on)]
    return max(found, key=lambda c: (c.valid_from or date.min, c.id), default=None)


def first_month(fl: ForecastLine) -> date | None:
    months = sorted(m for m, d in (fl.mandays or {}).items() if float(d or 0))
    return date(int(months[0][:4]), int(months[0][5:7]), 1) if months else None


def check_rate(db: Session, fl: ForecastLine, user: User | None, cards: list[RateCard] | None = None):
    sow = db.get(Sow, fl.sow_id)
    card = find_rate(db, fl.role, fl.location, sow.currency, fl.grade, first_month(fl), cards)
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
