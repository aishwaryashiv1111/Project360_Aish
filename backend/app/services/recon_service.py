"""Month-end timesheet reconciliation: replaces the manual CTR spreadsheet work in the CFO's process.

For one client account and one month it:
  1. maps every CTR line to a SOW + team using the job-code map (no manual tagging),
  2. checks the account roster against the CTR (missing staff, staff not on roster),
  3. finds timesheet defaulters (logged days < expected working days after leave and holidays),
  4. compares forecast vs actual mandays per staff per SOW,
  5. computes invoiceable value (actual days x SOW day rate) and cost.
"""
from collections import defaultdict
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..config import settings
from ..models import (RECON_FLOW, Account, Employee, ForecastLine, Holiday, JobCodeMap, Leave, Project, Reconciliation,
                      RosterEntry, Sow, Timesheet, User)
from . import events
from .common import month_bounds, month_days, r2

REVIEW_TITLES = {"SOW Lead Reviewed": ("SOW Lead", "PMO Lead", "PMO Head"),
                 "PMO Lead Reviewed": ("PMO Lead", "PMO Head"),
                 "Approved": ("PMO Head",)}


def apply_job_code_map(db: Session, start, end) -> int:
    maps = {m.job_code.strip().lower(): m for m in db.query(JobCodeMap).all()}
    n = 0
    q = db.query(Timesheet).filter(Timesheet.work_date >= start, Timesheet.work_date <= end, Timesheet.sow_id.is_(None))
    for ts in q:
        m = maps.get((ts.job_code or "").strip().lower())
        if m:
            ts.sow_id, ts.team = m.sow_id, ts.team or m.team
            n += 1
    return n


def _working_days(db: Session, month: str, location: str, onboard, offboard) -> tuple[list, int]:
    start, end = month_bounds(month)
    hols = {h.day for h in db.query(Holiday).filter(Holiday.location == location, Holiday.day >= start, Holiday.day <= end)}
    days, hol_count = [], 0
    for d in month_days(month):
        if d.weekday() >= 5:
            continue
        if (onboard and d < onboard) or (offboard and d > offboard):
            continue
        if d in hols:
            hol_count += 1
            continue
        days.append(d)
    return days, hol_count


def build(db: Session, account_id: int, month: str) -> Reconciliation:
    account = db.get(Account, account_id)
    if not account:
        raise HTTPException(404, "Account not found")
    start, end = month_bounds(month)
    hpd = settings.hours_per_day
    mapped_now = apply_job_code_map(db, start, end)

    sows = (db.query(Sow).join(Project, Sow.project_id == Project.id).filter(Project.account_id == account_id).all())
    sow_ids = {s.id for s in sows}
    sow_by_id = {s.id: s for s in sows}

    roster = [r for r in db.query(RosterEntry).filter(RosterEntry.account_id == account_id)
              if (not r.onboard_date or r.onboard_date <= end) and (not r.offboard_date or r.offboard_date >= start)]
    roster_emp_ids = {r.employee_id for r in roster}

    ts_all = db.query(Timesheet).filter(Timesheet.work_date >= start, Timesheet.work_date <= end).all()
    ts_account = [t for t in ts_all if (t.sow_id in sow_ids) or (t.sow_id is None and t.employee_id in roster_emp_ids)]
    unmapped = defaultdict(lambda: {"hours": 0.0, "staff": set(), "project_description": None})
    approved = lambda t: (t.approval_status or "Approved") == "Approved"  # only Approved days are billable (E07-S06)
    for t in ts_all:
        if t.sow_id is None and (t.employee_id in roster_emp_ids):
            u = unmapped[t.job_code or "(blank)"]
            u["hours"] += t.hours
            u["staff"].add(t.staff_name)
            u["project_description"] = t.project_description

    employees = {e.id: e for e in db.query(Employee).all()}
    forecast = {}
    for fl in db.query(ForecastLine).filter(ForecastLine.sow_id.in_(sow_ids or {-1})):
        forecast[(fl.sow_id, fl.employee_id)] = fl

    # actuals per (employee, sow): billable hours are Approved only. For the defaulter check a day counts once it is
    # submitted (Approved or Pending); Not Submitted days are not submitted, so they are still missing.
    def _blank():
        return {"hours": 0.0, "logged_hours": 0.0, "unapproved": defaultdict(float), "dates": set(), "job_codes": set(),
                "team": None, "managers": set()}
    actual = defaultdict(_blank)
    for t in ts_account:
        if t.sow_id is None:
            continue
        a = actual[(t.employee_id, t.sow_id)]
        if t.approval_status != "Not Submitted":
            a["logged_hours"] += t.hours
            a["dates"].add(t.work_date)
        if approved(t):
            a["hours"] += t.hours
        else:
            a["unapproved"][t.approval_status] += t.hours
        a["job_codes"].add(t.job_code or "")
        a["team"] = a["team"] or t.team
        if t.approving_manager:
            a["managers"].add(t.approving_manager)

    leaves = defaultdict(float)
    leave_dates = defaultdict(set)
    for lv in db.query(Leave).filter(Leave.day >= start, Leave.day <= end):
        leaves[lv.employee_id] += lv.days
        leave_dates[lv.employee_id].add(lv.day)

    lines, defaulters, missing, unapproved_time = [], [], [], []
    keys = set(actual.keys())
    for r in roster:  # rostered staff should appear even if they logged nothing
        sid = r.sow_id or next((s for (e, s) in actual if e == r.employee_id), None)
        if sid:
            keys.add((r.employee_id, sid))
    for (emp_id, sow_id) in sorted(keys, key=lambda k: (k[1] or 0, employees.get(k[0]).name if employees.get(k[0]) else "")):
        emp = employees.get(emp_id)
        sow = sow_by_id.get(sow_id)
        a = actual.get((emp_id, sow_id)) or _blank()
        fl = forecast.get((sow_id, emp_id))
        ros = next((r for r in roster if r.employee_id == emp_id), None)
        wdays, hols = _working_days(db, month, emp.location if emp else "India", ros.onboard_date if ros else None,
                                    ros.offboard_date if ros else None)
        leave_days = leaves.get(emp_id, 0.0)
        expected = max(len(wdays) - leave_days, 0)
        actual_days = a["hours"] / hpd
        submitted_days = a["logged_hours"] / hpd
        unapproved = {st: h / hpd for st, h in a["unapproved"].items()}
        fc_days = float((fl.mandays or {}).get(month, 0)) if fl else 0.0
        bill = fl.bill_rate_day if fl else 0.0
        cost_rate = fl.cost_rate_day if fl and fl.cost_rate_day else (emp.cost_rate_day if emp else 0.0)
        missing_dates = [d.isoformat() for d in wdays if d not in a["dates"] and d not in leave_dates[emp_id]]
        line = {
            "employee_id": emp_id, "staff_name": emp.name if emp else "Unknown", "emp_code": emp.emp_code if emp else None,
            "sow_id": sow_id, "sow_number": sow.number if sow else None, "team": a["team"] or (fl.team if fl else None) or (ros.team if ros else None),
            "role": fl.role if fl else None, "job_codes": sorted(a["job_codes"]), "approving_managers": sorted(a["managers"]),
            "working_days": len(wdays), "holidays": hols, "leave_days": leave_days, "expected_days": r2(expected),
            "forecast_days": r2(fc_days), "actual_hours": r2(a["hours"]), "actual_days": r2(actual_days),
            "variance_days": r2(actual_days - fc_days), "submitted_days": r2(submitted_days),
            "pending_days": r2(unapproved.get("Pending", 0.0)), "not_submitted_days": r2(unapproved.get("Not Submitted", 0.0)),
            "unapproved_days": r2(sum(unapproved.values())), "bill_rate_day": bill, "cost_rate_day": cost_rate,
            "invoiceable_value": r2(actual_days * bill), "cost": r2(actual_days * cost_rate),
            "no_rate": fl is None, "on_roster": emp_id in roster_emp_ids,
        }
        lines.append(line)
        for st, d in sorted(unapproved.items()):
            unapproved_time.append({"staff_name": line["staff_name"], "emp_code": line["emp_code"], "sow_number": line["sow_number"],
                                    "status": st, "days": r2(d)})
        if emp_id in roster_emp_ids and submitted_days + 0.001 < expected:
            defaulters.append({"staff_name": line["staff_name"], "emp_code": line["emp_code"], "sow_number": line["sow_number"],
                               "expected_days": line["expected_days"], "logged_days": line["submitted_days"],
                               "missing_dates": missing_dates[:31]})

    logged_emp = {t.employee_id for t in ts_account}
    for r in roster:
        if r.employee_id not in logged_emp:
            e = employees.get(r.employee_id)
            missing.append({"staff_name": e.name if e else "?", "emp_code": e.emp_code if e else None, "team": r.team})
    not_on_roster = sorted({(t.staff_name, t.emp_code) for t in ts_account if t.employee_id not in roster_emp_ids})

    per_sow = defaultdict(lambda: {"forecast_days": 0.0, "actual_days": 0.0, "invoiceable_value": 0.0, "cost": 0.0})
    for ln in lines:
        p = per_sow[ln["sow_id"]]
        for k in ("forecast_days", "actual_days", "invoiceable_value", "cost"):
            p[k] += ln[k]
    sow_summary = []
    for sid, p in per_sow.items():
        s = sow_by_id.get(sid)
        sow_summary.append({"sow_id": sid, "sow_number": s.number if s else None, "title": s.title if s else None,
                            "currency": s.currency if s else None, **{k: r2(v) for k, v in p.items()},
                            "margin": r2(p["invoiceable_value"] - p["cost"])})

    snapshot = {
        "account": account.name, "month": month, "built_at": datetime.utcnow().isoformat(), "hours_per_day": hpd,
        "lines": lines, "sow_summary": sow_summary, "auto_mapped_lines": mapped_now,
        "exceptions": {
            "defaulters": defaulters, "missing_from_ctr": missing,
            "not_on_roster": [{"staff_name": n, "emp_code": c} for n, c in not_on_roster],
            "unapproved_time": unapproved_time,
            "unmapped_job_codes": [{"job_code": k, "hours": r2(v["hours"]), "days": r2(v["hours"] / hpd), "staff": sorted(v["staff"]),
                                    "project_description": v["project_description"]} for k, v in unmapped.items()],
            "lines_without_rate": [{"staff_name": ln["staff_name"], "sow_number": ln["sow_number"]} for ln in lines if ln["no_rate"] and ln["actual_days"]],
        },
        "totals": {"forecast_days": r2(sum(l["forecast_days"] for l in lines)), "actual_days": r2(sum(l["actual_days"] for l in lines)),
                   "invoiceable_value": r2(sum(l["invoiceable_value"] for l in lines)), "cost": r2(sum(l["cost"] for l in lines))},
    }
    rec = db.query(Reconciliation).filter(Reconciliation.account_id == account_id, Reconciliation.month == month).first()
    if rec and rec.status == "Approved":
        raise HTTPException(400, "This month is already approved; reopen it before rebuilding")
    if not rec:
        rec = Reconciliation(account_id=account_id, month=month, reviews=[])
        db.add(rec)
    rec.snapshot = snapshot
    rec.status = "Draft"
    rec.reviews = list(rec.reviews or []) + [{"at": datetime.utcnow().isoformat(), "action": "Rebuilt", "by": None}]
    db.flush()
    return rec


def _reviewers_this_cycle(rec: Reconciliation) -> set:
    """Who has signed a level since the reconciliation last went back to Draft (rebuilt, sent back or reopened)."""
    ids, names = set(), set()  # names only for entries written before ids were stored
    for r in rec.reviews or []:
        if r.get("action") in RECON_FLOW[1:]:
            (ids.add(r["by_id"]) if r.get("by_id") else names.add(r.get("by")))
        else:
            ids.clear()
            names.clear()
    return ids, names


def review(db: Session, rec: Reconciliation, user: User, comment: str | None, reject: bool = False) -> Reconciliation:
    if reject:
        if rec.status == "Draft":
            raise HTTPException(400, "The reconciliation is already in Draft")
        # Sending back needs the title that may do the next level; an approved month needs the PMO Head.
        needed = REVIEW_TITLES["Approved"] if rec.status == "Approved" else REVIEW_TITLES[RECON_FLOW[RECON_FLOW.index(rec.status) + 1]]
        if user.role != "admin" and (user.title or "") not in needed:
            raise HTTPException(403, f"Sending back from '{rec.status}' must be done by: {', '.join(needed)}")
        rec.status = "Draft"
        rec.reviews = list(rec.reviews) + [{"at": datetime.utcnow().isoformat(), "action": "Sent back", "by": user.name, "by_id": user.id,
                                            "comment": comment}]
        return rec
    idx = RECON_FLOW.index(rec.status)
    if idx >= len(RECON_FLOW) - 1:
        raise HTTPException(400, "Already approved")
    nxt = RECON_FLOW[idx + 1]
    allowed = REVIEW_TITLES[nxt]
    if user.role != "admin" and (user.title or "") not in allowed:
        raise HTTPException(403, f"'{nxt}' must be done by: {', '.join(allowed)}")
    ids, names = _reviewers_this_cycle(rec)
    if user.id in ids or user.name in names:  # applies to admin too
        raise HTTPException(403, "Each sign-off level must be done by a different person")
    if nxt == "Approved" and rec.snapshot.get("exceptions", {}).get("unmapped_job_codes") and not comment:
        raise HTTPException(400, "There are unmapped job codes. Map them or add a comment explaining why you approve anyway")
    rec.status = nxt
    rec.reviews = list(rec.reviews) + [{"at": datetime.utcnow().isoformat(), "action": nxt, "by": user.name, "by_id": user.id,
                                        "title": user.title, "comment": comment}]
    if nxt == "Approved":
        events.emit(db, "recon.approved", {"reconciliation_id": rec.id, "account_id": rec.account_id, "month": rec.month,
                                           "invoiceable_value": rec.snapshot.get("totals", {}).get("invoiceable_value")})
    return rec
