from datetime import datetime

from fastapi import APIRouter, Body, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..integrations import zoho
from ..models import (
    Account,
    ClientAlias,
    Employee,
    Holiday,
    JobCodeMap,
    Leave,
    Reconciliation,
    RosterEntry,
    Sow,
    Timesheet,
)
from ..security import audit, current_user, require, strip_cost
from ..services import job_code_map as jcm
from ..services import recon_service
from ..services.common import get_or_404, month_bounds, r2
from .crud import crud_router

router = APIRouter(tags=["timesheets"])
PMO = ("pmo",)
PMO_FIN_MGT = ("pmo", "finance", "management")  # timesheets, leave and reconciliations: never sales (story #3)

employees_router = crud_router(Employee, "/employees", ["emp_code", "name", "email", "designation", "location", "cost_rate_day", "staff_category",
                                                         "cost_currency", "zoho_id", "active", "employment_type"], PMO + ("finance",), ("emp_code", "name"), order=Employee.name,
                               strip=strip_cost)
holidays_router = crud_router(Holiday, "/holidays", ["location", "day", "name"], PMO, ("location", "day", "name"), order=Holiday.day)
leaves_router = crud_router(Leave, "/leaves", ["employee_id", "day", "days", "leave_type"], PMO, ("employee_id", "day"), order=Leave.day,
                            read_roles=PMO_FIN_MGT)


# ---------------- roster (replaces the client contact list Excel)
@router.get("/roster")
def roster(account_id: int | None = None, db: Session = Depends(get_db), user=Depends(current_user)):
    q = db.query(RosterEntry)
    if account_id:
        q = q.filter(RosterEntry.account_id == account_id)
    emps = {e.id: e for e in db.query(Employee)}
    sows = {s.id: s.number for s in db.query(Sow)}
    accs = {a.id: a.name for a in db.query(Account)}
    return [{**r.to_dict(), "staff_name": emps[r.employee_id].name if r.employee_id in emps else None,
             "emp_code": emps[r.employee_id].emp_code if r.employee_id in emps else None,
             "sow_number": sows.get(r.sow_id), "account": accs.get(r.account_id)} for r in q.order_by(RosterEntry.id)]


roster_crud = crud_router(RosterEntry, "/roster", ["account_id", "employee_id", "sow_id", "team", "onboard_date", "offboard_date"],
                          PMO, ("account_id", "employee_id"))
# the GET above (with names) replaces the generic list
roster_crud.routes = [r for r in roster_crud.routes if not (getattr(r, "methods", None) == {"GET"})]


@router.get("/job-codes")
def job_codes(db: Session = Depends(get_db), user=Depends(current_user)):
    sows = {s.id: s.number for s in db.query(Sow)}
    accs = {a.id: a.name for a in db.query(Account)}
    return [{**m.to_dict(), "sow_number": sows.get(m.sow_id), "account": accs.get(m.account_id)}
            for m in db.query(JobCodeMap).order_by(JobCodeMap.job_code)]


JOBCODE_FIELDS = ["sow_id", "team", "client_code", "budget_group", "description", "comments", "client_lead", "wbs", "cost_centre",
                  "auc", "item_status", "bill_rate_day", "project_name"]
jobcode_crud = crud_router(JobCodeMap, "/job-codes", JOBCODE_FIELDS, PMO, ("sow_id",))
# the list above (with SOW and account) and the create / update below replace the generic ones; delete stays generic
jobcode_crud.routes = [r for r in jobcode_crud.routes if getattr(r, "methods", None) == {"DELETE"}]


def _save_job_code(db: Session, m: JobCodeMap, data: dict, user, action: str) -> dict:
    """Create or edit one mapping by hand. 'job_name' (or 'job_code') is the job as in Zoho; project_name and account_id
    (the client) narrow it for a generic job. The stored job_code is the job, or 'job | project | client' when scoped."""
    from .crud import apply
    job = str(data.get("job_name") or data.get("job_code") or (jcm.match_job(m) if m.id else "") or "").strip()
    if not job:
        raise HTTPException(422, "Missing: job")
    if len(job) > jcm.JOB_LEN:
        raise HTTPException(422, f"The job is longer than {jcm.JOB_LEN} characters")
    apply(m, data, JOBCODE_FIELDS)
    if data.get("bill_rate_day") not in (None, ""):
        try:
            m.bill_rate_day = r2(float(data["bill_rate_day"]))
        except (TypeError, ValueError):
            raise HTTPException(422, "The day rate must be a number") from None
    sow = db.get(Sow, m.sow_id) if m.sow_id else None
    if not sow:
        raise HTTPException(422, "Choose the SOW")
    from ..models import Project
    proj = db.get(Project, sow.project_id)
    sow_acc = proj.account_id if proj else None
    client_id = data.get("account_id", m.account_id if m.client_name else None) or None
    client = db.get(Account, int(client_id)) if client_id else None
    if client_id and not client:
        raise HTTPException(422, "Choose the client account")
    if client and sow_acc and client.id != sow_acc:
        raise HTTPException(422, f"SOW {sow.number} is for {db.get(Account, sow_acc).name}, not {client.name}")
    m.job_name, m.project_name = job, (m.project_name or "").strip() or None
    m.client_name, m.account_id = (client.name if client else None), (client.id if client else sow_acc)
    others = [o for o in db.query(JobCodeMap) if o.id != m.id]
    clash = next((o for o in others if jcm.scope_key(o) == jcm.scope_key(m)), None)
    if clash:
        raise HTTPException(409, f"'{clash.job_code}' already maps this job" + (" for this project and client" if
                                                                                 (m.project_name or m.client_name) else ""))
    taken = {o.job_code for o in others}
    wanted = jcm._key_for(job, m.project_name or "", m.client_name or "")
    if m.job_code != wanted:
        m.job_code = jcm.code_for(job, m.project_name, m.client_name, taken)
    if not m.id:
        db.add(m)
    db.flush()
    audit(db, user, action, "JobCodeMap", m.id, {k: str(v) for k, v in data.items()})
    db.commit()
    sow_number = sow.number
    acc = db.get(Account, m.account_id) if m.account_id else None
    return {**m.to_dict(), "sow_number": sow_number, "account": acc.name if acc else None}


@router.post("/job-codes")
def create_job_code(data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*PMO))):
    return _save_job_code(db, JobCodeMap(), data, user, "create")


@router.put("/job-codes/{map_id}")
def update_job_code(map_id: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*PMO))):
    return _save_job_code(db, get_or_404(db, JobCodeMap, map_id), data, user, "update")


@router.post("/job-codes/upload")
async def upload_job_codes(file: UploadFile = File(...), db: Session = Depends(get_db), user=Depends(require(*PMO))):
    """Job-code map (.xlsx or CSV): Job, Project, Client, SOW, Work item code, Budget group, Description, WBS, CC, AUC,
    Day rate (E07-S07). Maps the timesheet lines that had no SOW (except in signed-off or invoiced months, which are held)
    and lists those still unmapped."""
    from ..services import reference_upload as ru
    raw = await file.read()
    try:
        result = jcm.upload(db, ru.read_table(raw, file.filename))
    except ru.UploadError as e:
        db.rollback()
        raise HTTPException(422, str(e)) from e
    applied = jcm.apply_to_unmapped(db)
    result["mapped_lines"], result["held_lines"] = applied["mapped"], applied["held"]
    db.flush()
    result["unmapped"] = jcm.unmapped(db)
    audit(db, user, "upload", "JobCodeMap", None, {"file": file.filename, "rows": result["rows"], "created": result["created"],
                                                   "updated": result["updated"], "skipped": len(result["skipped"]),
                                                   "mapped_lines": result["mapped_lines"],
                                                   "held_lines": result["held_lines"]})
    db.commit()
    return result


@router.get("/job-codes/unmapped")
def unmapped_lines(month: str | None = None, db: Session = Depends(get_db), user=Depends(require(*PMO_FIN_MGT))):
    """Timesheet lines with no SOW: person, job, project, client and days (all months, or one month)."""
    start, end = month_bounds(month) if month else (None, None)
    return jcm.unmapped(db, start, end)


# ---------------- client names (E07-S07): variants used in Zoho People / Analytics for an account. Project 360 data;
# the Zoho CRM account is read-only here.
def _alias_dict(db: Session, a: ClientAlias) -> dict:
    acc = db.get(Account, a.account_id)
    return {**a.to_dict(), "account": acc.name if acc else None}


@router.get("/client-aliases")
def client_aliases(db: Session = Depends(get_db), user=Depends(current_user)):
    return [_alias_dict(db, a) for a in db.query(ClientAlias).order_by(ClientAlias.alias)]


def _check_alias(db: Session, data: dict, own_id: int | None = None) -> tuple[str, int]:
    alias = str(data.get("alias") or "").strip()
    if not alias:
        raise HTTPException(422, "Enter the client name as it appears in the timesheets")
    try:
        account_id = int(data.get("account_id"))
    except (TypeError, ValueError):
        account_id = None
    if not account_id or not db.get(Account, account_id):
        raise HTTPException(422, "Choose the account")
    named = next((a for a in db.query(Account) if jcm.norm(a.name) == jcm.norm(alias) and a.id != account_id), None)
    if named:
        raise HTTPException(409, f"'{alias}' is the account {named.name}; it cannot be a client name for another account")
    clash = next((a for a in db.query(ClientAlias) if jcm.norm(a.alias) == jcm.norm(alias) and a.id != own_id), None)
    if clash:
        raise HTTPException(409, f"'{clash.alias}' is already a client name for {db.get(Account, clash.account_id).name}")
    return alias, account_id


@router.post("/client-aliases")
def add_client_alias(data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*PMO))):
    alias, account_id = _check_alias(db, data)
    a = ClientAlias(alias=alias, account_id=account_id)
    db.add(a)
    db.flush()
    audit(db, user, "create", "ClientAlias", a.id, {"alias": alias, "account_id": account_id})
    db.commit()
    return _alias_dict(db, a)


@router.put("/client-aliases/{alias_id}")
def edit_client_alias(alias_id: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*PMO))):
    a = get_or_404(db, ClientAlias, alias_id)
    a.alias, a.account_id = _check_alias(db, data, alias_id)
    audit(db, user, "update", "ClientAlias", a.id, {"alias": a.alias, "account_id": a.account_id})
    db.commit()
    return _alias_dict(db, a)


@router.delete("/client-aliases/{alias_id}")
def delete_client_alias(alias_id: int, db: Session = Depends(get_db), user=Depends(require(*PMO))):
    a = get_or_404(db, ClientAlias, alias_id)
    db.delete(a)
    audit(db, user, "delete", "ClientAlias", alias_id, {"alias": a.alias})
    db.commit()
    return {"ok": True}


# ---------------- timesheets (CTR lines)
@router.get("/timesheets")
def timesheets(month: str, account_id: int | None = None, unmapped: bool = False, db: Session = Depends(get_db), user=Depends(require(*PMO_FIN_MGT))):
    start, end = month_bounds(month)
    q = db.query(Timesheet).filter(Timesheet.work_date >= start, Timesheet.work_date <= end)
    if unmapped:
        q = q.filter(Timesheet.sow_id.is_(None))
    rows = q.order_by(Timesheet.staff_name, Timesheet.work_date).all()
    sows = {s.id: s for s in db.query(Sow)}
    if account_id:
        from ..models import Project
        proj_acc = {p.id: p.account_id for p in db.query(Project)}
        rows = [t for t in rows if t.sow_id and proj_acc.get(sows[t.sow_id].project_id) == account_id]
    hpd = settings.hours_per_day
    return [{**t.to_dict(), "days": r2(t.hours / hpd), "sow_number": sows[t.sow_id].number if t.sow_id in sows else None} for t in rows]


def _xlsx_to_csv(raw: bytes) -> str:
    """First sheet as CSV text for the CTR parser. Dates become ISO dates. Leading and trailing blank rows are dropped;
    blank rows between data rows stay as empty lines so the parser's line numbers match the sheet's row numbers."""
    import csv
    import io
    from datetime import date, datetime

    from openpyxl import load_workbook
    try:
        wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    except Exception:
        raise HTTPException(422, "Could not read the Excel file. Save it as .xlsx (or CSV) and try again.") from None
    out = io.StringIO()
    w = csv.writer(out)
    ws = wb.worksheets[0]
    started, blanks = False, 0
    for row in ws.iter_rows(values_only=True):
        if row is None or all(v is None or str(v).strip() == "" for v in row):
            blanks += started
            continue
        if blanks:
            out.write("\r\n" * blanks)
            blanks = 0
        started = True
        w.writerow(["" if v is None else v.date().isoformat() if isinstance(v, datetime) else v.isoformat()
                    if isinstance(v, date) else (f"{v:g}" if isinstance(v, float) else v) for v in row])
    return out.getvalue()


def _csv_headers(text: str) -> list[str]:
    import csv
    import io
    return next(csv.reader(io.StringIO(text.lstrip("\ufeff"))), [])


def _timelog_scope(db: Session, rows: list[dict], first, last) -> tuple[list[Timesheet], list[int], list[int]]:
    """What a timelog upload replaces: earlier timelog lines between the file's first and last day column, for the people
    in the file only. Returns those lines, the accounts touched (old and new lines) and the SOWs touched."""
    from ..models import Project
    emps = db.query(Employee).all()
    by_code = {e.emp_code.lower(): e for e in emps}
    by_name = zoho.unique_names(emps)
    codes, names, emp_ids = set(), set(), set()
    for r in rows:
        e = by_code.get((r.get("emp_code") or "").lower()) or by_name.get((r.get("staff_name") or "").lower())
        if r.get("emp_code"):
            codes.add(r["emp_code"].lower())
        if e:
            codes.add(e.emp_code.lower())
            emp_ids.add(e.id)
        if r.get("staff_name"):
            names.add(r["staff_name"].lower())
    old = [t for t in db.query(Timesheet).filter(Timesheet.source == zoho.TIMELOG_SOURCE, Timesheet.work_date >= first,
                                                  Timesheet.work_date <= last)
           if (t.emp_code or "").lower() in codes or (not t.emp_code and (t.staff_name or "").lower() in names)]
    matcher = jcm.Matcher(db)
    sow_ids = {(m.sow_id if (m := matcher.match_line(r)) else None) for r in rows} | {t.sow_id for t in old}
    sow_ids.discard(None)
    proj_acc = {p.id: p.account_id for p in db.query(Project)}
    accounts = {proj_acc.get(s.project_id) for s in db.query(Sow).filter(Sow.id.in_(sow_ids or {-1}))}
    accounts |= {r.account_id for r in db.query(RosterEntry).filter(RosterEntry.employee_id.in_(emp_ids or {-1}))}
    accounts.discard(None)
    return old, sorted(accounts), sorted(sow_ids)


def _signed_off_check(db: Session, months: list[str], account_ids: list[int], sow_ids: list[int]):
    """Refuse the upload if a touched month is past Draft in reconciliation, or invoiced, for a touched account."""
    from ..models import Invoice

    def month_label(m):
        return datetime.strptime(f"{m}-01", "%Y-%m-%d").strftime("%B %Y")
    names = {a.id: a.name for a in db.query(Account).filter(Account.id.in_(account_ids or [-1]))}
    for rec in db.query(Reconciliation).filter(Reconciliation.month.in_(months), Reconciliation.account_id.in_(account_ids or [-1])):
        if rec.status != "Draft":
            raise HTTPException(409, f"{month_label(rec.month)} is signed off for {names.get(rec.account_id)} ({rec.status}); "
                                     "reopen it first. Nothing was uploaded.")
    # Only a monthly (time-based) invoice is built from these timesheets; a fixed-price milestone invoice is not.
    inv = (db.query(Invoice).filter(Invoice.period.in_(months), Invoice.sow_id.in_(sow_ids or [-1]), Invoice.status != "Cancelled",
                                    Invoice.kind == "Monthly").first())
    if inv:
        sow = db.get(Sow, inv.sow_id)
        raise HTTPException(409, f"{month_label(inv.period)} is invoiced for {sow.number if sow else 'a SOW'} in this file; "
                                 "cancel the invoice and reopen the reconciliation first. Nothing was uploaded.")


def _ingest_timelog(db: Session, text: str, filename: str | None, user) -> dict:
    """Zoho Analytics timelog (days per person and job, with Status). Replaces the same people's timelog lines between
    the file's first and last day (E07-S06)."""
    try:
        parsed = zoho.parse_timelog_csv(text)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    rows = parsed["rows"]
    if not rows:
        raise HTTPException(422, "No days found in the timelog file. Expected Emp ID, Emp Name, Job Name, Status and one column per day.")
    # a row with no Emp ID whose name belongs to several employees cannot be given to any of them
    counts = zoho.name_counts(db.query(Employee).all())
    ambiguous = [r for r in rows if not r.get("emp_code") and counts.get((r.get("staff_name") or "").lower(), 0) > 1]
    if ambiguous:
        dropped = {}
        for r in ambiguous:
            for n in r["file_rows"]:
                dropped[n] = f"{r['staff_name']}: name matches {counts[r['staff_name'].lower()]} employees; add the Emp ID"
        parsed["skipped"] = sorted(parsed["skipped"] + [{"row": n, "reason": why} for n, why in dropped.items()], key=lambda x: x["row"])
        parsed["job_lines"] -= len(dropped)
        rows = [r for r in rows if not any(r is a for a in ambiguous)]
        if not rows:
            raise HTTPException(422, "No days left to load: " + "; ".join(sorted(set(dropped.values()))))
    report = zoho.timelog_report(rows)
    first, last = parsed["first_day"], parsed["last_day"]
    months = sorted({first.strftime("%Y-%m"), last.strftime("%Y-%m"), *report["months"]})
    old, account_ids, sow_ids = _timelog_scope(db, rows, first, last)
    _signed_off_check(db, months, account_ids, sow_ids)
    for t in old:  # uploading the same days again replaces them, never doubles them
        db.delete(t)
    db.flush()
    result = zoho.ingest_ctr(db, rows, zoho.TIMELOG_SOURCE)
    accounts = sorted(a.name for a in db.query(Account).filter(Account.id.in_(account_ids or [-1])))
    out = {"layout": "days", **report, "job_lines": parsed["job_lines"], "from": first.isoformat(), "to": last.isoformat(),
           "accounts": accounts, "replaced": len(old), **result, "skipped": parsed["skipped"], "warnings": parsed["warnings"]}
    zoho.record_run(db, "ctr_upload", "success", {"file": filename, **{k: v for k, v in out.items() if k not in ("skipped", "warnings")},
                                                  "skipped": len(parsed["skipped"])})
    audit(db, user, "upload", "CTR", None, {"file": filename, "layout": "days", "days": out["days"], "rows": out["rows"],
                                            "skipped": len(parsed["skipped"])})
    db.commit()
    return out


@router.post("/timesheets/upload-ctr")
async def upload_ctr(file: UploadFile = File(...), db: Session = Depends(get_db), user=Depends(require(*PMO))):
    """Upload the Consolidated Timesheet Report exported from Zoho People / Analytics: Excel (.xlsx) or CSV,
    long (one row per day) or wide (one column per day) format, in hours; or the Zoho Analytics timelog
    (Emp ID, Emp Name, ..., Status, one column per day, Total Divided Hours) in days."""
    raw = await file.read()
    if (file.filename or "").lower().endswith((".xlsx", ".xlsm")) or raw[:2] == b"PK":
        text = _xlsx_to_csv(raw)
    else:
        text = raw.decode("utf-8-sig", errors="replace")
    if zoho.is_timelog_layout(_csv_headers(text)):
        return _ingest_timelog(db, text, file.filename, user)
    try:
        rows = zoho.parse_ctr_csv(text)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    if not rows:
        raise HTTPException(422, "No timesheet rows found. Expected columns like Staff Name, Employee ID, Job Code, Project Description, Approving Manager, Date, Hours (or one column per day).")
    result = zoho.ingest_ctr(db, rows, "ctr_upload")
    zoho.record_run(db, "ctr_upload", "success", {"file": file.filename, **result})
    audit(db, user, "upload", "CTR", None, result)
    db.commit()
    return {"layout": "hours", **result}


# ---------------- leave sheet and holiday calendar uploads (E07-S05)
async def _reference_upload(kind: str, file: UploadFile, db: Session, user) -> dict:
    from ..services import reference_upload as ru
    raw = await file.read()
    try:
        rows = ru.read_table(raw, file.filename)
        result = (ru.upload_leaves if kind == "Leave" else ru.upload_holidays)(db, rows)
    except ru.UploadError as e:
        db.rollback()
        raise HTTPException(422, str(e)) from e
    audit(db, user, "upload", kind, None, {"file": file.filename, "rows": result["rows"], "created": result["created"],
                                            "updated": result["updated"], "skipped": len(result["skipped"])})
    db.commit()
    return result


@router.post("/leaves/upload")
async def upload_leaves(file: UploadFile = File(...), db: Session = Depends(get_db), user=Depends(require(*PMO))):
    """Leave sheet (.xlsx or CSV): Employee ID (or Zoho ID or Email), Date (or From and To), Days, Leave Type."""
    return await _reference_upload("Leave", file, db, user)


@router.post("/holidays/upload")
async def upload_holidays(file: UploadFile = File(...), db: Session = Depends(get_db), user=Depends(require(*PMO))):
    """Holiday calendar (.xlsx or CSV): Location, Date, Name."""
    return await _reference_upload("Holiday", file, db, user)


@router.post("/timesheets/sync")
def sync(data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*PMO))):
    source = data.get("source", "zoho_people")
    if source not in ("zoho_people", "zoho_analytics"):
        raise HTTPException(422, "source must be zoho_people or zoho_analytics")
    try:
        out = zoho.sync_timesheets(db, data["month"], source)
    except zoho.ZohoError as e:
        zoho.record_run(db, source, "error", {"error": str(e)})
        db.commit()
        raise HTTPException(502, str(e)) from e
    db.commit()
    return out


# ---------------- reconciliation
def _recon_dict(db: Session, r: Reconciliation) -> dict:
    return {**r.to_dict(), "account": db.get(Account, r.account_id).name}


@router.get("/reconciliations")
def reconciliations(db: Session = Depends(get_db), user=Depends(require(*PMO_FIN_MGT))):
    out = []
    for r in db.query(Reconciliation).order_by(Reconciliation.month.desc()):
        d = _recon_dict(db, r)
        snap = d.pop("snapshot") or {}
        ex = snap.get("exceptions", {})
        d["totals"] = snap.get("totals", {})
        d["exception_counts"] = {k: len(v) for k, v in ex.items()}
        out.append(d)
    return out


@router.get("/reconciliations/{rid}")
def reconciliation(rid: int, db: Session = Depends(get_db), user=Depends(require(*PMO_FIN_MGT))):
    return _recon_dict(db, get_or_404(db, Reconciliation, rid))


@router.post("/reconciliations/build")
def build(data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*PMO))):
    r = recon_service.build(db, int(data["account_id"]), data["month"])
    audit(db, user, "build", "Reconciliation", r.id)
    db.commit()
    return _recon_dict(db, r)


@router.post("/reconciliations/{rid}/review")
def review(rid: int, data: dict = Body(default={}), db: Session = Depends(get_db), user=Depends(require(*PMO))):
    r = recon_service.review(db, get_or_404(db, Reconciliation, rid), user, data.get("comment"), bool(data.get("reject")))
    audit(db, user, "review", "Reconciliation", r.id, {"status": r.status})
    db.commit()
    return _recon_dict(db, r)


@router.post("/reconciliations/{rid}/reopen")
def reopen(rid: int, data: dict = Body(default={}), db: Session = Depends(get_db), user=Depends(require(*PMO))):
    r = get_or_404(db, Reconciliation, rid)
    if user.role != "admin" and user.title != "PMO Head":
        raise HTTPException(403, "Only the PMO Head can reopen an approved month")
    r.status = "Draft"
    r.reviews = list(r.reviews) + [{"at": datetime.utcnow().isoformat(), "action": "Reopened", "by": user.name, "by_id": user.id,
                                    "comment": data.get("comment")}]
    db.commit()
    return _recon_dict(db, r)
