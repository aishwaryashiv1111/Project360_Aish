from datetime import datetime

from fastapi import APIRouter, Body, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from ..db import get_db
from ..integrations import zoho
from ..models import (Account, Employee, Holiday, JobCodeMap, Leave, Reconciliation, RosterEntry, Sow, Timesheet)
from ..security import audit, current_user, require, strip_cost
from ..services import recon_service
from ..services.common import get_or_404, month_bounds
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
    return [{**m.to_dict(), "sow_number": sows.get(m.sow_id)} for m in db.query(JobCodeMap).order_by(JobCodeMap.job_code)]


jobcode_crud = crud_router(JobCodeMap, "/job-codes", ["job_code", "sow_id", "team", "client_code", "budget_group", "description", "comments",
                                                   "client_lead", "wbs", "cost_centre", "auc", "item_status", "bill_rate_day"],
                           PMO, ("job_code", "sow_id"))
jobcode_crud.routes = [r for r in jobcode_crud.routes if not (getattr(r, "methods", None) == {"GET"})]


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
    return [{**t.to_dict(), "sow_number": sows[t.sow_id].number if t.sow_id in sows else None} for t in rows]


def _xlsx_to_csv(raw: bytes) -> str:
    """First sheet with a header row, as CSV text for the CTR parser. Dates become ISO dates; blank rows are dropped."""
    import csv
    import io
    from datetime import date, datetime

    from openpyxl import load_workbook
    try:
        wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    except Exception:
        raise HTTPException(422, "Could not read the Excel file. Save it as .xlsx (or CSV) and try again.")
    out = io.StringIO()
    w = csv.writer(out)
    ws = wb.worksheets[0]
    for row in ws.iter_rows(values_only=True):
        if row is None or all(v is None or str(v).strip() == "" for v in row):
            continue
        w.writerow(["" if v is None else v.date().isoformat() if isinstance(v, datetime) else v.isoformat()
                    if isinstance(v, date) else (f"{v:g}" if isinstance(v, float) else v) for v in row])
    return out.getvalue()


@router.post("/timesheets/upload-ctr")
async def upload_ctr(file: UploadFile = File(...), db: Session = Depends(get_db), user=Depends(require(*PMO))):
    """Upload the Consolidated Timesheet Report exported from Zoho People / Analytics: Excel (.xlsx) or CSV,
    long (one row per day) or wide (one column per day) format."""
    raw = await file.read()
    if (file.filename or "").lower().endswith((".xlsx", ".xlsm")) or raw[:2] == b"PK":
        text = _xlsx_to_csv(raw)
    else:
        text = raw.decode("utf-8-sig", errors="replace")
    try:
        rows = zoho.parse_ctr_csv(text)
    except ValueError as e:
        raise HTTPException(422, str(e))
    if not rows:
        raise HTTPException(422, "No timesheet rows found. Expected columns like Staff Name, Employee ID, Job Code, Project Description, Approving Manager, Date, Hours (or one column per day).")
    result = zoho.ingest_ctr(db, rows, "ctr_upload")
    zoho.record_run(db, "ctr_upload", "success", {"file": file.filename, **result})
    audit(db, user, "upload", "CTR", None, result)
    db.commit()
    return result


# ---------------- leave sheet and holiday calendar uploads (E07-S05)
async def _reference_upload(kind: str, file: UploadFile, db: Session, user) -> dict:
    from ..services import reference_upload as ru
    raw = await file.read()
    try:
        rows = ru.read_table(raw, file.filename)
        result = (ru.upload_leaves if kind == "Leave" else ru.upload_holidays)(db, rows)
    except ru.UploadError as e:
        db.rollback()
        raise HTTPException(422, str(e))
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
        raise HTTPException(502, str(e))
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
