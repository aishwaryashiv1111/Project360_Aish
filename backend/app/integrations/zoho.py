"""Zoho People + Zoho Analytics connectors.

ZOHO_MODE=mock  -> deterministic simulated data so the whole app works without credentials.
ZOHO_MODE=live  -> OAuth2 refresh-token flow against the configured Zoho data centre.
"""
import csv
import hashlib
import io
import json
import os
import random
import time
from datetime import date, datetime

import httpx
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Employee, IntegrationRun, JobCodeMap, Leave, RosterEntry, Sow, Timesheet
from ..services import events
from ..services.common import month_bounds, month_days, parse_date

_token_cache = {"token": None, "exp": 0.0}


class ZohoError(RuntimeError):
    pass


def access_token() -> str:
    if _token_cache["token"] and _token_cache["exp"] > time.time() + 60:
        return _token_cache["token"]
    if not (settings.zoho_client_id and settings.zoho_client_secret and settings.zoho_refresh_token):
        raise ZohoError("Zoho OAuth secrets are not set (ZOHO_CLIENT_ID / ZOHO_CLIENT_SECRET / ZOHO_REFRESH_TOKEN)")
    r = httpx.post(f"{settings.zoho_accounts_url}/oauth/v2/token", data={
        "refresh_token": settings.zoho_refresh_token, "client_id": settings.zoho_client_id,
        "client_secret": settings.zoho_client_secret, "grant_type": "refresh_token"}, timeout=20)
    data = r.json()
    if "access_token" not in data:
        raise ZohoError(f"Zoho token error: {data}")
    _token_cache.update(token=data["access_token"], exp=time.time() + int(data.get("expires_in", 3600)))
    return data["access_token"]


def _headers() -> dict:
    return {"Authorization": f"Zoho-oauthtoken {access_token()}"}


# ------------------------------------------------------------------ CTR normalisation
CTR_ALIASES = {
    "staff_name": ["staff name", "employee name", "name", "staff", "user"],
    "emp_code": ["employee id", "emp id", "employee code", "emp code", "erecno", "employeeid"],
    "job_code": ["job code", "jobcode", "job", "job name", "jobname"],
    "project_description": ["project description", "project", "project name", "projectname", "description"],
    "approving_manager": ["approving manager", "approver", "manager", "approved by"],
    "work_date": ["date", "work date", "workdate", "log date"],
    "hours": ["hours", "hrs", "total hours", "duration"],
}


def _norm(h: str) -> str:
    return (h or "").strip().lower().replace("_", " ")


def parse_ctr_csv(text: str) -> list[dict]:
    """Accepts the CTR either long (one row per person/day) or wide (one column per day of the month)."""
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    headers = reader.fieldnames or []
    colmap = {}
    for key, aliases in CTR_ALIASES.items():
        for h in headers:
            if _norm(h) in aliases:
                colmap[key] = h
                break
    date_cols = []
    if "work_date" not in colmap:
        for h in headers:
            try:
                date_cols.append((h, parse_date(h)))
            except ValueError:
                pass
    rows = []
    for raw in reader:
        base = {k: (raw.get(v) or "").strip() for k, v in colmap.items() if k not in ("work_date", "hours")}
        if not base.get("staff_name") and not base.get("emp_code"):
            continue
        if "work_date" in colmap:
            hrs = _hours(raw.get(colmap.get("hours", ""), "0"))
            if hrs:
                rows.append({**base, "work_date": parse_date(raw[colmap["work_date"]]), "hours": hrs})
        else:
            for h, d in date_cols:
                hrs = _hours(raw.get(h))
                if hrs:
                    rows.append({**base, "work_date": d, "hours": hrs})
    return rows


# Zoho Analytics timelog export (E07-S06): one row per person and job, one column per day, values in DAYS.
# Its last column is headed 'Total Divided Hours' but holds the row's total days.
TIMELOG_ALIASES = {
    "emp_code": ["emp id", "employee id"],
    "staff_name": ["emp name", "employee name"],
    "job_code": ["job name", "job code"],
    "project_description": ["project name"],
    "approving_manager": ["work item (manager)"],
    "job_description": ["description(job)", "description (job)"],
    "client_name": ["client name"],
    "status": ["status"],
    "total": ["total divided hours", "total divided days", "total days"],
}
TIMELOG_SOURCE = "timelog_upload"
MAX_DAY_VALUE = 1.5  # a day cell above this is hours, not days
TIMELOG_STATUSES = {"approved": "Approved", "pending": "Pending", "not submitted": "Not Submitted"}


def is_timelog_layout(headers: list[str]) -> bool:
    """The days layout is recognised by its 'Total Divided Hours' (or 'Total Days') column only, so an hours CTR that
    happens to have a Status column is never read as days."""
    return bool({_norm(h) for h in headers} & set(TIMELOG_ALIASES["total"]))


def _is_date(h) -> bool:
    try:
        return parse_date(h) is not None
    except ValueError:
        return False


def parse_timelog_csv(text: str) -> dict:
    """Parse the days layout. Returns {"rows": [one per person/job/status/day, with days and hours], "skipped": [...],
    "job_lines": n, "warnings": [...]}. Blank rows are dropped silently; the totals row and rows that cannot be read are skipped with a reason."""
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    headers = reader.fieldnames or []
    col = {}
    for key, aliases in TIMELOG_ALIASES.items():
        col[key] = next((h for a in aliases for h in headers if _norm(h) == a), None)
    date_cols = [(h, parse_date(h)) for h in headers if _is_date(h)]
    if not date_cols:
        raise ValueError("The timelog file has no day columns (headers like 01-Dec-2026).")
    agg, skipped, warnings, lines_read = {}, [], [], 0
    for raw in reader:
        rown = reader.line_num
        vals = {k: (str(raw.get(h) or "").strip() if h else "") for k, h in col.items()}
        if all(str(v or "").strip() == "" for v in raw.values()):
            continue
        who = vals["emp_code"] or vals["staff_name"]
        if "total" in who.lower() or not who:
            skipped.append({"row": rown, "reason": "totals row" if "total" in " ".join(str(v or "") for v in raw.values()).lower()
                            else "no Emp ID or Emp Name"})
            continue
        status = TIMELOG_STATUSES.get(vals["status"].lower(), vals["status"])
        if not status:
            skipped.append({"row": rown, "reason": f"{who}: no Status"})
            continue
        days, bad = [], None
        for h, d in date_cols:
            v = str(raw.get(h) or "").strip()
            if not v:
                continue
            try:
                n = float(v)
            except ValueError:
                bad = f"{who}: '{v}' on {h} is not a number of days"
                break
            if n > MAX_DAY_VALUE:
                raise ValueError(f"Row {rown}: {who} has {v} on {h}. The values look like hours, not days; "
                                 "the timelog file must give days (1, 0.5, 0.75).")
            if n:
                days.append((d, n))
        if bad:
            skipped.append({"row": rown, "reason": bad})
            continue
        if not days:
            skipped.append({"row": rown, "reason": f"{who}: no days logged"})
            continue
        row_total = sum(n for _, n in days)
        if col["total"] and vals["total"]:
            try:
                if abs(float(vals["total"]) - row_total) > 0.001:
                    warnings.append({"row": rown, "reason": f"{who}: days add up to {row_total:g}, Total column says {vals['total']}"})
            except ValueError:
                pass
        lines_read += 1
        base = {k: vals[k] or None for k in ("emp_code", "staff_name", "job_code", "project_description", "approving_manager",
                                              "job_description", "client_name")}
        for d, n in days:
            key = ((vals["emp_code"] or vals["staff_name"]).lower(), (vals["job_code"] or "").lower(), status, d)
            if key in agg:
                agg[key]["days"] += n
                agg[key]["file_rows"].add(rown)
            else:
                agg[key] = {**base, "status": status, "work_date": d, "days": n, "file_rows": {rown}}
    rows = list(agg.values())
    for r in rows:
        r["hours"] = r["days"] * settings.hours_per_day  # stored in hours like every other CTR line
    return {"rows": rows, "job_lines": lines_read, "skipped": skipped, "warnings": warnings,
            "first_day": min(d for _, d in date_cols), "last_day": max(d for _, d in date_cols)}


def timelog_report(rows: list[dict]) -> dict:
    by_status = {}
    for r in rows:
        by_status[r["status"]] = round(by_status.get(r["status"], 0.0) + r["days"], 4)
    return {
        "people": len({(r["emp_code"] or r["staff_name"] or "").lower() for r in rows}),
        "days": round(sum(r["days"] for r in rows), 4),
        "days_by_status": by_status,
        "months": sorted({r["work_date"].strftime("%Y-%m") for r in rows}),
    }


def _hours(v) -> float:
    if v in (None, ""):
        return 0.0
    s = str(v).strip()
    if ":" in s:
        h, m = s.split(":")[:2]
        return int(h) + int(m) / 60
    try:
        return float(s)
    except ValueError:
        return 0.0


def unique_names(employees) -> dict:
    """{lower-case name: employee} for names that belong to exactly one employee; a shared name never matches."""
    seen, out = set(), {}
    for e in employees:
        k = e.name.lower()
        if k in seen:
            out.pop(k, None)
        else:
            seen.add(k)
            out[k] = e
    return out


def name_counts(employees) -> dict:
    counts = {}
    for e in employees:
        counts[e.name.lower()] = counts.get(e.name.lower(), 0) + 1
    return counts


def ingest_ctr(db: Session, rows: list[dict], source: str) -> dict:
    """Upsert CTR lines; map to employees by code/name and to SOW+team by job code."""
    emps_code = {e.emp_code.lower(): e for e in db.query(Employee).all()}
    emps_name = unique_names(emps_code.values())
    from ..services.job_code_map import Matcher
    matcher = Matcher(db)  # job code (any spacing or case), then project and client (E07-S07)
    created = updated = unknown_staff = 0
    for r in rows:
        emp = emps_code.get((r.get("emp_code") or "").lower()) or emps_name.get((r.get("staff_name") or "").lower())
        status = r.get("status") or "Approved"
        ext = f"{(r.get('emp_code') or r.get('staff_name') or '').lower()}|{r['work_date']}|{(r.get('job_code') or '').lower()}"
        if status != "Approved":  # a Pending line must not overwrite the Approved line for the same day and job
            ext += f"|{status.lower()}"
        if len(ext) > 80:
            ext = "h:" + hashlib.sha1(ext.encode(), usedforsecurity=False).hexdigest()
        ts = db.query(Timesheet).filter(Timesheet.external_id == ext).first()
        m = matcher.match_line(r)
        fields = dict(employee_id=emp.id if emp else None, staff_name=r.get("staff_name") or (emp.name if emp else "?"),
                      emp_code=r.get("emp_code") or (emp.emp_code if emp else None), work_date=r["work_date"], hours=float(r["hours"]),
                      job_code=r.get("job_code"), project_description=r.get("project_description"),
                      approving_manager=r.get("approving_manager"), approval_status=status, client_name=r.get("client_name"),
                      job_description=r.get("job_description"), sow_id=m.sow_id if m else None, team=m.team if m else None,
                      job_code_map_id=m.id if m else None, source=source, external_id=ext)
        if ts:
            for k, v in fields.items():
                setattr(ts, k, v)
            updated += 1
        else:
            db.add(Timesheet(**fields))
            created += 1
        if not emp:
            unknown_staff += 1
    return {"rows": len(rows), "created": created, "updated": updated, "unknown_staff_lines": unknown_staff}


# ------------------------------------------------------------------ mock data
def _mock_ctr(db: Session, month: str) -> list[dict]:
    """Simulates Zoho People/Analytics output from the roster: 8h per working day, a few gaps and leave days."""
    rnd = random.Random(month)  # noqa: S311  # seeded mock data, reproducible per month
    start, end = month_bounds(month)
    rows = []
    leaves = {(lv.employee_id, lv.day) for lv in db.query(Leave).filter(Leave.day >= start, Leave.day <= end)}
    from ..models import Holiday
    hols = {(h.location, h.day) for h in db.query(Holiday).filter(Holiday.day >= start, Holiday.day <= end)}
    jc_by_sow = {}
    for m in db.query(JobCodeMap).all():
        jc_by_sow.setdefault(m.sow_id, m.job_code)
    for r in db.query(RosterEntry).all():
        emp = db.get(Employee, r.employee_id)
        sow = db.get(Sow, r.sow_id) if r.sow_id else None
        if not emp or not sow:
            continue
        job = jc_by_sow.get(sow.id, f"JC-{sow.number}")
        skip = rnd.random() < 0.25  # ~1 in 4 people are defaulters with some missing days
        for d in month_days(month):
            if d.weekday() >= 5 or (emp.id, d) in leaves or (emp.location, d) in hols or d >= date.today():
                continue
            if (r.onboard_date and d < r.onboard_date) or (r.offboard_date and d > r.offboard_date):
                continue
            if skip and d.day > 22:
                continue
            rows.append({"staff_name": emp.name, "emp_code": emp.emp_code, "job_code": job, "project_description": sow.title,
                         "approving_manager": "Kavitha R", "work_date": d, "hours": 8.0})
    return rows


# ------------------------------------------------------------------ Zoho People
def people_fetch_timelogs(db: Session, month: str) -> list[dict]:
    if settings.zoho_mode != "live":
        return _mock_ctr(db, month)
    start, end = month_bounds(month)
    rows, index = [], 0
    while True:
        r = httpx.get(f"{settings.zoho_people_url}/people/api/timetracker/gettimelogs", headers=_headers(), timeout=30, params={
            "fromDate": start.isoformat(), "toDate": end.isoformat(), "user": "all", "sIndex": index, "limit": 200,
            "dateFormat": "yyyy-MM-dd"})
        data = r.json().get("response", {})
        if data.get("status") not in (0, "0", None):
            raise ZohoError(f"Zoho People error: {data.get('errors') or data}")
        result = data.get("result", []) or []
        for t in result:
            rows.append({"staff_name": t.get("employeeFirstName", "") + " " + t.get("employeeLastName", ""),
                         "emp_code": t.get("employeeId") or t.get("erecno"), "job_code": t.get("jobName"),
                         "project_description": t.get("projectName"), "approving_manager": t.get("approvedBy"),
                         "work_date": parse_date(t.get("workDate")), "hours": _hours(t.get("hours") or t.get("totaltime"))})
        if len(result) < 200:
            break
        index += 200
    return rows


def people_fetch_employees() -> list[dict]:
    if settings.zoho_mode != "live":
        return []
    r = httpx.get(f"{settings.zoho_people_url}/people/api/forms/employee/getRecords", headers=_headers(),
                  params={"sIndex": 1, "limit": 200}, timeout=30)
    out = []
    for rec in r.json().get("response", {}).get("result", []) or []:
        for _, vals in rec.items():
            v = vals[0]
            out.append({"emp_code": v.get("EmployeeID"), "name": f"{v.get('FirstName', '')} {v.get('LastName', '')}".strip(),
                        "email": v.get("EmailID"), "designation": v.get("Designation"), "location": v.get("LocationName") or "India",
                        "zoho_id": v.get("Zoho_ID"),
                        **({"_ctc": v.get(settings.zoho_people_ctc_field)} if settings.zoho_people_ctc_field else {})})
    return out


# ------------------------------------------------------------------ Zoho Analytics
def analytics_fetch_ctr(db: Session, month: str) -> list[dict]:
    if settings.zoho_mode != "live":
        return _mock_ctr(db, month)
    start, end = month_bounds(month)
    cfg = json.dumps({"responseFormat": "csv", "criteria": f"\"Date\" >= '{start}' and \"Date\" <= '{end}'"})
    r = httpx.get(f"{settings.zoho_analytics_url}/restapi/v2/workspaces/{settings.zoho_analytics_workspace_id}/views/"
                  f"{settings.zoho_analytics_ctr_view_id}/data", params={"CONFIG": cfg}, timeout=60,
                  headers={**_headers(), "ZANALYTICS-ORGID": settings.zoho_analytics_org_id})
    if r.status_code >= 400:
        raise ZohoError(f"Zoho Analytics export failed {r.status_code}: {r.text[:300]}")
    return parse_ctr_csv(r.text)


def analytics_push(db: Session, tables: dict[str, list[dict]]) -> dict:
    """Push reporting tables to Zoho Analytics. Mock mode writes them to ./exports/ for inspection."""
    summary = {name: len(rows) for name, rows in tables.items()}
    if settings.zoho_mode != "live":
        os.makedirs("exports", exist_ok=True)
        for name, rows in tables.items():
            with open(f"exports/zoho_analytics_{name}.json", "w") as fh:
                json.dump(rows, fh, default=str, indent=1)
        return {"mode": "mock", "tables": summary, "written_to": "backend/exports/"}
    for name, rows in tables.items():
        view = os.getenv(f"ZOHO_ANALYTICS_VIEW_{name.upper()}")
        if not view or not rows:
            continue
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
        cfg = json.dumps({"importType": "truncateadd", "fileType": "csv", "autoIdentify": True})
        r = httpx.post(f"{settings.zoho_analytics_url}/restapi/v2/workspaces/{settings.zoho_analytics_workspace_id}/views/{view}/data",
                       params={"CONFIG": cfg}, files={"FILE": (f"{name}.csv", buf.getvalue(), "text/csv")}, timeout=120,
                       headers={**_headers(), "ZANALYTICS-ORGID": settings.zoho_analytics_org_id})
        if r.status_code >= 400:
            raise ZohoError(f"Zoho Analytics import of {name} failed {r.status_code}: {r.text[:300]}")
    return {"mode": "live", "tables": summary}


def record_run(db: Session, integration: str, status: str, detail: dict):
    db.add(IntegrationRun(integration=integration, mode=settings.zoho_mode, status=status, detail=detail))


def sync_timesheets(db: Session, month: str, source: str) -> dict:
    rows = people_fetch_timelogs(db, month) if source == "zoho_people" else analytics_fetch_ctr(db, month)
    result = ingest_ctr(db, rows, source)
    record_run(db, source, "success", {"month": month, **result})
    events.emit(db, "timesheets.synced", {"month": month, "source": source, **result})
    return {"mode": settings.zoho_mode, "month": month, "source": source, **result, "synced_at": datetime.utcnow().isoformat()}
