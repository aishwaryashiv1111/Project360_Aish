"""E07-S05: PMO uploads leave and holiday sheets (.xlsx or .csv); the reconciliation build uses them."""
import io
from datetime import date

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.main import app


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as client:
        yield client


def login(c, who):
    r = c.post("/api/auth/login", json={"email": f"{who}@sandhata.com", "password": "Project360!"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def xlsx(rows):
    wb = Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def csv(rows):
    return "\n".join(",".join("" if v is None else str(v) for v in row) for row in rows).encode()


XLSX = ("sheet.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
CSV = ("sheet.csv", "text/csv")


def upload(c, h, path, content, kind=XLSX):
    return c.post(path, headers=h, files={"file": (kind[0], content, kind[1])})


def leaves_of(c, h, emp_id):
    return [x for x in c.get("/api/leaves", headers=h).json() if x["employee_id"] == emp_id]


def employee_id(c, h, code):
    emp = next(e for e in c.get("/api/employees", headers=h).json() if e["emp_code"] == code)
    acc = next(a for a in c.get("/api/crm/accounts", headers=h).json() if a["name"] == "Vodafone UK")
    return emp["id"], acc["id"]


def audit_rows(entity_like):
    from app.db import SessionLocal
    from app.models import AuditLog
    with SessionLocal() as db:
        return [(a.action, a.entity, a.detail) for a in db.query(AuditLog).order_by(AuditLog.id).all() if entity_like in (a.entity or "").lower()]


# ---- criterion 1: upload leave sheet, report rows/created/updated/skipped with row number and reason
def test_leave_xlsx_upload_reports_rows_created_updated_skipped(c):
    """AC1: A PMO user uploads a leave sheet (.xlsx) with Employee ID, Date, Days and Leave type; the reply reports
    rows read, created, updated and skipped, with the row number and reason for each skipped row."""
    h = login(c, "pmohead")
    rows = [["Employee ID", "Date", "Days", "Leave Type"],
            ["SAN1003", "2027-06-01", 1, "Annual"],
            ["SAN1003", "2027-06-02", 0.5, "Sick"],
            ["SAN1003", "not-a-date", 1, "Annual"]]
    r = upload(c, h, "/api/leaves/upload", xlsx(rows))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["rows"] == 3 and body["created"] == 2 and body["updated"] == 0
    assert len(body["skipped"]) == 1
    assert body["skipped"][0]["row"] == 4 and body["skipped"][0]["reason"]


def test_leave_csv_upload_with_from_to_range_creates_one_leave_per_weekday(c):
    """AC1: leave sheet as .csv with From and To: one 1-day leave per weekday Monday-Friday in the range, inclusive."""
    h = login(c, "pmohead")
    # Fri 2027-07-02 to Tue 2027-07-06: Fri, Mon, Tue = 3 weekdays (Sat/Sun excluded)
    rows = [["Employee ID", "From", "To", "Leave type"], ["SAN1004", "2027-07-02", "2027-07-06", "Annual"]]
    r = upload(c, h, "/api/leaves/upload", csv(rows), CSV)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["rows"] == 1 and body["created"] == 3 and body["skipped"] == []
    emp_id, _ = employee_id(c, h, "SAN1004")
    got = sorted((x["day"], x["days"]) for x in leaves_of(c, h, emp_id) if x["day"].startswith("2027-07"))
    assert got == [("2027-07-02", 1.0), ("2027-07-05", 1.0), ("2027-07-06", 1.0)]


def test_leave_accepts_dd_mm_yyyy_and_real_excel_dates_and_defaults(c):
    """AC1: dates may be dd/mm/yyyy or real Excel dates; Days defaults to 1 and Leave Type to Annual."""
    h = login(c, "pmohead")
    rows = [["employee_id", "DATE"], ["SAN1005", "08/09/2027"], ["SAN1005", date(2027, 9, 9)]]
    r = upload(c, h, "/api/leaves/upload", xlsx(rows))
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 2 and r.json()["skipped"] == []
    emp_id, _ = employee_id(c, h, "SAN1005")
    got = {x["day"]: (x["days"], x["leave_type"]) for x in leaves_of(c, h, emp_id) if x["day"].startswith("2027-09")}
    assert got == {"2027-09-08": (1.0, "Annual"), "2027-09-09": (1.0, "Annual")}


# ---- criterion 2: matching by Employee ID, then Zoho People id, then email; no match is skipped
def test_leave_rows_match_by_code_then_zoho_id_then_email_and_unmatched_are_skipped(c):
    """AC2: Each leave row is matched to an employee by Employee ID, then Zoho People id, then email; rows with
    no match are skipped, not guessed."""
    h = login(c, "pmohead")
    rows = [["Employee ID", "Zoho ID", "Email", "Date", "Days", "Leave Type"],
            ["SAN1001", None, None, "2027-08-02", 1, "Annual"],                       # by code
            [None, None, "san1001@sandhata.com", "2027-08-03", 1, "Annual"],          # by email
            ["NOPE999", None, None, "2027-08-04", 1, "Annual"],                        # no match
            ["NOPE999", "zoho-none", "nobody@example.com", "2027-08-05", 1, "Annual"]]  # no match at all
    r = upload(c, h, "/api/leaves/upload", xlsx(rows))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["rows"] == 4 and body["created"] == 2
    assert sorted(s["row"] for s in body["skipped"]) == [4, 5]
    assert all(s["reason"] for s in body["skipped"])
    emp_id, _ = employee_id(c, h, "SAN1001")
    days = {x["day"] for x in leaves_of(c, h, emp_id) if x["day"].startswith("2027-08")}
    assert days == {"2027-08-02", "2027-08-03"}


def test_leave_row_matches_by_zoho_people_id(c):
    """AC2: a row with no usable Employee ID but a Zoho People id matches the employee with that zoho_id."""
    from app.db import SessionLocal
    from app.models import Employee
    h = login(c, "pmohead")
    with SessionLocal() as db:
        e = db.query(Employee).filter(Employee.emp_code == "SAN1002").first()
        e.zoho_id = "ZP-TEST-1002"
        db.commit()
        eid = e.id
    rows = [["Employee ID", "Zoho ID", "Date"], ["WRONG-CODE", "ZP-TEST-1002", "2027-08-10"]]
    body = upload(c, h, "/api/leaves/upload", xlsx(rows)).json()
    assert body["created"] == 1 and body["skipped"] == []
    assert "2027-08-10" in {x["day"] for x in leaves_of(c, h, eid)}


# ---- criterion 3: holiday sheet
def test_holiday_upload_reports_and_skips_bad_rows(c):
    """AC3: A holiday sheet with Location, Date and Name is uploaded the same way, with the same report."""
    h = login(c, "pmohead")
    rows = [["Location", "Date", "Name"],
            ["UK", "2027-05-03", "Founders Day"],
            ["UK", "04/05/2027", "Second Day"],
            [None, "2027-05-05", "No place"],
            ["UK", "garbage", "Bad date"]]
    r = upload(c, h, "/api/holidays/upload", xlsx(rows))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["rows"] == 4 and body["created"] == 2 and body["updated"] == 0
    assert sorted(s["row"] for s in body["skipped"]) == [4, 5]
    assert all(s["reason"] for s in body["skipped"])
    mine = {x["day"]: x["name"] for x in c.get("/api/holidays", headers=h).json() if x["location"] == "UK" and x["day"].startswith("2027-05-0")}
    assert mine == {"2027-05-03": "Founders Day", "2027-05-04": "Second Day"}


def test_holiday_csv_upload(c):
    """AC3: the holiday sheet can also be a .csv."""
    h = login(c, "pmohead")
    r = upload(c, h, "/api/holidays/upload", csv([["Location", "Date", "Name"], ["UK", "2027-06-07", "Spring Day"]]), CSV)
    assert r.status_code == 200, r.text
    assert r.json()["rows"] == 1 and r.json()["created"] == 1 and r.json()["skipped"] == []


# ---- criterion 4: idempotent re-upload
def test_reuploading_leave_updates_in_place_without_duplicates(c):
    """AC4: Uploading the same file again creates no duplicates: the same employee and date is updated in place."""
    h = login(c, "pmohead")
    rows = [["Employee ID", "Date", "Days", "Leave Type"], ["SAN1003", "2027-10-04", 1, "Annual"]]
    first = upload(c, h, "/api/leaves/upload", xlsx(rows)).json()
    assert first["created"] == 1
    rows[1][2], rows[1][3] = 0.5, "Sick"
    again = upload(c, h, "/api/leaves/upload", xlsx(rows)).json()
    assert again["created"] == 0 and again["updated"] == 1 and again["skipped"] == []
    emp_id, _ = employee_id(c, h, "SAN1003")
    hits = [x for x in leaves_of(c, h, emp_id) if x["day"] == "2027-10-04"]
    assert len(hits) == 1 and hits[0]["days"] == 0.5 and hits[0]["leave_type"] == "Sick"


def test_reuploading_holidays_updates_in_place_without_duplicates(c):
    """AC4: the same location and date is updated in place on re-upload."""
    h = login(c, "pmohead")
    rows = [["Location", "Date", "Name"], ["UK", "2027-10-11", "Old Name"]]
    assert upload(c, h, "/api/holidays/upload", xlsx(rows)).json()["created"] == 1
    rows[1][2] = "New Name"
    again = upload(c, h, "/api/holidays/upload", xlsx(rows)).json()
    assert again["created"] == 0 and again["updated"] == 1
    hits = [x for x in c.get("/api/holidays", headers=h).json() if x["location"] == "UK" and x["day"] == "2027-10-11"]
    assert len(hits) == 1 and hits[0]["name"] == "New Name"


# ---- criterion 5: reconciliation build uses the upload
def test_next_reconciliation_build_uses_uploaded_leave_and_holidays(c):
    """AC5: The next reconciliation build uses the uploaded leave and holidays."""
    h = login(c, "pmohead")
    emp_id, acc_id = employee_id(c, h, "SAN1002")  # India, rostered on Vodafone UK from 2026-09-01
    month = "2027-02"

    def line():
        r = c.post("/api/reconciliations/build", headers=h, json={"account_id": acc_id, "month": month})
        assert r.status_code == 200, r.text
        snap = r.json().get("snapshot", r.json())
        return next(ln for ln in snap["lines"] if ln["employee_id"] == emp_id)

    before = line()
    assert upload(c, h, "/api/leaves/upload",
                  xlsx([["Employee ID", "Date", "Days"], ["SAN1002", "2027-02-03", 1], ["SAN1002", "2027-02-04", 1]])).status_code == 200
    assert upload(c, h, "/api/holidays/upload", xlsx([["Location", "Date", "Name"], ["India", "2027-02-10", "Test Holiday"]])).status_code == 200
    after = line()
    assert after["leave_days"] == before["leave_days"] + 2
    assert after["holidays"] == before["holidays"] + 1
    assert after["working_days"] == before["working_days"] - 1
    assert after["expected_days"] == before["expected_days"] - 3


# ---- criterion 6: roles and audit
@pytest.mark.parametrize("who", ["finance", "sales", "cfo"])
@pytest.mark.parametrize("path", ["/api/leaves/upload", "/api/holidays/upload"])
def test_non_pmo_users_cannot_upload(c, who, path):
    """AC6: Only PMO users can upload (others get 403)."""
    h = login(c, who)
    content = xlsx([["Location", "Date", "Name"], ["Nowhere", "2027-03-01", "X"]])
    assert upload(c, h, path, content).status_code == 403


def test_anonymous_upload_is_rejected(c):
    """AC6: an upload with no login is refused."""
    r = c.post("/api/leaves/upload", files={"file": XLSX[:1] + (xlsx([["Employee ID", "Date"]]), XLSX[1])})
    assert r.status_code in (401, 403)


def test_forbidden_upload_changes_nothing(c):
    """AC6: a 403 upload leaves no data behind."""
    h = login(c, "finance")
    upload(c, h, "/api/holidays/upload", xlsx([["Location", "Date", "Name"], ["UK", "2027-03-02", "Never"]]))
    assert not [x for x in c.get("/api/holidays", headers=login(c, "pmohead")).json() if x["location"] == "UK" and x["day"] == "2027-03-02"]


def test_admin_can_upload(c):
    """AC6: admin is allowed as well as PMO."""
    h = login(c, "admin")
    r = upload(c, h, "/api/holidays/upload", xlsx([["Location", "Date", "Name"], ["UK", "2027-03-03", "Admin Day"]]))
    assert r.status_code == 200, r.text


def test_each_upload_is_recorded_in_the_audit_log(c):
    """AC6: each upload is recorded in the audit log."""
    h = login(c, "sowlead")
    leave_before = len(audit_rows("leave"))
    hol_before = len(audit_rows("holiday"))
    assert upload(c, h, "/api/leaves/upload", xlsx([["Employee ID", "Date"], ["SAN1001", "2027-11-01"]])).status_code == 200
    assert upload(c, h, "/api/holidays/upload", xlsx([["Location", "Date", "Name"], ["UK", "2027-11-02", "Audit Day"]])).status_code == 200
    assert len(audit_rows("leave")) == leave_before + 1
    assert len(audit_rows("holiday")) == hol_before + 1


# ---- review findings on the first implementation: each test failed before its fix
def _leave_days(c, h, code, day):
    emp_id, _ = employee_id(c, h, code)
    return [x["days"] for x in leaves_of(c, h, emp_id) if x["day"] == day]


def test_days_apply_to_a_one_day_range_and_must_match_longer_ranges(c):
    """AC1/AC5: a half day given as From = To keeps its 0.5; Days that disagree with the range are skipped, not guessed."""
    h = login(c, "pmohead")
    r = upload(c, h, "/api/leaves/upload", xlsx([["Employee ID", "From", "To", "Days"],
                                                 ["SAN1003", "2027-04-05", "2027-04-05", 0.5],
                                                 ["SAN1003", "2027-04-06", "2027-04-08", 2],
                                                 ["SAN1003", "2027-04-12", "2027-04-13", 2]])).json()
    assert _leave_days(c, h, "SAN1003", "2027-04-05") == [0.5]
    assert [s["row"] for s in r["skipped"]] == [3] and "does not match" in r["skipped"][0]["reason"]
    assert _leave_days(c, h, "SAN1003", "2027-04-12") == [1.0] and _leave_days(c, h, "SAN1003", "2027-04-13") == [1.0]


def test_single_date_accepts_at_most_one_day(c):
    h = login(c, "pmohead")
    r = upload(c, h, "/api/leaves/upload", xlsx([["Employee ID", "Date", "Days"], ["SAN1004", "2027-04-07", 5]])).json()
    assert r["created"] == 0 and r["skipped"][0]["row"] == 2
    assert _leave_days(c, h, "SAN1004", "2027-04-07") == []


def test_date_column_wins_over_a_weekday_name_column(c):
    h = login(c, "pmohead")
    r = upload(c, h, "/api/holidays/upload", xlsx([["Location", "Date", "Day", "Name"], ["India", "2027-04-14", "Wednesday", "Test Day One"]])).json()
    assert r["created"] == 1 and r["skipped"] == []


def test_holiday_location_matches_employee_locations_whatever_the_case(c):
    h = login(c, "pmohead")
    r = upload(c, h, "/api/holidays/upload", csv([["Location", "Date", "Name"], ["india", "2027-04-15", "Lower Case Day"],
                                                  ["Mars", "2027-04-16", "Nowhere Day"]]), CSV).json()
    assert r["created"] == 1 and [s["row"] for s in r["skipped"]] == [3]
    stored = [x for x in c.get("/api/holidays", headers=h).json() if x["day"] in ("2027-04-15", "2027-04-16")]
    assert [(x["location"], x["day"]) for x in stored] == [("India", "2027-04-15")]


def test_leave_only_on_working_days(c):
    h = login(c, "pmohead")
    assert upload(c, h, "/api/holidays/upload", xlsx([["Location", "Date", "Name"], ["India", "2027-04-21", "Test Midweek Holiday"]])).status_code == 200
    r = upload(c, h, "/api/leaves/upload", xlsx([["Employee ID", "From", "To", "Date"],
                                                 ["SAN1005", "2027-04-19", "2027-04-23", None],
                                                 ["SAN1005", None, None, "2027-04-24"],
                                                 ["SAN1005", "2027-04-24", "2027-04-25", None]])).json()
    assert r["created"] == 4
    assert _leave_days(c, h, "SAN1005", "2027-04-21") == []
    reasons = {s["row"]: s["reason"] for s in r["skipped"]}
    assert set(reasons) == {3, 4} and "weekend" in reasons[3] and "No working days" in reasons[4]


def test_bad_days_values_are_skipped_not_server_errors(c):
    from datetime import datetime
    h = login(c, "pmohead")
    r = upload(c, h, "/api/leaves/upload", xlsx([["Employee ID", "Date", "Days"], ["SAN1003", "2027-04-26", "nan"],
                                                 ["SAN1003", "2027-04-27", datetime(2027, 1, 1)], ["SAN1003", "2027-04-28", "inf"]]))
    assert r.status_code == 200, r.text
    assert [s["row"] for s in r.json()["skipped"]] == [2, 3, 4]


def test_too_long_text_and_too_long_ranges_are_skipped(c):
    h = login(c, "pmohead")
    r = upload(c, h, "/api/leaves/upload", xlsx([["Employee ID", "From", "To", "Leave Type"],
                                                 ["SAN1004", "2027-04-26", "2027-04-26", "x" * 60],
                                                 ["SAN1004", "2027-04-27", "2037-04-27", "Annual"]])).json()
    assert r["created"] == 0 and [s["row"] for s in r["skipped"]] == [2, 3]


def test_duplicate_rows_in_one_file_are_skipped(c):
    h = login(c, "pmohead")
    r = upload(c, h, "/api/leaves/upload", xlsx([["Employee ID", "Date", "Days"], ["SAN1004", "2027-04-29", 1], ["SAN1004", "2027-04-29", 0.5]])).json()
    assert r["created"] == 1 and r["updated"] == 0
    assert r["skipped"][0]["row"] == 3 and "Duplicate of row 2" in r["skipped"][0]["reason"]
    assert _leave_days(c, h, "SAN1004", "2027-04-29") == [1.0]


def test_unreadable_or_wrong_files_are_refused_whole(c):
    h = login(c, "pmohead")
    assert upload(c, h, "/api/leaves/upload", b"PK-not-a-workbook").status_code == 422
    assert upload(c, h, "/api/leaves/upload", xlsx([["Name", "Comment"], ["x", "y"]])).status_code == 422
    assert upload(c, h, "/api/holidays/upload", csv([["Country"], ["India"]]), CSV).status_code == 422


def test_audit_entry_records_the_upload_report(c):
    h = login(c, "pmohead")
    upload(c, h, "/api/holidays/upload", xlsx([["Location", "Date", "Name"], ["UK", "2027-05-17", "Audit Test Day"]]))
    detail = audit_rows("holiday")[-1][2]
    assert detail["file"] == "sheet.xlsx" and detail["rows"] == 1 and {"created", "updated", "skipped"} <= detail.keys()
