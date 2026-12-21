"""E09-S07: the client confirms the monthly timesheet pack before the month's T&M invoice is submitted.

Each SOW-month pack is sent as version 1; a re-issue is a new version and only the latest version counts. The account
setting 'Invoice needs client confirmation' holds the month's Monthly invoice in Draft until that latest version is
Confirmed. Money is never touched here."""
from datetime import date, timedelta

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..models import Account, Invoice, Project, Sow, TimesheetPackConfirmation, User
from .common import parse_date

REPLIES = ("Confirmed", "Changes requested")


def _date(v, label: str) -> date | None:
    try:
        d = parse_date(v)
    except ValueError:
        raise HTTPException(422, f"{label} is not a date") from None
    if d and d > date.today():
        raise HTTPException(422, f"{label} cannot be in the future")
    return d


def versions(db: Session, sow_id: int, month: str | None = None) -> list[TimesheetPackConfirmation]:
    q = db.query(TimesheetPackConfirmation).filter(TimesheetPackConfirmation.sow_id == sow_id)
    if month:
        q = q.filter(TimesheetPackConfirmation.month == month)
    return q.order_by(TimesheetPackConfirmation.month, TimesheetPackConfirmation.version).all()


def latest(db: Session, sow_id: int, month: str) -> TimesheetPackConfirmation | None:
    return (db.query(TimesheetPackConfirmation).filter(TimesheetPackConfirmation.sow_id == sow_id, TimesheetPackConfirmation.month == month)
            .order_by(TimesheetPackConfirmation.version.desc()).first())


def as_dict(db: Session, p: TimesheetPackConfirmation, latest_version: int | None = None) -> dict:
    u = db.get(User, p.sent_by_id) if p.sent_by_id else None
    if latest_version is None:
        lt = latest(db, p.sow_id, p.month)
        latest_version = lt.version if lt else p.version
    return {**p.to_dict(), "sent_by": u.name if u else None, "latest": p.version == latest_version}


def list_dicts(db: Session, sow_id: int, month: str | None = None) -> list[dict]:
    rows = versions(db, sow_id, month)
    top = {}
    for p in rows:
        top[p.month] = max(top.get(p.month, 0), p.version)
    return [as_dict(db, p, top[p.month]) for p in rows]


def send(db: Session, sow: Sow, month: str, user: User, sent_to: str | None, sent_on=None, reissue: bool = False) -> TimesheetPackConfirmation:
    """Mark the pack Sent to client (version 1), or re-issue it as the next version."""
    sent_to = (sent_to or "").strip()
    if not sent_to:
        raise HTTPException(422, "Say who the pack was sent to")
    on = _date(sent_on, "Sent on") or date.today()
    last = latest(db, sow.id, month)
    if last and not reissue:
        raise HTTPException(409, f"The {month} pack is already sent (v{last.version}, {last.status}). Re-issue it to send a new version.")
    if last:
        inv = (db.query(Invoice).filter(Invoice.sow_id == sow.id, Invoice.period == month, Invoice.kind == "Monthly",
                                        Invoice.status.notin_(["Draft", "Cancelled"])).first())
        if inv:
            raise HTTPException(409, f"The {month} invoice {inv.number or f'#{inv.id}'} is already {inv.status}, so the pack "
                                     "cannot be re-issued. Ask finance to cancel or write off that invoice first.")
    if last and on < last.sent_on:
        raise HTTPException(422, f"A re-issue cannot be dated before v{last.version} was sent ({last.sent_on.isoformat()})")
    p = TimesheetPackConfirmation(sow_id=sow.id, month=month, version=(last.version + 1) if last else 1, sent_on=on,
                                  sent_by_id=user.id, sent_to=sent_to, status="Sent")
    db.add(p)
    db.flush()
    return p


def record_reply(db: Session, p: TimesheetPackConfirmation, status: str | None, confirmed_by: str | None, comment: str | None,
                 replied_on=None) -> TimesheetPackConfirmation:
    """The client's reply to the latest version: Confirmed (by whom, date) or Changes requested (comment)."""
    if status not in REPLIES:
        raise HTTPException(422, "The reply is Confirmed or Changes requested")
    last = latest(db, p.sow_id, p.month)
    if last.id != p.id:
        raise HTTPException(409, f"v{p.version} was re-issued as v{last.version}: record the reply on v{last.version}")
    if p.status != "Sent":
        raise HTTPException(409, f"v{p.version} is already {p.status}. Re-issue the pack to send a new version.")
    confirmed_by, comment = (confirmed_by or "").strip() or None, (comment or "").strip() or None
    if status == "Confirmed" and not confirmed_by:
        raise HTTPException(422, "Say who at the client confirmed the pack")
    if status == "Changes requested" and not comment:
        raise HTTPException(422, "Say what the client asked to change")
    on = _date(replied_on, "Reply date") or date.today()
    if on < p.sent_on:
        raise HTTPException(422, f"The reply cannot be dated before the pack was sent ({p.sent_on.isoformat()})")
    p.status, p.confirmed_by, p.confirmed_on, p.comment = status, confirmed_by, on, comment
    return p


def needs_confirmation(db: Session, sow: Sow | None) -> bool:
    proj = db.get(Project, sow.project_id) if sow else None
    acc = db.get(Account, proj.account_id) if proj else None
    return bool(acc and acc.invoice_needs_client_confirmation)


def invoice_block(db: Session, inv: Invoice) -> str | None:
    """Why the month's T&M invoice cannot leave Draft yet, or None. Applies to Monthly invoices only."""
    if inv.kind != "Monthly" or inv.status != "Draft" or not inv.period:
        return None
    sow = db.get(Sow, inv.sow_id)
    if not needs_confirmation(db, sow):
        return None
    p = latest(db, inv.sow_id, inv.period)
    if p and p.status == "Confirmed":
        return None
    where = "Record the client's confirmation on the SOW (Client SOW tracker → timesheet pack)."
    if not p:
        return f"The client must confirm the {inv.period} timesheet pack before this invoice is submitted. The pack has not been sent yet. {where}"
    state = f"v{p.version} is {p.status}" + (f" since {p.sent_on.isoformat()}" if p.status == "Sent" else "")
    return f"The client must confirm the {inv.period} timesheet pack before this invoice is submitted: {state}. {where}"


def working_days_between(start: date, end: date) -> int:
    """Mon-Fri days after start, up to and including end."""
    n, d = 0, start + timedelta(days=1)
    while d <= end:
        if d.weekday() < 5:
            n += 1
        d += timedelta(days=1)
    return n


def waiting(db: Session, today: date, days: int) -> list[tuple[TimesheetPackConfirmation, int]]:
    """Latest versions still Sent after more than `days` working days."""
    top = {}
    for p in db.query(TimesheetPackConfirmation):
        k = (p.sow_id, p.month)
        if k not in top or p.version > top[k].version:
            top[k] = p
    out = []
    for p in top.values():
        if p.status == "Sent":
            n = working_days_between(p.sent_on, today)
            if n > days:
                out.append((p, n))
    return sorted(out, key=lambda x: -x[1])
