"""E07-S06: import the Zoho Analytics timelog workbook (one row per person and job, one column per day, values in days).

The workbook is synthetic: demo employees and job codes from seed.py, one made-up unmapped job code, a blank row and a
totals row, in the same layout as the Zoho Analytics export.
"""
import io
from collections import defaultdict
from datetime import date

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.config import settings
from app.main import app

HEAD = ["Emp ID", "Emp Name", "Job Name", "Project Name", "Work Item (Manager)", "Description(Job)", "Client Name", "Status",
        "Description(log)", "Name"]
DAYS = [date(2026, 12, d) for d in range(1, 32) if date(2026, 12, d).weekday() < 5]
DAY_HEADERS = [d.strftime("%d-%b-%Y") for d in DAYS]  # '01-Dec-2026', as text
TOTAL = "Total Divided Hours"  # the export's name; the values are days


def line(emp, name, job, mgr, desc, status, days: dict):
    cells = [days.get(d, "") for d in DAYS]
    total = sum(float(v) for v in cells if v not in ("", None))
    return [emp, name, job, "Demo project", mgr, desc, "Demo Client", status, "demo log", "-", *cells, total]


def sample_rows(pending_sow_days=True):
    d = DAYS
    rows = [
        line("SAN3001", "Anil Prakash", "VF-TRE-REL", "AP", "Release Management", "Approved",
             {d[0]: "1", d[1]: 1, d[2]: "1", d[3]: "0.5"}),
        line("SAN3001", "Anil Prakash", "VF-TRE-REL", "AP", "Release Management", "Pending",
             {d[4]: "1", d[5]: 1} if pending_sow_days else {d[4]: "1"}),
        line("SAN3003", "Divya Francis", "VF-TRE-TEST", "DF", "Test Management", "Approved",
             {d[0]: 1, d[1]: "0.75", d[2]: "0"}),
        line("SAN3003", "Divya Francis", "VF-TRE-TEST", "DF", "Test Management", "Not Submitted", {d[3]: "1"}),
        line("SAN1003", "Rahul Verma", "ZZ-DEMO-UNMAPPED", "KR", "Demo support", "Approved", {d[0]: "1", d[1]: 1.0}),
        [None] * (len(HEAD) + len(DAYS) + 1),  # blank row
        line("SAN3004", "Ravi Desai", "VF-TRE-ADL", "RD", "Account Delivery Lead", "Approved", {}),  # nothing logged
    ]
    totals = ["Grand Total:", None, "", "", "", "", "", "", "", ""]
    for i in range(len(DAYS) + 1):
        totals.append(sum(float(r[len(HEAD) + i]) for r in rows if r[0] and r[len(HEAD) + i] not in ("", None)))
    rows.append(totals)
    return rows


def workbook(rows) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(HEAD + DAY_HEADERS + [TOTAL])
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as client:
        yield client


def login(c, who):
    r = c.post("/api/auth/login", json={"email": f"{who}@sandhata.com", "password": "Project360!"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def upload(c, h, rows):
    return c.post("/api/timesheets/upload-ctr", headers=h, files={"file": ("timelogs.xlsx", io.BytesIO(workbook(rows)), XLSX)})


def month_lines(c, h):
    """The month's lines loaded from the timelog file (the demo data also has December lines from the Zoho People mock)."""
    return [t for t in c.get("/api/timesheets?month=2026-12", headers=h).json() if t["source"] == "timelog_upload"]


@pytest.fixture(scope="module")
def uploaded(c):
    pmo = login(c, "pmohead")
    r = upload(c, pmo, sample_rows())
    assert r.status_code == 200, r.text
    return r.json()


# 1. the reply reports people, job lines and days read, and rows skipped with the reason
def test_report_counts(uploaded):
    r = uploaded
    assert r["layout"] == "days"
    assert r["people"] == 3
    assert r["job_lines"] == 5
    assert r["days"] == 10.25
    assert r["days_by_status"] == {"Approved": 7.25, "Pending": 2, "Not Submitted": 1}
    assert r["months"] == ["2026-12"]
    reasons = {s["reason"] for s in r["skipped"]}
    assert len(r["skipped"]) == 2
    assert any("total" in x.lower() for x in reasons)
    assert any("no days" in x.lower() for x in reasons)
    # sheet rows: header is row 1, data rows 2-6, blank row 7, the empty line row 8, totals row 9
    assert sorted(s["row"] for s in r["skipped"]) == [8, 9]


def test_only_pmo_can_upload(c):
    r = upload(c, login(c, "sales"), sample_rows())
    assert r.status_code == 403


# 2. values are days, not hours; Emp ID and Emp Name identify the person; totals and blank rows skipped
def test_values_are_days_and_people_named(c, uploaded):
    h = login(c, "pmohead")
    lines = month_lines(c, h)
    assert {t["staff_name"] for t in lines} == {"Anil Prakash", "Divya Francis", "Rahul Verma"}  # never '-' from 'Name'
    assert all(t["employee_id"] for t in lines)
    half = next(t for t in lines if t["emp_code"] == "SAN3001" and t["work_date"] == DAYS[3].isoformat())
    assert half["days"] == 0.5 and half["hours"] == 0.5 * settings.hours_per_day
    assert not [t for t in c.get("/api/timesheets?month=2026-12", headers=h).json() if "total" in (t["emp_code"] or "").lower()]


# 3. status kept; only Approved days are billable; Pending / Not Submitted shown per person and as exceptions
def test_status_kept_and_only_approved_billable(c, uploaded):
    h = login(c, "pmohead")
    lines = month_lines(c, h)
    by_status = defaultdict(float)
    for t in lines:
        by_status[t["approval_status"]] += t["days"]
    assert dict(by_status) == {"Approved": 7.25, "Pending": 2, "Not Submitted": 1}

    vf = next(a for a in c.get("/api/crm/accounts", headers=h).json() if a["name"].startswith("Vodafone"))
    rec = c.post("/api/reconciliations/build", json={"account_id": vf["id"], "month": "2026-12"}, headers=h)
    assert rec.status_code == 200, rec.text
    snap = rec.json()["snapshot"]
    anil = next(ln for ln in snap["lines"] if ln["emp_code"] == "SAN3001")
    divya = next(ln for ln in snap["lines"] if ln["emp_code"] == "SAN3003")
    assert anil["actual_days"] == 3.5 and anil["invoiceable_value"] == 3.5 * anil["bill_rate_day"]
    assert anil["pending_days"] == 2 and anil["not_submitted_days"] == 0
    assert divya["actual_days"] == 1.75 and divya["invoiceable_value"] == 1.75 * divya["bill_rate_day"]
    assert divya["pending_days"] == 0 and divya["not_submitted_days"] == 1
    unapproved = {(x["emp_code"], x["status"]): x["days"] for x in snap["exceptions"]["unapproved_time"]}
    assert unapproved[("SAN3001", "Pending")] == 2
    assert unapproved[("SAN3003", "Not Submitted")] == 1


# 4. client, job description and manager initials kept; job-code map reaches the SOW; unmapped jobs listed
def test_line_details_and_mapping(c, uploaded):
    h = login(c, "pmohead")
    lines = month_lines(c, h)
    anil = next(t for t in lines if t["emp_code"] == "SAN3001")
    assert anil["client_name"] == "Demo Client"
    assert anil["job_description"] == "Release Management"
    assert anil["approving_manager"] == "AP"
    assert anil["sow_number"]  # VF-TRE-REL is in the demo job-code map
    rahul = next(t for t in lines if t["emp_code"] == "SAN1003")
    assert rahul["sow_number"] is None

    vf = next(a for a in c.get("/api/crm/accounts", headers=h).json() if a["name"].startswith("Vodafone"))
    snap = c.post("/api/reconciliations/build", json={"account_id": vf["id"], "month": "2026-12"}, headers=h).json()["snapshot"]
    unmapped = {u["job_code"]: u for u in snap["exceptions"]["unmapped_job_codes"]}
    assert unmapped["ZZ-DEMO-UNMAPPED"]["days"] == 2
    assert "Rahul Verma" in unmapped["ZZ-DEMO-UNMAPPED"]["staff"]


# 5. uploading the same month again replaces that month's lines from this file
def test_upload_again_replaces(c, uploaded):
    h = login(c, "pmohead")
    before = sum(t["days"] for t in month_lines(c, h))
    again = upload(c, h, sample_rows())
    assert again.status_code == 200, again.text
    assert sum(t["days"] for t in month_lines(c, h)) == before == 10.25
    changed = upload(c, h, sample_rows(pending_sow_days=False))  # one Pending day dropped from the file
    assert changed.status_code == 200, changed.text
    assert sum(t["days"] for t in month_lines(c, h)) == 9.25
    upload(c, h, sample_rows())  # put the full sample back for the other tests


# 6. each person's total days equals the file's Total column
def test_person_totals_match_total_column(c, uploaded):
    h = login(c, "pmohead")
    want = defaultdict(float)
    for r in sample_rows():
        if r[0] and r[0].startswith("SAN"):
            want[r[0]] += r[-1]
    got = defaultdict(float)
    for t in month_lines(c, h):
        got[t["emp_code"]] += t["days"]
    assert {k: v for k, v in want.items() if v} == dict(got)


def test_hours_ctr_still_reads_hours(c):
    """The older CTR layout (Staff Name ... one column per day, hours) is unchanged."""
    h = login(c, "pmohead")
    csv_text = "Staff Name,Employee ID,Job Code,Project Description,Approving Manager,2026-10-01,2026-10-02\nHours Person,HP001,HP-001,Hours test,Mgr,8,4\n"
    r = c.post("/api/timesheets/upload-ctr", headers=h, files={"file": ("ctr.csv", io.BytesIO(csv_text.encode()), "text/csv")})
    assert r.status_code == 200 and r.json()["rows"] == 2
    got = [t for t in c.get("/api/timesheets?month=2026-10", headers=h).json() if t["emp_code"] == "HP001"]
    assert sorted(t["hours"] for t in got) == [4, 8] and all(t["approval_status"] == "Approved" for t in got)
