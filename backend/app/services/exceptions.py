"""Exception engine: people manage exceptions, the system handles the flow. Every rule returns rows of
{area, severity, type, title, detail, link}. The daily digest sends them to the owning team."""
import logging
import smtplib
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from email.message import EmailMessage

from sqlalchemy.orm import Session

from ..config import settings
from ..models import (
    Approval,
    Deal,
    Employee,
    ForecastLine,
    Holiday,
    IntegrationRun,
    Invoice,
    Leave,
    OnboardingTask,
    PmoIntake,
    Project,
    PurchaseOrder,
    RosterEntry,
    Sow,
    Timesheet,
    User,
)
from . import events

log = logging.getLogger("p360.exceptions")
SEV_ORDER = {"high": 0, "medium": 1, "low": 2}


def _x(area, sev, typ, title, detail, link):
    return {"area": area, "severity": sev, "type": typ, "title": title, "detail": detail, "link": link}


def compute(db: Session, today: date | None = None) -> list[dict]:
    today = today or date.today()
    now = datetime.utcnow()
    out = []
    sows = {s.id: s for s in db.query(Sow)}
    projects = {p.id: p for p in db.query(Project)}

    # --- Sales / CRM
    for d in db.query(Deal).filter(Deal.crm_sync_error.isnot(None)):
        out.append(_x("Sales", "high", "crm_sync", f"Zoho CRM deal not handed over: {d.name}", d.crm_sync_error, f"/deals/{d.id}"))

    # --- PMO
    for i in db.query(PmoIntake).filter(PmoIntake.status == "New"):
        age = (now - i.created_at).days
        if age >= 2:
            d = db.get(Deal, i.deal_id)
            out.append(_x("PMO", "medium", "intake_waiting", f"Closed-Won deal waiting {age} days in PMO inbox", d.name if d else "", "/intakes"))

    month_start = today.replace(day=1)
    hols = {(h.location, h.day) for h in db.query(Holiday).filter(Holiday.day >= month_start, Holiday.day <= today)}
    leave = {(lv.employee_id, lv.day) for lv in db.query(Leave).filter(Leave.day >= month_start, Leave.day <= today)}
    logged = defaultdict(set)
    for t in db.query(Timesheet).filter(Timesheet.work_date >= month_start, Timesheet.work_date < today):
        logged[t.employee_id].add(t.work_date)
    emps = {e.id: e for e in db.query(Employee)}
    seen = set()
    for r in db.query(RosterEntry):
        if r.employee_id in seen or (r.offboard_date and r.offboard_date < month_start):
            continue
        seen.add(r.employee_id)
        e = emps.get(r.employee_id)
        if not e:
            continue
        d, missing = month_start, 0
        while d < today:
            if d.weekday() < 5 and (e.location, d) not in hols and (e.id, d) not in leave and (not r.onboard_date or d >= r.onboard_date) \
                    and d not in logged[e.id]:
                missing += 1
            d += timedelta(days=1)
        if missing >= 2:
            out.append(_x("PMO", "high" if missing >= 5 else "medium", "missing_timesheets",
                          f"{e.name}: {missing} working day(s) without a timesheet this month", e.emp_code, "/timesheets"))

    since = today - timedelta(days=45)
    unapproved = Counter(t.staff_name for t in db.query(Timesheet).filter(Timesheet.work_date >= since, Timesheet.approval_status != "Approved"))
    for name, n in unapproved.items():
        out.append(_x("PMO", "medium", "unapproved_time", f"{name}: {n} timesheet line(s) not approved", "Chase the approving manager", "/timesheets"))
    unmapped = Counter(t.job_code or "(blank)" for t in db.query(Timesheet).filter(Timesheet.work_date >= since, Timesheet.sow_id.is_(None)))
    for jc, n in unmapped.items():
        out.append(_x("PMO", "medium", "unmapped_job_code", f"Job code {jc} is not mapped to a SOW", f"{n} timesheet line(s) can't be billed", "/timesheets"))

    for s in sows.values():
        if s.status != "Signed":
            continue
        p = projects.get(s.project_id)
        has_ext = any(x.parent_sow_id == s.id for x in sows.values())
        if s.end_date and not has_ext:
            days = (s.end_date - today).days
            if days < 0 and p and p.status == "Active":
                out.append(_x("PMO", "high", "sow_expired", f"{s.number} ended {-days} days ago; project still active", "Raise an extension SOW or close the project", f"/sows/{s.id}"))
            elif 0 <= days <= 30:
                out.append(_x("PMO", "medium", "sow_expiring", f"{s.number} ends in {days} days with no extension", s.title, f"/sows/{s.id}"))
        invoiced = sum(i.subtotal for i in db.query(Invoice).filter(Invoice.sow_id == s.id, Invoice.status != "Cancelled"))
        if s.value and invoiced >= 0.9 * s.value:
            out.append(_x("Finance", "high" if invoiced > s.value else "medium", "sow_burn",
                          f"{s.number} has invoiced {invoiced / s.value * 100:.0f}% of its value", f"{s.currency} {invoiced:,.0f} of {s.value:,.0f}", f"/sows/{s.id}"))

    for po in db.query(PurchaseOrder):
        s = sows.get(po.sow_id)
        if not s:
            continue
        if po.status in ("Requested", "Awaiting Client Approval"):
            age = (today - po.requested_on).days if po.requested_on else 0
            if age > 14:
                out.append(_x("PMO", "high", "po_missing", f"No PO for {s.number} after {age} days", "Work may be running without a PO", "/purchase-orders"))
            if po.next_follow_up and po.next_follow_up < today:
                out.append(_x("PMO", "medium", "po_follow_up", f"PO follow-up overdue for {s.number}", f"Due {po.next_follow_up.isoformat()}", "/purchase-orders"))
        elif po.status == "Received":
            used = sum(i.subtotal for i in db.query(Invoice).filter(Invoice.po_id == po.id, Invoice.status != "Cancelled"))
            left = po.amount - used
            if po.amount and left < 0.2 * po.amount:
                out.append(_x("Finance", "high" if left <= 0 else "medium", "po_low", f"PO {po.po_number} has {left / po.amount * 100:.0f}% left",
                              f"{po.currency} {left:,.0f} remaining on {s.number}", "/purchase-orders"))
            if po.valid_to and (po.valid_to - today).days <= 30:
                out.append(_x("Finance", "high" if po.valid_to < today else "medium", "po_expiry",
                              f"PO {po.po_number} {'expired' if po.valid_to < today else 'expires'} {po.valid_to.isoformat()}", s.number, "/purchase-orders"))

    for fl in db.query(ForecastLine).filter(ForecastLine.rate_status.in_(["Pending", "Rejected"])):
        s = sows.get(fl.sow_id)
        out.append(_x("Finance", "medium", "rate_mismatch", f"{s.number if s else ''}: {fl.role} below rate card ({fl.rate_status})",
                      f"{fl.bill_rate_day:,.0f}/day vs {fl.standard_rate_day or 0:,.0f}", f"/sows/{fl.sow_id}"))

    recent = {sows[t.sow_id].project_id for t in db.query(Timesheet).filter(Timesheet.work_date >= today - timedelta(days=30), Timesheet.sow_id.isnot(None)) if t.sow_id in sows}
    for p in projects.values():
        if p.status == "Active" and p.id not in recent:
            out.append(_x("PMO", "low", "project_inactive", f"{p.code} is Active but has no timesheets for 30 days", p.name, f"/projects/{p.id}"))
        if p.status in ("Initiated", "Active") and (now - p.created_at).days > 14:
            open_tasks = db.query(OnboardingTask).filter(OnboardingTask.project_id == p.id, OnboardingTask.done.is_(False)).count()
            if open_tasks:
                out.append(_x("PMO", "medium", "onboarding", f"{p.code}: onboarding has {open_tasks} open step(s)", p.name, f"/projects/{p.id}"))

    # E09-S07: timesheet packs sent to the client and not confirmed after the agreed working days
    from .pack_confirmation import waiting
    for pk, n in waiting(db, today, settings.confirmation_days):
        s = sows.get(pk.sow_id)
        row = _x("PMO", "high" if n > 2 * settings.confirmation_days else "medium", "pack_unconfirmed",
                 f"{s.number if s else pk.sow_id} {pk.month} timesheet pack v{pk.version} waiting {n} working days for client confirmation",
                 f"Sent {pk.sent_on.isoformat()} to {pk.sent_to}. Chase the client or record the reply.", f"/sows/{pk.sow_id}")
        row.update(sow_id=pk.sow_id, sow_number=s.number if s else None, month=pk.month, version=pk.version, days_waiting=n)
        out.append(row)

    # --- Finance
    for inv in db.query(Invoice).filter(Invoice.status == "Submitted"):
        if inv.due_date and inv.due_date < today:
            out.append(_x("Finance", "high" if (today - inv.due_date).days > 30 else "medium", "invoice_overdue",
                          f"Invoice {inv.number} overdue {(today - inv.due_date).days} days", f"{inv.currency} {inv.total:,.2f}", "/invoices"))
        if (inv.accounting_status or "").lower() in ("void", "voided", "deleted"):
            out.append(_x("Finance", "high", "accounting_void", f"Invoice {inv.number} is void in the accounting system", "Cancel or re-issue it here", "/invoices"))
    for inv in db.query(Invoice).filter(Invoice.kind == "Monthly", Invoice.status != "Cancelled"):
        s = sows.get(inv.sow_id)
        fc = sum(float((fl.mandays or {}).get(inv.period, 0)) * fl.bill_rate_day for fl in db.query(ForecastLine).filter(ForecastLine.sow_id == inv.sow_id))
        if fc and abs(inv.subtotal - fc) / fc > 0.25:
            out.append(_x("Finance", "medium", "invoice_anomaly", f"{inv.number or 'Draft invoice'} differs {((inv.subtotal / fc) - 1) * 100:+.0f}% from forecast",
                          f"{s.number if s else ''} {inv.period}: {inv.currency} {inv.subtotal:,.0f} vs {fc:,.0f}", "/invoices"))
    for a in db.query(Approval).filter(Approval.status == "Pending"):
        if (now - a.created_at).days >= 2:
            out.append(_x("Finance", "medium", "approval_waiting", f"Approval waiting {(now - a.created_at).days} days", a.title, "/approvals"))

    out.sort(key=lambda x: (SEV_ORDER[x["severity"]], x["area"], x["type"]))
    return out


def summary(rows: list[dict]) -> dict:
    by = defaultdict(lambda: {"high": 0, "medium": 0, "low": 0})
    for r in rows:
        by[r["area"]][r["severity"]] += 1
    return {"total": len(rows), "high": sum(1 for r in rows if r["severity"] == "high"), "by_area": by}


AREA_ROLES = {"PMO": ("pmo",), "Finance": ("finance",), "Sales": ("sales",)}


def send_digest(db: Session) -> dict:
    rows = compute(db)
    sent, skipped = [], []
    for area, roles in AREA_ROLES.items():
        items = [r for r in rows if r["area"] == area]
        if not items:
            continue
        recipients = [u.email for u in db.query(User).filter(User.role.in_(roles), User.active.is_(True))]
        body = "\n".join(f"[{r['severity'].upper()}] {r['title']} — {r['detail']}  {settings.app_url}{r['link']}" for r in items)
        subject = f"Project 360 · {area} exceptions: {len(items)} ({sum(1 for r in items if r['severity'] == 'high')} high)"
        if settings.smtp_host and recipients:
            try:
                msg = EmailMessage()
                msg["Subject"], msg["From"], msg["To"] = subject, settings.smtp_from, ", ".join(recipients)
                msg.set_content(f"Exceptions needing attention today:\n\n{body}\n\nOpen Project 360 to act on them.")
                with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as s:
                    s.starttls()
                    if settings.smtp_user:
                        s.login(settings.smtp_user, settings.smtp_password)
                    s.send_message(msg)
                sent.append({"area": area, "to": recipients, "items": len(items)})
            except Exception as e:  # never let email break the digest
                log.warning("digest email failed: %s", e)
                skipped.append({"area": area, "reason": str(e)[:200]})
        else:
            skipped.append({"area": area, "reason": "SMTP not configured" if not settings.smtp_host else "no recipients", "items": len(items)})
    result = {"total": len(rows), "emailed": sent, "not_emailed": skipped, "at": datetime.utcnow().isoformat()}
    db.add(IntegrationRun(integration="exceptions_digest", mode="email" if settings.smtp_host else "in-app", status="success",
                          detail={"total": len(rows), "emailed": len(sent)}))
    events.emit(db, "exceptions.digest", {"total": len(rows), "summary": {k: dict(v) for k, v in summary(rows)["by_area"].items()}})
    return result
