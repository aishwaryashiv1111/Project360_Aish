"""Upload the month's leave sheet and the holiday calendar from Excel or CSV (story E07-S05).

Both return the same report: rows read, created, updated, and each skipped row with its row number
(the header is row 1) and the reason. Re-uploading a file updates rows in place: leave is unique on
employee and day, a holiday on location and day.
"""
import csv
import io
import math
import re
from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

from ..models import Employee, Holiday, Leave
from .common import parse_date


class UploadError(ValueError):
    """The file as a whole cannot be read; the message is shown to the user."""


MAX_RANGE_DAYS = 31

# Aliases in priority order: the first header that matches the highest alias wins, so "Date" beats a weekday "Day".
LEAVE_COLUMNS = {
    "emp_code": ["employeeid", "empid", "employeecode", "empcode", "staffid"],
    "zoho_id": ["zohoid", "zohopeopleid", "zohopeopleemployeeid"],
    "email": ["email", "emailid", "emailaddress", "workemail"],
    "day": ["date", "leavedate"],
    "from": ["from", "fromdate", "startdate", "start"],
    "to": ["to", "todate", "enddate", "end"],
    "days": ["days", "noofdays", "numberofdays", "leavedays", "duration"],
    "leave_type": ["leavetype", "type"],
}
HOLIDAY_COLUMNS = {
    "location": ["location", "country", "office"],
    "day": ["date", "holidaydate"],
    "name": ["name", "holidayname", "holiday", "description"],
}


def _norm(header) -> str:
    return re.sub(r"[^a-z0-9]", "", str(header or "").lower())


def read_table(raw: bytes, filename: str | None) -> list[tuple[int, dict]]:
    """The first sheet of an .xlsx, or a CSV, as (row number, {header: value}) pairs. Blank rows are dropped
    but keep their numbering, so row numbers match what the user sees in the file."""
    if (filename or "").lower().endswith((".xlsx", ".xlsm")) or raw[:2] == b"PK":
        from openpyxl import load_workbook
        try:
            wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        except Exception:
            raise UploadError("Could not read the Excel file. Save it as .xlsx (or CSV) and try again.") from None
        grid = [list(r) for r in wb.worksheets[0].iter_rows(values_only=True)]
    else:
        grid = list(csv.reader(io.StringIO(raw.decode("utf-8-sig", errors="replace"))))
    header_at = next((i for i, r in enumerate(grid) if any(v not in (None, "") for v in r)), None)
    if header_at is None:
        raise UploadError("The file is empty.")
    headers = [str(h).strip() if h is not None else "" for h in grid[header_at]]
    out = []
    for i, r in enumerate(grid[header_at + 1:], start=header_at + 2):
        if all(v is None or str(v).strip() == "" for v in r):
            continue
        out.append((i, {h: (r[j] if j < len(r) else None) for j, h in enumerate(headers) if h}))
    return out


def _columns(rows: list[tuple[int, dict]], wanted: dict[str, list]) -> dict[str, str]:
    headers = list(rows[0][1].keys()) if rows else []
    cols, used = {}, set()
    for key, aliases in wanted.items():
        for alias in aliases:
            h = next((h for h in headers if _norm(h) == alias and h not in used), None)
            if h:
                cols[key] = h
                used.add(h)
                break
    return cols


def _cell(row: dict, cols: dict, key: str):
    v = row.get(cols[key]) if key in cols else None
    if isinstance(v, str):
        v = v.strip()
    return None if v in (None, "") else v


def _date(v) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    return parse_date(v)


def _text(v) -> str:
    return f"{v:g}" if isinstance(v, float) else str(v).strip()


def _number(v) -> float:
    try:
        n = float(v)
    except (TypeError, ValueError):
        raise ValueError("Days must be a number") from None
    if not math.isfinite(n) or n <= 0:
        raise ValueError("Days must be a number above 0")
    return n


def _locations(db: Session) -> dict[str, str]:
    """Known locations, lower case -> the form stored on employees (which reconciliation matches exactly)."""
    known = {h.location.strip().lower(): h.location for h in db.query(Holiday) if h.location}
    known.update({e.location.strip().lower(): e.location for e in db.query(Employee) if e.location})
    return known


def _leave_days(row: dict, cols: dict, off: set) -> list[tuple[date, float]]:
    """(day, days) pairs for one row, only on working days. Raises ValueError with the reason to skip."""
    raw_days = _cell(row, cols, "days")
    one = _cell(row, cols, "day")
    if one is not None:
        d = _date(one)
        if d is None:
            raise ValueError("Date is missing")
        if d.weekday() >= 5:
            raise ValueError(f"{d.isoformat()} is a weekend")
        if d in off:
            raise ValueError(f"{d.isoformat()} is a public holiday")
        days = 1.0 if raw_days is None else _number(raw_days)
        if days > 1:
            raise ValueError(f"Days ({days:g}) is more than one day for a single date: use From and To for longer leave")
        return [(d, days)]
    start, end = _date(_cell(row, cols, "from")), _date(_cell(row, cols, "to"))
    if not start or not end:
        raise ValueError("Date, or From and To, is missing")
    if end < start:
        raise ValueError("To is before From")
    if (end - start).days + 1 > MAX_RANGE_DAYS:
        raise ValueError(f"From to To is longer than {MAX_RANGE_DAYS} days: check the dates")
    work = [start + timedelta(i) for i in range((end - start).days + 1)]
    work = [d for d in work if d.weekday() < 5 and d not in off]
    if not work:
        raise ValueError("No working days between From and To")
    if raw_days is None:
        return [(d, 1.0) for d in work]
    days = _number(raw_days)
    if len(work) == 1 and days <= 1:
        return [(work[0], days)]
    if abs(days - len(work)) < 1e-9:
        return [(d, 1.0) for d in work]
    raise ValueError(f"Days ({days:g}) does not match the {len(work)} working days from From to To")


def upload_leaves(db: Session, rows: list[tuple[int, dict]]) -> dict:
    cols = _columns(rows, LEAVE_COLUMNS)
    if not ({"emp_code", "zoho_id", "email"} & cols.keys()) or not ("day" in cols or {"from", "to"} <= cols.keys()):
        raise UploadError("Expected columns Employee ID (or Zoho ID or Email) and Date (or From and To), "
                          "with optional Days and Leave Type.")
    emps = db.query(Employee).all()
    by_code = {e.emp_code.strip().lower(): e for e in emps if e.emp_code}
    by_zoho = {str(e.zoho_id).strip().lower(): e for e in emps if e.zoho_id}
    by_email = {e.email.strip().lower(): e for e in emps if e.email}
    holidays: dict[str, set] = {}
    for h in db.query(Holiday):
        holidays.setdefault(h.location, set()).add(h.day)
    report = {"rows": len(rows), "created": 0, "updated": 0, "skipped": []}
    seen: dict[tuple, int] = {}

    def skip(n, reason):
        report["skipped"].append({"row": n, "reason": reason})

    for n, row in rows:
        keys = [(by_code, _cell(row, cols, "emp_code")), (by_zoho, _cell(row, cols, "zoho_id")),
                (by_email, _cell(row, cols, "email"))]
        emp = next((m[_text(v).lower()] for m, v in keys if v is not None and _text(v).lower() in m), None)
        if emp is None:
            given = ", ".join(_text(v) for _, v in keys if v is not None) or "nothing"
            skip(n, f"No employee matches {given}")
            continue
        if not emp.active:
            skip(n, f"{emp.emp_code} is not an active employee")
            continue
        try:
            spans = _leave_days(row, cols, holidays.get(emp.location, set()))
        except ValueError as e:
            skip(n, str(e))
            continue
        leave_type = _text(_cell(row, cols, "leave_type") or "Annual")
        if len(leave_type) > 50:
            skip(n, "Leave Type is longer than 50 characters")
            continue
        clash = next((seen[(emp.id, d)] for d, _ in spans if (emp.id, d) in seen), None)
        if clash:
            skip(n, f"Duplicate of row {clash}")
            continue
        for d, days in spans:
            seen[(emp.id, d)] = n
            lv = db.query(Leave).filter(Leave.employee_id == emp.id, Leave.day == d).first()
            if lv:
                lv.days, lv.leave_type = days, leave_type
                report["updated"] += 1
            else:
                db.add(Leave(employee_id=emp.id, day=d, days=days, leave_type=leave_type))
                report["created"] += 1
        db.flush()
    return report


def upload_holidays(db: Session, rows: list[tuple[int, dict]]) -> dict:
    cols = _columns(rows, HOLIDAY_COLUMNS)
    if not {"location", "day"} <= cols.keys():
        raise UploadError("Expected columns Location, Date and Name.")
    known = _locations(db)
    report = {"rows": len(rows), "created": 0, "updated": 0, "skipped": []}
    seen: dict[tuple, int] = {}

    def skip(n, reason):
        report["skipped"].append({"row": n, "reason": reason})

    for n, row in rows:
        given = _cell(row, cols, "location")
        if given is None:
            skip(n, "Location is missing")
            continue
        location = known.get(_text(given).lower())
        if location is None:
            skip(n, f"No employees are based in {_text(given)}")
            continue
        try:
            d = _date(_cell(row, cols, "day"))
            if d is None:
                raise ValueError("Date is missing")
        except ValueError as e:
            skip(n, str(e))
            continue
        name = _text(_cell(row, cols, "name") or "Holiday")
        if len(name) > 100:
            skip(n, "Name is longer than 100 characters")
            continue
        if (location, d) in seen:
            skip(n, f"Duplicate of row {seen[(location, d)]}")
            continue
        seen[(location, d)] = n
        h = db.query(Holiday).filter(Holiday.location == location, Holiday.day == d).first()
        if h:
            h.name = name
            report["updated"] += 1
        else:
            db.add(Holiday(location=location, day=d, name=name))
            report["created"] += 1
        db.flush()
    return report
