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
        line("SAN3001", "Anil Prakash", "DEMO-RD-REL", "AP", "Release Management", "Approved",
             {d[0]: "1", d[1]: 1, d[2]: "1", d[3]: "0.5"}),
        line("SAN3001", "Anil Prakash", "DEMO-RD-REL", "AP", "Release Management", "Pending",
             {d[4]: "1", d[5]: 1} if pending_sow_days else {d[4]: "1"}),
        line("SAN3003", "Divya Francis", "DEMO-RD-TEST", "DF", "Test Management", "Approved",
             {d[0]: 1, d[1]: "0.75", d[2]: "0"}),
        line("SAN3003", "Divya Francis", "DEMO-RD-TEST", "DF", "Test Management", "Not Submitted", {d[3]: "1"}),
        line("SAN1003", "Rahul Verma", "ZZ-DEMO-UNMAPPED", "KR", "Demo support", "Approved", {d[0]: "1", d[1]: 1.0}),
        [None] * (len(HEAD) + len(DAYS) + 1),  # blank row
        line("SAN3004", "Ravi Desai", "DEMO-RD-LEAD", "RD", "Account Delivery Lead", "Approved", {}),  # nothing logged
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
    # sheet rows: header is row 1, data rows 2-6, blank row 7, the line with no days row 8, totals row 9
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
    assert anil["sow_number"]  # DEMO-RD-REL is in the demo job-code map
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


# ---- review fixes on PR #36
def weekdays(start: date, end: date):
    out, d = [], start
    while d <= end:
        if d.weekday() < 5:
            out.append(d)
        d = date.fromordinal(d.toordinal() + 1)
    return out


def timelog(days_cols, lines) -> bytes:
    """lines: (emp_id, emp_name, job, status, {date: value})"""
    wb = Workbook()
    ws = wb.active
    ws.append(HEAD + [d.strftime("%d-%b-%Y") for d in days_cols] + [TOTAL])
    for emp, name, job, status, days in lines:
        cells = [days.get(d, "") for d in days_cols]
        ws.append([emp, name, job, "Demo project", "XX", "Demo job", "Demo Client", status, "demo log", "-", *cells,
                   sum(float(v) for v in cells if v != "")])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def post(c, h, data, name="timelogs.xlsx"):
    return c.post("/api/timesheets/upload-ctr", headers=h, files={"file": (name, io.BytesIO(data), XLSX)})


def lines_between(c, h, month, codes):
    return [t for t in c.get(f"/api/timesheets?month={month}", headers=h).json()
            if t["source"] == "timelog_upload" and t["emp_code"] in codes]


def test_signed_off_month_is_refused_and_nothing_changes(c):
    """The demo Vodafone reconciliation for September 2026 is Approved and invoiced."""
    h = login(c, "pmohead")
    sep = weekdays(date(2026, 9, 1), date(2026, 9, 30))
    before = c.get("/api/timesheets?month=2026-09", headers=h).json()
    r = post(c, h, timelog(sep, [("SAN3001", "Anil Prakash", "DEMO-RD-REL", "Approved", {sep[0]: 1})]))
    assert r.status_code == 409, r.text
    assert "September 2026" in r.json()["detail"] and "Vodafone" in r.json()["detail"] and "reopen" in r.json()["detail"]
    assert c.get("/api/timesheets?month=2026-09", headers=h).json() == before


def test_replace_only_between_first_and_last_day(c):
    h = login(c, "pmohead")
    jan = weekdays(date(2027, 1, 1), date(2027, 1, 31))
    assert post(c, h, timelog(jan, [("SAN3004", "Ravi Desai", "NB-IPM-001", "Approved",
                                     {date(2027, 1, 4): 1, date(2027, 1, 26): 1})])).status_code == 200
    span = weekdays(date(2027, 1, 25), date(2027, 2, 24))  # a 25th-to-24th file
    r = post(c, h, timelog(span, [("SAN3004", "Ravi Desai", "NB-IPM-001", "Approved", {date(2027, 2, 2): 1})]))
    assert r.status_code == 200, r.text
    assert r.json()["from"] == "2027-01-25" and r.json()["to"] == "2027-02-24"
    jan_days = sorted(t["work_date"] for t in lines_between(c, h, "2027-01", {"SAN3004"}))
    assert jan_days == ["2027-01-04"]  # kept: before the new file's first day; 26 Jan replaced
    assert [t["work_date"] for t in lines_between(c, h, "2027-02", {"SAN3004"})] == ["2027-02-02"]


def test_replace_only_the_people_in_the_file(c):
    h = login(c, "pmohead")
    mar = weekdays(date(2027, 3, 1), date(2027, 3, 31))
    both = [("SAN3002", "Rhea Pillai", "DEMO-RD-DEP", "Approved", {mar[0]: 1}),
            ("SAN3004", "Ravi Desai", "NB-IPM-001", "Approved", {mar[0]: 1, mar[1]: 1})]
    r = post(c, h, timelog(mar, both))
    assert r.status_code == 200, r.text
    assert set(r.json()["accounts"]) == {"Vodafone UK", "Northbridge Bank"}
    r = post(c, h, timelog(mar, [("SAN3002", "Rhea Pillai", "DEMO-RD-DEP", "Approved", {mar[2]: 1})]))  # one client only
    assert r.status_code == 200 and r.json()["accounts"] == ["Vodafone UK"]
    got = {(t["emp_code"], t["work_date"]) for t in lines_between(c, h, "2027-03", {"SAN3002", "SAN3004"})}
    assert got == {("SAN3002", mar[2].isoformat()), ("SAN3004", mar[0].isoformat()), ("SAN3004", mar[1].isoformat())}


def test_hours_ctr_with_status_column_stays_hours(c):
    h = login(c, "pmohead")
    csv_text = "Emp ID,Emp Name,Job Name,Status,05-Oct-2026,06-Oct-2026\nHS001,Hours Status Person,HS-001,Approved,8,4\n"
    r = c.post("/api/timesheets/upload-ctr", headers=h, files={"file": ("ctr.csv", io.BytesIO(csv_text.encode()), "text/csv")})
    assert r.status_code == 200, r.text
    assert r.json()["layout"] == "hours"
    got = [t for t in c.get("/api/timesheets?month=2026-10", headers=h).json() if t["emp_code"] == "HS001"]
    assert sorted(t["hours"] for t in got) == [4, 8]


def test_day_values_that_look_like_hours_are_refused(c):
    h = login(c, "pmohead")
    apr = weekdays(date(2027, 4, 1), date(2027, 4, 30))
    r = post(c, h, timelog(apr, [("SAN3002", "Rhea Pillai", "DEMO-RD-DEP", "Approved", {apr[0]: 1, apr[1]: 8})]))
    assert r.status_code == 422
    assert "hours, not days" in r.json()["detail"]
    assert not lines_between(c, h, "2027-04", {"SAN3002"})


def test_no_status_skipped_and_name_without_id_kept(c):
    h = login(c, "pmohead")
    may = weekdays(date(2027, 5, 1), date(2027, 5, 31))
    r = post(c, h, timelog(may, [("", "Rhea Pillai", "DEMO-RD-DEP", "Approved", {may[0]: 1}),
                                 ("SAN3002", "Rhea Pillai", "DEMO-RD-DEP", "", {may[1]: 1})]))
    assert r.status_code == 200, r.text
    assert [s["row"] for s in r.json()["skipped"]] == [3] and "no Status" in r.json()["skipped"][0]["reason"]
    got = lines_between(c, h, "2027-05", {"SAN3002"})
    assert [(t["work_date"], t["staff_name"], bool(t["employee_id"])) for t in got] == [(may[0].isoformat(), "Rhea Pillai", True)]


def test_not_submitted_days_count_as_missing_for_defaulters(c):
    """Decision to confirm with the PMO: Approved and Pending days count as submitted; Not Submitted days do not."""
    h = login(c, "pmohead")
    nb = next(a for a in c.get("/api/crm/accounts", headers=h).json() if a["name"] == "Northbridge Bank")
    sow = next(s for s in c.get("/api/sows", headers=h).json() if s["title"] == "Integration platform modernisation")
    emp = c.post("/api/employees", headers=h, json={"emp_code": "SAN9901", "name": "Demo Joiner", "location": "UK"})
    assert emp.status_code in (200, 201), emp.text
    ro = c.post("/api/roster", headers=h, json={"account_id": nb["id"], "employee_id": emp.json()["id"], "sow_id": sow["id"],
                                                "team": "Northbridge Core", "onboard_date": "2026-12-28"})
    assert ro.status_code in (200, 201), ro.text
    dec = weekdays(date(2026, 12, 1), date(2026, 12, 31))
    d28, d29, d30, d31 = date(2026, 12, 28), date(2026, 12, 29), date(2026, 12, 30), date(2026, 12, 31)

    def defaulter(status):
        days = {d28: 1, d29: 1}
        upload = [("SAN9901", "Demo Joiner", "NB-IPM-001", "Approved", days),
                  ("SAN9901", "Demo Joiner", "NB-IPM-001", status, {d30: 1, d31: 1})]
        assert post(c, h, timelog(dec, upload)).status_code == 200
        rec = c.post("/api/reconciliations/build", json={"account_id": nb["id"], "month": "2026-12"}, headers=h)
        assert rec.status_code == 200, rec.text
        return next((d for d in rec.json()["snapshot"]["exceptions"]["defaulters"] if d["emp_code"] == "SAN9901"), None)

    d = defaulter("Not Submitted")
    assert d and d["logged_days"] == 2 and d["missing_dates"] == [d30.isoformat(), d31.isoformat()]
    assert defaulter("Pending") is None


def test_name_matching_two_employees_is_skipped(c):
    """A row with no Emp ID whose name matches two employees is not given to either of them."""
    h = login(c, "pmohead")
    for code in ("SAN9902", "SAN9903"):
        r = c.post("/api/employees", headers=h, json={"emp_code": code, "name": "Demo Twin", "location": "India"})
        assert r.status_code in (200, 201), r.text
    jun = weekdays(date(2027, 6, 1), date(2027, 6, 30))
    r = post(c, h, timelog(jun, [("", "Demo Twin", "NB-IPM-001", "Approved", {jun[0]: 1}),
                                 ("SAN9902", "Demo Twin", "NB-IPM-001", "Approved", {jun[1]: 1})]))
    assert r.status_code == 200, r.text
    out = r.json()
    assert [s["row"] for s in out["skipped"]] == [2]
    assert "name matches 2 employees; add the Emp ID" in out["skipped"][0]["reason"]
    assert out["people"] == 1 and out["job_lines"] == 1 and out["days"] == 1
    got = [t for t in c.get("/api/timesheets?month=2027-06", headers=h).json() if t["source"] == "timelog_upload"]
    assert [(t["emp_code"], t["work_date"]) for t in got] == [("SAN9902", jun[1].isoformat())]


def test_a_milestone_invoice_does_not_lock_the_month(c):
    """Only a monthly (time-based) invoice locks a month's timesheets; a fixed-price milestone invoice does not."""
    pmo, fin = login(c, "sowlead"), login(c, "finance")
    nb = next(s for s in c.get("/api/sows", headers=pmo).json()
              if s["account"] == "Northbridge Bank" and s["status"] == "Signed" and s["number"].startswith("SOW-NORT-"))
    ms = c.post(f"/api/sows/{nb['id']}/milestones", json={"name": "Lock test", "amount": 1000, "due_date": "2026-12-15"},
                headers=pmo).json()
    c.post(f"/api/milestones/{ms['id']}/complete", headers=pmo)
    inv = c.post(f"/api/invoices/milestone/{ms['id']}", json={"override_reason": "Test: billing ahead of PO"}, headers=fin)
    assert inv.status_code == 200, inv.text
    period = inv.json()["period"]  # a milestone invoice carries the month it was raised in
    y, m = int(period[:4]), int(period[5:7])
    days = weekdays(date(y, m, 1), date(y + (m == 12), m % 12 + 1, 1))[:-1] if m == 12 else weekdays(date(y, m, 1), date(y, m + 1, 1))
    days = [d for d in days if d.month == m]
    r = post(c, login(c, "pmohead"), timelog(days, [("SAN3004", "Ravi Desai", "NB-IPM-001", "Approved", {days[2]: 1})]))
    assert r.status_code == 200, r.text
