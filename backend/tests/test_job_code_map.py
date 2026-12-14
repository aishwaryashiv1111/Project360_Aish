"""E07-S07: upload the job-code map and match timesheet lines to it.

All content is synthetic: made-up job codes, projects and client-name variants, demo SOWs and employees from seed.py.
The timelog lines are in January and February 2027 so they do not touch the other tests' months.
"""
import csv as csvmod
import io
from datetime import date

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.main import app

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAP_HEAD = ["Job", "Project", "Client", "SOW", "Work item code", "Budget group", "Description", "WBS", "CC", "AUC", "Day rate"]
MAP_ROWS = [
    ["XYZ-123", "", "", "SOW-VODA-2026-0005", "WI-100", "Test Management", "Synthetic test item", "WBS-1", "CC-1", "AUC-1", 512.346],
    ["Development", "Alpha Portal", "Vodafone", "SOW-VODA-2026-0004", "WI-200", "Build", "Alpha build", "WBS-2", "CC-2", "AUC-2", 450],
    ["Development", "Beta Ledger", "Northbridge Bank", "SOW-NORT-2026-0002", "WI-300", "Build", "Beta build", "", "", "", 400],
    ["HLD", "Alpha Portal", "Unknown Client Co", "SOW-VODA-2026-0004", "WI-400", "", "", "", "", "", 300],      # row 5: client
    ["QQQ-1", "", "", "SOW-NOPE-0000", "", "", "", "", "", "", ""],                                             # row 6: SOW
    ["", "Alpha Portal", "", "SOW-VODA-2026-0004", "", "", "", "", "", "", ""],                                 # row 7: no job
    ["xyz - 123", "", "", "SOW-VODA-2026-0005", "", "", "", "", "", "", ""],                                   # row 8: repeat
    ["RATE-1", "", "", "SOW-VODA-2026-0005", "", "", "", "", "", "", "abc"],                                   # row 9: rate
    ["Development", "Gamma", "Northbridge Bank", "SOW-VODA-2026-0004", "", "", "", "", "", "", ""],            # row 10: account
]

TL_HEAD = ["Emp ID", "Emp Name", "Job Name", "Project Name", "Work Item (Manager)", "Description(Job)", "Client Name", "Status",
           "Description(log)", "Name"]
JAN = [date(2027, 1, 4), date(2027, 1, 5), date(2027, 1, 6)]
FEB = [date(2027, 2, 1), date(2027, 2, 2)]


def xlsx(head, rows) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(head)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def csv_bytes(head, rows) -> bytes:
    out = io.StringIO()
    w = csvmod.writer(out)
    w.writerow(head)
    w.writerows(rows)
    return out.getvalue().encode()


def timelog(days, lines) -> bytes:
    """lines: (emp id, name, job, project, client, days logged on each day)"""
    rows = [[e, n, job, proj, "PM", "demo", client, "Approved", "demo log", "-", *[v] * len(days), v * len(days)]
            for e, n, job, proj, client, v in lines]
    return xlsx(TL_HEAD + [d.strftime("%d-%b-%Y") for d in days] + ["Total Divided Hours"], rows)


JAN_LINES = [
    ("SAN1003", "Rahul Verma", "XYZ - 123", "Any project", "Vodafone UK", 1),        # code written with spaces
    ("SAN1005", "Arjun Das", "development", "Alpha Portal", "Vodafone VOIS", 1),      # generic job, client variant
    ("SAN1001", "Karthik Reddy", "Development", "Beta Ledger", "Northbridge Bank", 1),  # same generic job, other project
    ("SAN1003", "Rahul Verma", "Development", "Unknown Project", "Vodafone UK", 0.5),   # generic job, no project match
    ("SAN1005", "Arjun Das", "NEW-999", "Delta", "Vodafone UK", 1),                    # job not in the map
]


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as client:
        yield client


def login(c, who):
    r = c.post("/api/auth/login", json={"email": f"{who}@sandhata.com", "password": "Project360!"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def upload_map(c, h, content, name="job-codes.xlsx", kind=XLSX):
    return c.post("/api/job-codes/upload", headers=h, files={"file": (name, io.BytesIO(content), kind)})


def upload_timelog(c, h, content):
    return c.post("/api/timesheets/upload-ctr", headers=h, files={"file": ("timelogs.xlsx", io.BytesIO(content), XLSX)})


def sow_ids(c, h):
    return {s["number"]: s["id"] for s in c.get("/api/sows", headers=h).json()}


def account_id(c, h, name):
    return next(a["id"] for a in c.get("/api/crm/accounts", headers=h).json() if a["name"] == name)


def lines(c, h, month):
    return [t for t in c.get(f"/api/timesheets?month={month}", headers=h).json() if t["source"] == "timelog_upload"]


def audit_rows(entity):
    from app.db import SessionLocal
    from app.models import Sow, AuditLog
    with SessionLocal() as db:
        return [(a.action, a.detail) for a in db.query(AuditLog).filter(AuditLog.entity == entity).order_by(AuditLog.id)]


@pytest.fixture(scope="module")
def setup(c):
    """Timelog first (lines unmapped), then the client aliases, then the job-code map upload."""
    pmo = login(c, "pmohead")
    r = upload_timelog(c, pmo, timelog(JAN, JAN_LINES))
    assert r.status_code == 200, r.text
    assert all(t["sow_id"] is None for t in lines(c, pmo, "2027-01"))
    vf = account_id(c, pmo, "Vodafone UK")
    for alias in ("Vodafone", "Vodafone Group", "Vodafone VOIS"):
        r = c.post("/api/client-aliases", headers=pmo, json={"alias": alias, "account_id": vf})
        assert r.status_code == 200, r.text
    r = upload_map(c, pmo, xlsx(MAP_HEAD, MAP_ROWS))
    assert r.status_code == 200, r.text
    return r.json()


# 1. upload (Excel or CSV) with every work-item column; the reply reports created, updated and skipped rows with reasons
def test_upload_reports_created_updated_skipped(setup):
    r = setup
    assert r["rows"] == 9
    assert r["created"] == 3 and r["updated"] == 0
    reasons = {s["row"]: s["reason"] for s in r["skipped"]}
    assert sorted(reasons) == [5, 6, 7, 8, 9, 10]
    assert "Unknown Client Co" in reasons[5] and "Admin" in reasons[5]
    assert "SOW-NOPE-0000" in reasons[6]
    assert "job" in reasons[7].lower()
    assert "row 2" in reasons[8]
    assert "abc" in reasons[9]
    assert "Vodafone UK" in reasons[10] and "Northbridge Bank" in reasons[10]


def test_upload_stores_work_item_fields(c, setup):
    h = login(c, "pmohead")
    sows = sow_ids(c, h)
    maps = c.get("/api/job-codes", headers=h).json()
    xyz = next(m for m in maps if m["client_code"] == "WI-100")
    assert xyz["job_code"] == "XYZ-123" and xyz["sow_id"] == sows["SOW-VODA-2026-0005"]
    assert (xyz["budget_group"], xyz["description"], xyz["wbs"], xyz["cost_centre"], xyz["auc"]) == (
        "Test Management", "Synthetic test item", "WBS-1", "CC-1", "AUC-1")
    assert xyz["bill_rate_day"] == 512.35  # money rounded with r2()
    alpha = next(m for m in maps if m["client_code"] == "WI-200")
    assert (alpha["job_name"], alpha["project_name"], alpha["client_name"]) == ("Development", "Alpha Portal", "Vodafone")
    assert alpha["account_id"] == account_id(c, h, "Vodafone UK") and alpha["account"] == "Vodafone UK"
    assert alpha["sow_number"] == "SOW-VODA-2026-0004"


def test_reupload_csv_updates_in_place(c, setup):
    h = login(c, "pmohead")
    before = len(c.get("/api/job-codes", headers=h).json())
    rows = [list(MAP_ROWS[0]), list(MAP_ROWS[1])]
    rows[0][0] = "xyz - 123"  # the same job written differently updates the same row
    rows[1][10] = 455
    r = upload_map(c, h, csv_bytes(MAP_HEAD, rows), "job-codes.csv", "text/csv")
    assert r.status_code == 200, r.text
    assert (r.json()["created"], r.json()["updated"], r.json()["skipped"]) == (0, 2, [])
    maps = c.get("/api/job-codes", headers=h).json()
    assert len(maps) == before
    assert next(m for m in maps if m["client_code"] == "WI-200")["bill_rate_day"] == 455
    assert next(m for m in maps if m["client_code"] == "WI-100")["job_code"] == "XYZ-123"  # stored code not rewritten
    # put the rate back for the pack test
    upload_map(c, h, xlsx(MAP_HEAD, MAP_ROWS[1:2]))


def test_upload_is_pmo_only_and_audited(c, setup):
    assert upload_map(c, login(c, "sales"), xlsx(MAP_HEAD, MAP_ROWS)).status_code == 403
    assert upload_map(c, login(c, "cfo"), xlsx(MAP_HEAD, MAP_ROWS)).status_code == 403
    rows = audit_rows("JobCodeMap")
    ups = [d for a, d in rows if a == "upload"]
    assert ups and ups[0]["created"] == 3 and ups[0]["skipped"] == 6


def test_upload_rejects_a_file_without_job_or_sow_columns(c):
    r = upload_map(c, login(c, "pmohead"), csv_bytes(["Name", "Value"], [["a", "b"]]), "x.csv", "text/csv")
    assert r.status_code == 422
    assert "Job" in r.json()["detail"] and "SOW" in r.json()["detail"]


# 2. job codes match regardless of spaces and case
def test_job_code_matches_regardless_of_spaces_and_case(c, setup):
    h = login(c, "pmohead")
    sows = sow_ids(c, h)
    line = next(t for t in lines(c, h, "2027-01") if t["job_code"] == "XYZ - 123")
    assert line["sow_id"] == sows["SOW-VODA-2026-0005"]
    assert line["job_code"] == "XYZ - 123"  # the stored code keeps its spelling


def test_manual_mapping_matches_regardless_of_spaces_and_case(c, setup):
    h = login(c, "pmohead")
    sows = sow_ids(c, h)
    r = c.post("/api/job-codes", headers=h, json={"job_code": "ABC-777", "sow_id": sows["SOW-NORT-2026-0002"]})
    assert r.status_code == 200, r.text
    r = upload_timelog(c, h, timelog(FEB, [("SAN1001", "Karthik Reddy", "abc - 777", "Any", "Northbridge Bank", 1)]))
    assert r.status_code == 200, r.text
    feb = [t for t in lines(c, h, "2027-02") if t["job_code"] == "abc - 777"]
    assert feb and all(t["sow_id"] == sows["SOW-NORT-2026-0002"] for t in feb)


# 3. generic job names map by job + project + client
def test_generic_job_maps_by_project_and_client(c, setup):
    h = login(c, "pmohead")
    sows = sow_ids(c, h)
    jan = lines(c, h, "2027-01")
    arjun = [t for t in jan if t["emp_code"] == "SAN1005" and t["job_code"] == "development"]
    karthik = [t for t in jan if t["emp_code"] == "SAN1001"]
    assert arjun and all(t["sow_id"] == sows["SOW-VODA-2026-0004"] for t in arjun)
    assert karthik and all(t["sow_id"] == sows["SOW-NORT-2026-0002"] for t in karthik)
    other = [t for t in jan if t["project_description"] == "Unknown Project"]
    assert other and all(t["sow_id"] is None for t in other)  # 'Development' alone is not enough


def test_pack_uses_the_matched_work_item(c, setup):
    h = login(c, "pmohead")
    sid = sow_ids(c, h)["SOW-VODA-2026-0004"]
    pack = c.get(f"/api/sows/{sid}/timesheet-pack?month=2027-01", headers=h).json()
    row = next(d for d in pack["detail"] if d["Name"] == "Arjun Das")
    assert (row["Project Code"], row["Budget Group"], row["WBS"], row["Rate"], row["Effort in Days"]) == ("WI-200", "Build", "WBS-2", 450, 3)
    assert row["Value"] == 1350


def test_most_specific_mapping_wins(c, setup):
    h = login(c, "pmohead")
    sows = sow_ids(c, h)
    # an unscoped 'Design' row and a project-scoped one: the scoped one wins for its project only
    r = upload_map(c, h, xlsx(MAP_HEAD, [["Design", "", "", "SOW-VODA-2026-0005", "", "", "", "", "", "", ""],
                                         ["Design", "Beta Ledger", "", "SOW-NORT-2026-0002", "", "", "", "", "", "", ""]]))
    assert r.status_code == 200 and r.json()["created"] == 2, r.text
    r = upload_timelog(c, h, timelog([date(2027, 2, 3)], [("SAN1001", "Karthik Reddy", "DESIGN", "Beta Ledger", "", 1),
                                                          ("SAN1005", "Arjun Das", "Design", "Other", "", 1)]))
    assert r.status_code == 200, r.text
    feb = {t["emp_code"]: t["sow_id"] for t in lines(c, h, "2027-02") if t["job_code"].lower() == "design"}
    assert feb == {"SAN1001": sows["SOW-NORT-2026-0002"], "SAN1005": sows["SOW-VODA-2026-0005"]}


# 4. client name variants map to accounts; new variants are added in Admin
def test_client_aliases_listed_and_resolve(c, setup):
    h = login(c, "pmohead")
    vf = account_id(c, h, "Vodafone UK")
    al = c.get("/api/client-aliases", headers=h).json()
    assert {a["alias"] for a in al if a["account_id"] == vf} >= {"Vodafone", "Vodafone Group", "Vodafone VOIS"}
    assert all(a["account"] == "Vodafone UK" for a in al if a["account_id"] == vf)
    # 'Vodafone VOIS' on the line and 'Vodafone' in the map are both the Vodafone UK account
    arjun = next(t for t in lines(c, h, "2027-01") if t["emp_code"] == "SAN1005" and t["job_code"] == "development")
    assert arjun["client_name"] == "Vodafone VOIS" and arjun["sow_number"] == "SOW-VODA-2026-0004"


def test_new_alias_then_upload_resolves(c, setup):
    h = login(c, "pmohead")
    vf = account_id(c, h, "Vodafone UK")
    row = ["HLD", "Alpha Portal", "VF Shared Services", "SOW-VODA-2026-0004", "", "", "", "", "", "", ""]
    r = upload_map(c, h, xlsx(MAP_HEAD, [row]))
    assert r.json()["created"] == 0 and "VF Shared Services" in r.json()["skipped"][0]["reason"]
    r = c.post("/api/client-aliases", headers=h, json={"alias": "VF Shared Services", "account_id": vf})
    assert r.status_code == 200, r.text
    r = upload_map(c, h, xlsx(MAP_HEAD, [row]))
    assert r.json()["created"] == 1, r.text


def test_alias_rules(c, setup):
    pmo, fin = login(c, "pmohead"), login(c, "cfo")
    vf, nb = account_id(c, pmo, "Vodafone UK"), account_id(c, pmo, "Northbridge Bank")
    # the same variant (any case or spacing) cannot point at two accounts
    assert c.post("/api/client-aliases", headers=pmo, json={"alias": "vodafone  group", "account_id": nb}).status_code == 409
    assert c.post("/api/client-aliases", headers=pmo, json={"alias": "", "account_id": vf}).status_code == 422
    assert c.post("/api/client-aliases", headers=pmo, json={"alias": "Nobody", "account_id": 99999}).status_code == 422
    assert c.post("/api/client-aliases", headers=fin, json={"alias": "VF Finance", "account_id": vf}).status_code == 403
    r = c.post("/api/client-aliases", headers=pmo, json={"alias": "Temp Variant", "account_id": vf})
    assert c.delete(f"/api/client-aliases/{r.json()['id']}", headers=fin).status_code == 403
    assert c.delete(f"/api/client-aliases/{r.json()['id']}", headers=pmo).status_code == 200
    assert "Temp Variant" not in {a["alias"] for a in c.get("/api/client-aliases", headers=pmo).json()}
    # account names in Zoho CRM stay read-only: the alias is Project 360 data only
    assert any(a["name"] == "Vodafone UK" for a in c.get("/api/crm/accounts", headers=pmo).json())


# 5. after an upload, unmapped timesheet lines are listed with person, job, project and days
def test_unmapped_lines_listed_after_upload(c, setup):
    jan = [u for u in setup["unmapped"] if u["from"] >= "2027-01-01" and u["to"] <= "2027-01-31"]
    got = sorted((u["staff_name"], u["job_code"], u["project_description"], u["days"]) for u in jan)
    assert got == [("Arjun Das", "NEW-999", "Delta", 3), ("Rahul Verma", "Development", "Unknown Project", 1.5)]
    assert setup["mapped_lines"] >= 9  # 3 days x 3 lines that now match


def test_unmapped_endpoint_by_month(c, setup):
    h = login(c, "pmohead")
    r = c.get("/api/job-codes/unmapped?month=2027-01", headers=h)
    assert r.status_code == 200
    got = sorted((u["staff_name"], u["emp_code"], u["job_code"], u["project_description"], u["client_name"], u["days"]) for u in r.json())
    assert got == [("Arjun Das", "SAN1005", "NEW-999", "Delta", "Vodafone UK", 3),
                   ("Rahul Verma", "SAN1003", "Development", "Unknown Project", "Vodafone UK", 1.5)]
    assert c.get("/api/job-codes/unmapped?month=2027-01", headers=login(c, "cfo")).status_code == 200
    assert c.get("/api/job-codes/unmapped?month=2027-01", headers=login(c, "sales")).status_code == 403


def test_signed_off_month_lines_are_held_not_mapped(c, setup):
    """A map upload never moves a line onto a SOW in a month that is signed off in reconciliation."""
    from app.db import SessionLocal
    from app.models import Reconciliation, Timesheet
    h = login(c, "pmohead")
    vf = account_id(c, h, "Vodafone UK")
    with SessionLocal() as db:
        db.add(Reconciliation(account_id=vf, month="2030-03", status="Approved", reviews=[], snapshot={}))
        db.add(Timesheet(staff_name="Rahul Verma", emp_code="SAN1003", work_date=date(2030, 3, 1), hours=8, job_code="HOLD-1",
                         source="timelog_upload", external_id="test-hold-1"))
        db.commit()
    r = upload_map(c, h, xlsx(MAP_HEAD, [["HOLD-1", "", "", "SOW-VODA-2026-0005", "", "", "", "", "", "", ""]]))
    assert r.status_code == 200, r.text
    assert r.json()["held_lines"] == 1
    line = next(t for t in c.get("/api/timesheets?month=2030-03", headers=h).json() if t["job_code"] == "HOLD-1")
    assert line["sow_id"] is None
    with SessionLocal() as db:  # leave nothing signed off behind for the other test modules
        db.query(Reconciliation).filter(Reconciliation.month == "2030-03").delete()
        db.query(Timesheet).filter(Timesheet.external_id == "test-hold-1").delete()
        db.commit()


# ---------------------------------------------------------------- review fixes
def _ts_line(db, emp, name, job, project, client, day, ext):
    from app.models import Timesheet
    db.add(Timesheet(staff_name=name, emp_code=emp, work_date=day, hours=8, job_code=job, project_description=project,
                     client_name=client, source="timelog_upload", external_id=ext))


def test_unscoped_row_never_matches_another_accounts_lines(c, setup):
    """An 'HLD' row on a Vodafone SOW must not take Northbridge Bank's 'HLD' lines."""
    h = login(c, "pmohead")
    sows = sow_ids(c, h)
    r = upload_map(c, h, xlsx(MAP_HEAD, [["ZHLD", "", "", "SOW-VODA-2026-0004", "", "", "", "", "", "", ""]]))
    assert r.json()["created"] == 1, r.text
    alpha = next(m for m in c.get("/api/job-codes", headers=h).json() if m["job_code"] == "ZHLD")
    assert alpha["account"] == "Vodafone UK" and alpha["client_name"] is None  # the SOW's account, no client scope
    r = upload_timelog(c, h, timelog([date(2027, 2, 10)], [("SAN1001", "Karthik Reddy", "ZHLD", "Zeta", "Northbridge Bank", 1),
                                                           ("SAN1003", "Rahul Verma", "zhld", "Zeta", "Vodafone Group", 1),
                                                           ("SAN1005", "Arjun Das", "ZHLD", "Zeta", "", 1)]))
    assert r.status_code == 200, r.text
    got = {t["emp_code"]: t["sow_id"] for t in lines(c, h, "2027-02") if t["job_code"].upper() == "ZHLD"}
    assert got == {"SAN1001": None, "SAN1003": sows["SOW-VODA-2026-0004"], "SAN1005": sows["SOW-VODA-2026-0004"]}


def test_equally_specific_rows_are_ambiguous(c, setup):
    h = login(c, "pmohead")
    # project-only and client-only rows for the same job are equally specific: neither wins
    r = upload_map(c, h, xlsx(MAP_HEAD, [["AMB-1", "Kappa", "", "SOW-VODA-2026-0004", "", "", "", "", "", "", ""],
                                         ["AMB-1", "", "Vodafone UK", "SOW-VODA-2026-0005", "", "", "", "", "", "", ""]]))
    assert r.json()["created"] == 2, r.text
    r = upload_timelog(c, h, timelog([date(2027, 2, 11)], [("SAN1003", "Rahul Verma", "AMB-1", "Kappa", "Vodafone UK", 1)]))
    assert r.status_code == 200, r.text
    line = next(t for t in lines(c, h, "2027-02") if t["job_code"] == "AMB-1")
    assert line["sow_id"] is None
    u = next(u for u in c.get("/api/job-codes/unmapped?month=2027-02", headers=h).json() if u["job_code"] == "AMB-1")
    assert u["reason"].startswith("ambiguous:") and "AMB-1 | Kappa" in u["reason"] and "AMB-1 | Vodafone UK" in u["reason"]
    nomatch = next(u for u in c.get("/api/job-codes/unmapped?month=2027-01", headers=h).json() if u["job_code"] == "NEW-999")
    assert nomatch["reason"] == "no mapping"


def test_crud_rejects_a_code_that_normalises_to_an_existing_one(c, setup):
    h = login(c, "pmohead")
    sows = sow_ids(c, h)
    r = c.post("/api/job-codes", headers=h, json={"job_code": "AB-1", "sow_id": sows["SOW-VODA-2026-0004"]})
    assert r.status_code == 200, r.text
    r2_ = c.post("/api/job-codes", headers=h, json={"job_code": "ab - 1", "sow_id": sows["SOW-VODA-2026-0005"]})
    assert r2_.status_code == 409 and "AB-1" in r2_.json()["detail"]
    other = c.post("/api/job-codes", headers=h, json={"job_code": "AB-2", "sow_id": sows["SOW-VODA-2026-0004"]}).json()
    assert c.put(f"/api/job-codes/{other['id']}", headers=h, json={"job_code": "ab-1"}).status_code == 409


def test_crud_scoped_generic_jobs(c, setup):
    h = login(c, "pmohead")
    sows = sow_ids(c, h)
    nb = account_id(c, h, "Northbridge Bank")
    a = c.post("/api/job-codes", headers=h, json={"job_name": "Review", "project_name": "Gamma", "sow_id": sows["SOW-VODA-2026-0004"]})
    b = c.post("/api/job-codes", headers=h, json={"job_name": "Review", "project_name": "Delta", "sow_id": sows["SOW-VODA-2026-0005"]})
    assert a.status_code == 200 and b.status_code == 200, (a.text, b.text)
    assert (a.json()["job_name"], a.json()["job_code"]) == ("Review", "Review | Gamma")
    # the same scope again is refused, not a server error
    assert c.post("/api/job-codes", headers=h, json={"job_name": "review", "project_name": "gamma",
                                                     "sow_id": sows["SOW-VODA-2026-0004"]}).status_code == 409
    # a client that is not the SOW's account is refused
    assert c.post("/api/job-codes", headers=h, json={"job_name": "Review", "account_id": nb,
                                                     "sow_id": sows["SOW-VODA-2026-0004"]}).status_code == 422
    r = c.put(f"/api/job-codes/{a.json()['id']}", headers=h, json={"job_name": "Review", "project_name": "Omega",
                                                                    "sow_id": sows["SOW-VODA-2026-0004"]})
    assert r.status_code == 200 and r.json()["job_code"] == "Review | Omega", r.text
    r = upload_timelog(c, h, timelog([date(2027, 2, 12)], [("SAN1003", "Rahul Verma", "Review", "Delta", "", 1),
                                                           ("SAN1005", "Arjun Das", "Review", "Omega", "", 1)]))
    got = {t["emp_code"]: t["sow_id"] for t in lines(c, h, "2027-02") if t["job_code"] == "Review"}
    assert got == {"SAN1003": sows["SOW-VODA-2026-0005"], "SAN1005": sows["SOW-VODA-2026-0004"]}


def test_alias_cannot_be_another_accounts_name(c, setup):
    h = login(c, "pmohead")
    vf = account_id(c, h, "Vodafone UK")
    r = c.post("/api/client-aliases", headers=h, json={"alias": "northbridge  bank", "account_id": vf})
    assert r.status_code == 409 and "Northbridge Bank" in r.json()["detail"]
    # an alias written directly in the database still never overrides an account's own name
    from app.db import SessionLocal
    from app.models import ClientAlias
    from app.services.job_code_map import Matcher
    with SessionLocal() as db:
        db.add(ClientAlias(alias="Helios Energy", account_id=vf))
        db.flush()
        assert Matcher(db).account_for("helios energy") == account_id(c, h, "Helios Energy")
        db.rollback()


def test_invoiced_month_lines_are_held(c, setup):
    from app.db import SessionLocal
    from app.models import Invoice, Sow, Timesheet
    h = login(c, "pmohead")
    sid = sow_ids(c, h)["SOW-VODA-2026-0005"]
    with SessionLocal() as db:
        cols = Invoice.__table__.columns
        inv = Invoice(sow_id=sid, project_id=db.get(Sow, sid).project_id, period="2030-04", kind="Monthly", status="Draft")
        for col in cols:  # fill any other required column with a harmless value
            if not col.nullable and col.default is None and not col.primary_key and getattr(inv, col.name) is None:
                setattr(inv, col.name, 0 if str(col.type) in ("FLOAT", "INTEGER") else "T")
        db.add(inv)
        _ts_line(db, "SAN1003", "Rahul Verma", "HOLD-2", "P", "Vodafone UK", date(2030, 4, 1), "test-hold-2")
        db.commit()
        inv_id = inv.id
    r = upload_map(c, h, xlsx(MAP_HEAD, [["HOLD-2", "", "", "SOW-VODA-2026-0005", "", "", "", "", "", "", ""]]))
    assert r.json()["held_lines"] == 1, r.text
    with SessionLocal() as db:
        assert db.query(Timesheet).filter(Timesheet.external_id == "test-hold-2").one().sow_id is None
        db.query(Timesheet).filter(Timesheet.external_id == "test-hold-2").delete()
        db.query(Invoice).filter(Invoice.id == inv_id).delete()
        db.commit()


def test_pack_keeps_generic_items_apart(c, setup):
    """Two generic work items on one SOW with no work item code and the same rate stay separate in the pack."""
    h = login(c, "pmohead")
    sid = sow_ids(c, h)["SOW-VODA-2026-0005"]
    r = upload_map(c, h, xlsx(MAP_HEAD, [["Support", "Iota", "", "SOW-VODA-2026-0005", "", "", "", "", "", "", 300],
                                         ["Support", "Lambda", "", "SOW-VODA-2026-0005", "", "", "", "", "", "", 300]]))
    assert r.json()["created"] == 2, r.text
    upload_timelog(c, h, timelog([date(2027, 2, 15)], [("SAN1003", "Rahul Verma", "Support", "Iota", "", 1),
                                                       ("SAN1005", "Arjun Das", "Support", "Lambda", "", 1)]))
    pack = c.get(f"/api/sows/{sid}/timesheet-pack?month=2027-02", headers=h).json()
    codes = {s["Project Code"] for s in pack["summary"] if "Support" in str(s["Project Code"])}
    assert len(codes) == 2


def test_long_job_names(c, setup):
    h = login(c, "pmohead")
    long80 = "L" * 95
    r = upload_map(c, h, xlsx(MAP_HEAD, [[long80, "", "", "SOW-VODA-2026-0005", "", "", "", "", "", "", ""],
                                         ["X" * 121, "", "", "SOW-VODA-2026-0005", "", "", "", "", "", "", ""]]))
    assert r.json()["created"] == 1 and "120" in r.json()["skipped"][0]["reason"], r.text
    m = next(m for m in c.get("/api/job-codes", headers=h).json() if m["job_name"] == long80)
    assert len(m["job_code"]) <= 80
