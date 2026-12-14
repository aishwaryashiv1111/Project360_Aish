"""E12-S04: import the client SOW tracker (SOWs and POs) for an account.

All workbooks here are synthetic: same layout as the client's tracker (header row not on row 1, headers with
newlines and trailing spaces), made-up refs, names, values and PO numbers on the demo accounts.
"""
import io
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from app.main import app

HEADERS = ["SOW", "FY", "Sandhata\nRef", "FF number / RICOH Ref ", "SOW Description", "Type", "Vodafone Manager", "VF PO\nSPOC",
           "Sandhata SPOC", "SOW Value\n(GBP)", "SOW Value\n(Euro / INR)", "Start \nDate", "End Date", "Sent to Vodafone",
           "FF\nRaised\nDate", "FF\nReview\nDate", "FF\nAccept \nDate", "FF\nApproval \nDate", "Vodafone PO", "RICOH PO", "SOW status",
           "Status Update"]
KEYS = ["SOW", "FY", "Ref", "Client Ref", "Description", "Type", "Manager", "PO SPOC", "Sandhata SPOC", "GBP", "Other", "Start", "End",
        "Sent", "FF Raised", "FF Review", "FF Accept", "FF Approval", "Client PO", "Intermediary PO", "SOW status", "Status Update"]


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as client:
        yield client


def login(c, who):
    r = c.post("/api/auth/login", json={"email": f"{who}@sandhata.com", "password": "Project360!"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def account_id(c, h, name="Vodafone UK"):
    return next(a["id"] for a in c.get("/api/crm/accounts", headers=h).json() if a["name"] == name)


def workbook(rows: list[dict], header_row: int = 3) -> bytes:
    """The tracker layout: a title above the header row, then one row per SOW."""
    wb = Workbook()
    ws = wb.active
    ws.title = "VF-SOW Tracker"
    ws.cell(row=1, column=1, value="SOW tracker (test copy)")
    for j, h in enumerate(HEADERS, 1):
        ws.cell(row=header_row, column=j, value=h)
    for i, r in enumerate(rows, header_row + 1):
        for j, k in enumerate(KEYS, 1):
            ws.cell(row=i, column=j, value=r.get(k))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def upload(c, h, data: bytes, acc: int, **params):
    q = "&".join([f"account_id={acc}"] + [f"{k}={v}" for k, v in params.items()])
    return c.post(f"/api/imports/sow-tracker?{q}", headers=h,
                  files={"file": ("tracker.xlsx", data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})


def sow_by_number(c, h, number):
    s = next((s for s in c.get("/api/sows", headers=h).json() if s["number"] == number), None)
    return c.get(f"/api/sows/{s['id']}", headers=h).json() if s else None


NEW_FIXED = {"SOW": "VF-TEST", "FY": "FY 26/27", "Ref": "TST-IMP-001", "Client Ref": "FG-TEST-0001", "Description": "Imported test SOW one",
             "Type": "Fixed", "Manager": "XM", "PO SPOC": "YS", "Sandhata SPOC": "Anil", "GBP": 12345.678, "Start": datetime(2026, 5, 1),
             "End": datetime(2027, 1, 31), "Sent": datetime(2026, 4, 20), "FF Raised": datetime(2026, 4, 21),
             "FF Review": datetime(2026, 4, 22), "FF Accept": datetime(2026, 4, 23), "FF Approval": datetime(2026, 4, 24),
             "Client PO": 7700000001, "Intermediary PO": "N/A", "SOW status": "Closed", "Status Update": "05th Dec - Test note one"}
NEW_TM_EUR = {"SOW": "VF-TEST2", "FY": "FY 26/27", "Ref": "TST-IMP-002", "Client Ref": "N/A", "Description": "Imported test SOW two",
              "Type": "T&M", "Manager": "QM", "PO SPOC": "QS", "Sandhata SPOC": "Nobody Known", "GBP": 850, "Other": 1000,
              "Start": datetime(2026, 6, 1), "End": datetime(2027, 6, 30), "Sent": "N/A", "FF Raised": "N/A", "FF Review": "N/A",
              "FF Accept": "N/A", "FF Approval": "N/A", "Client PO": "N/A", "Intermediary PO": 9900000002, "SOW status": "Open"}


# ---- criterion 1: upload reports read, created, updated and skipped with row number and reason
def test_upload_reports_read_created_updated_skipped(c):
    pmo = login(c, "pmolead")
    acc = account_id(c, pmo)
    rows = [dict(NEW_FIXED, Ref="TST-IMP-010", **{"Client PO": None}),
            {"Description": "No ref on this row", "Type": "T&M"},
            {"Ref": "SOW-NORT-2026-0002", "Description": "Belongs to another account"},
            dict(NEW_FIXED, Ref="TST-IMP-010", **{"Client PO": None})]  # repeated ref
    r = upload(c, pmo, workbook(rows), acc)
    assert r.status_code == 200, r.text
    rep = r.json()
    assert rep["rows"] == 4 and rep["created"] == 1 and rep["updated"] == 0 and len(rep["skipped"]) == 3
    by_row = {s["row"]: s["reason"] for s in rep["skipped"]}
    assert set(by_row) == {5, 6, 7}  # header on row 3, data from row 4
    assert "Sandhata Ref" in by_row[5]
    assert "Northbridge Bank" in by_row[6]
    assert "row 4" in by_row[7]
    assert sow_by_number(c, pmo, "SOW-NORT-2026-0002")["title"] != "Belongs to another account"


def test_upload_rejects_a_file_without_the_tracker_columns(c):
    pmo = login(c, "pmolead")
    wb = Workbook()
    wb.active.append(["Name", "Date"])
    wb.active.append(["x", "y"])
    buf = io.BytesIO()
    wb.save(buf)
    r = upload(c, pmo, buf.getvalue(), account_id(c, pmo))
    assert r.status_code == 422 and "Sandhata Ref" in r.json()["detail"]


# ---- criterion 2: create a SOW with every tracker field
def test_new_sow_gets_every_tracker_field(c):
    pmo = login(c, "pmolead")
    acc = account_id(c, pmo)
    rep = upload(c, pmo, workbook([NEW_FIXED, NEW_TM_EUR]), acc).json()
    assert rep["created"] == 2 and not rep["skipped"]
    s = sow_by_number(c, pmo, "TST-IMP-001")
    assert s["account_id"] == acc and s["title"] == "Imported test SOW one" and s["billing_model"] == "Fixed Price"
    assert s["value"] == 12345.68 and s["currency"] == "GBP"
    assert (s["start_date"], s["end_date"], s["sent_on"]) == ("2026-05-01", "2027-01-31", "2026-04-20")
    assert (s["portal_raised_on"], s["portal_reviewed_on"], s["portal_accepted_on"], s["portal_approved_on"]) == \
           ("2026-04-21", "2026-04-22", "2026-04-23", "2026-04-24")
    assert s["fy"] == "FY 26/27" and s["fy_label"] is None  # matches the dates: no override stored
    assert (s["client_division"], s["client_ref"], s["client_manager"], s["client_po_contact"]) == ("VF-TEST", "FG-TEST-0001", "XM", "YS")
    assert s["spoc_name"] == "Anil Kumar"
    assert s["procurement_route"] == "Fieldglass" and s["status"] == "Signed"
    assert any(n["text"] == "Test note one" and n["on"].endswith("-12-05") for n in s["status_notes"])

    t = sow_by_number(c, pmo, "TST-IMP-002")
    assert t["billing_model"] == "Time & Material" and t["value"] == 1000 and t["currency"] == "EUR"  # 850 GBP = 1000 EUR at 0.85
    assert t["fy_label"] == "FY 26/27" and t["tracker_status"] == "Open" and t["client_ref"] is None
    assert t["spoc_id"] is None and t["status"] == "Signed"
    notes = [n for n in rep["notes"] if n["ref"] == "TST-IMP-002"]
    assert any("Nobody Known" in n["note"] for n in notes)


# ---- criterion 3: Vodafone PO and RICOH PO create received POs with their issuer
def test_po_numbers_create_received_pos_with_issuer(c):
    pmo = login(c, "pmolead")
    s = sow_by_number(c, pmo, "TST-IMP-001")
    t = sow_by_number(c, pmo, "TST-IMP-002")
    vf = [p for p in s["purchase_orders"] if p["po_number"] == "7700000001"]
    assert len(vf) == 1 and vf[0]["issued_by"] == "Vodafone" and vf[0]["status"] == "Received" and vf[0]["amount"] == 12345.68
    ricoh = [p for p in t["purchase_orders"] if p["po_number"] == "9900000002"]
    assert len(ricoh) == 1 and ricoh[0]["issued_by"] == "RICOH" and ricoh[0]["status"] == "Received"
    assert ricoh[0]["currency"] == "EUR"
    assert t["procurement_route"] == "Intermediary"


def test_po_on_an_existing_sow_fills_the_open_po_request(c):
    """A signed SOW with no PO number gets a PO request (as on signature); the tracker's PO number later completes it."""
    pmo = login(c, "pmolead")
    acc = account_id(c, pmo)
    rep = upload(c, pmo, workbook([dict(NEW_FIXED, Ref="TST-IMP-003", **{"Client PO": None, "SOW status": None})]), acc).json()
    s = sow_by_number(c, pmo, "TST-IMP-003")
    assert s["status"] == "Signed"
    pos = s["purchase_orders"]
    assert len(pos) == 1 and pos[0]["status"] == "Requested" and pos[0]["po_number"] is None
    assert pos[0]["requested_on"] == "2026-04-24" and pos[0]["amount"] == 12345.68  # FF approval date, SOW value
    assert any("PO request" in n["note"] for n in rep["notes"])
    upload(c, pmo, workbook([dict(NEW_FIXED, Ref="TST-IMP-003", **{"Client PO": "7700000003", "SOW status": None})]), acc)
    pos = sow_by_number(c, pmo, "TST-IMP-003")["purchase_orders"]
    assert len(pos) == 1 and pos[0]["po_number"] == "7700000003" and pos[0]["status"] == "Received"
    assert pos[0]["issued_by"] == "Vodafone"


# ---- criterion 4: uploading again updates in place, never duplicates
def test_uploading_again_updates_in_place(c):
    pmo = login(c, "pmolead")
    acc = account_id(c, pmo)
    before_sows = len(c.get("/api/sows", headers=pmo).json())
    before_pos = len(c.get("/api/purchase-orders", headers=pmo).json())
    rep = upload(c, pmo, workbook([NEW_FIXED, NEW_TM_EUR]), acc).json()
    assert rep["created"] == 0 and rep["updated"] == 0 and rep["unchanged"] == 2 and not rep["skipped"]
    changed = dict(NEW_FIXED, Manager="ZM", **{"Status Update": "05th Dec - Test note one\n06th Dec - Test note two"})
    rep = upload(c, pmo, workbook([changed, NEW_TM_EUR]), acc).json()
    assert rep["created"] == 0 and rep["updated"] == 1 and rep["unchanged"] == 1
    assert len(c.get("/api/sows", headers=pmo).json()) == before_sows
    assert len(c.get("/api/purchase-orders", headers=pmo).json()) == before_pos
    s = sow_by_number(c, pmo, "TST-IMP-001")
    assert s["client_manager"] == "ZM"
    assert [n["text"] for n in s["status_notes"]].count("Test note one") == 1
    assert [n["text"] for n in s["status_notes"]].count("Test note two") == 1


def test_signed_sow_contract_fields_are_not_changed(c):
    """Signed SOWs are locked (BR-03): the tracker updates the paperwork fields and reports the rest."""
    pmo = login(c, "pmolead")
    acc = account_id(c, pmo)
    rep = upload(c, pmo, workbook([dict(NEW_FIXED, GBP=99999, Description="Renamed", Manager="ZM")]), acc).json()
    s = sow_by_number(c, pmo, "TST-IMP-001")
    assert s["value"] == 12345.68 and s["title"] == "Imported test SOW one"
    assert any("Signed" in n["note"] and n["ref"] == "TST-IMP-001" for n in rep["notes"])


def test_new_sow_project_choice(c):
    pmo = login(c, "pmolead")
    nb = account_id(c, pmo, "Northbridge Bank")
    vf_project = next(p for p in c.get("/api/projects", headers=pmo).json() if p["account_id"] == account_id(c, pmo))
    r = upload(c, pmo, workbook([dict(NEW_FIXED, Ref="TST-IMP-020", **{"Client PO": None})]), nb, project_id=vf_project["id"])
    assert r.status_code == 422 and "account" in r.json()["detail"]
    nb_project = next(p for p in c.get("/api/projects", headers=pmo).json() if p["account_id"] == nb)
    rep = upload(c, pmo, workbook([dict(NEW_FIXED, Ref="TST-IMP-020", **{"Client PO": None})]), nb, project_id=nb_project["id"]).json()
    assert rep["created"] == 1
    assert sow_by_number(c, pmo, "TST-IMP-020")["project_id"] == nb_project["id"]


# ---- criterion 5: round trip - export, change, import, export shows the uploaded values
def _sheet_rows(content: bytes) -> tuple[list, list[list]]:
    ws = load_workbook(io.BytesIO(content)).active
    grid = [[c.value for c in r] for r in ws.iter_rows()]
    return grid[0], grid[1:]


def _plain(v):
    return v.date() if isinstance(v, datetime) else v


def test_round_trip_export_edit_import_export(c):
    pmo = login(c, "pmolead")
    acc = account_id(c, pmo)
    x = c.get(f"/api/exports/sow-tracker.xlsx?account_id={acc}", headers=pmo)
    headers, rows = _sheet_rows(x.content)
    col = {h: i for i, h in enumerate(headers)}
    ref = col["Sandhata\nRef"]
    tre = next(r for r in rows if r[ref] == "SOW-VODA-2026-0004")
    original = sow_by_number(c, pmo, "SOW-VODA-2026-0004")
    tre[col["Vodafone Manager"]] = "RT"
    tre[col["VF PO\nSPOC"]] = "RS"
    tre[col["FF number / RICOH Ref / \nBid ID"]] = "FG-RT-1\nFG-RT-2"
    tre[col["Sent to Vodafone"]] = datetime(2026, 9, 10)
    tre[col["Status Update"]] = (tre[col["Status Update"]] or "") + "\n07th Dec - Round trip note"
    tre[col["Sandhata SPOC"]] = "Meera Iyer"
    new = next(r for r in rows if r[ref] == "TST-IMP-002")
    new[col["SOW Description"]] = "Imported test SOW two - renamed"  # signed: reported, not changed
    # write the edited sheet back and upload it
    wb = Workbook()
    ws = wb.active
    ws.append(headers)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    rep = upload(c, pmo, buf.getvalue(), acc).json()
    assert not rep["skipped"] and rep["created"] == 0 and rep["updated"] >= 1
    new[col["SOW Description"]] = "Imported test SOW two"
    again_h, again = _sheet_rows(c.get(f"/api/exports/sow-tracker.xlsx?account_id={acc}", headers=pmo).content)
    assert again_h == headers
    got = {r[ref]: r for r in again}
    for r in rows:
        exported = got[r[ref]]
        for i, h in enumerate(headers):
            if h == "Status Update":
                assert set((exported[i] or "").splitlines()) == set((r[i] or "").splitlines()), (r[ref], h)
            else:
                assert _plain(exported[i]) == _plain(r[i]), (r[ref], h, exported[i], r[i])
    # put the demo SOW back as it was for the other tests
    keep = ["client_manager", "client_po_contact", "client_ref", "sent_on", "spoc_id"]
    c.put(f"/api/sows/{original['id']}/tracker", json={k: original[k] for k in keep}, headers=pmo)


# ---- criterion 6: only PMO and finance can upload; each upload is audited
def test_only_pmo_and_finance_upload_and_each_upload_is_audited(c):
    pmo, fin = login(c, "sowlead"), login(c, "finance")
    acc = account_id(c, pmo)
    data = workbook([NEW_TM_EUR])
    for who in ("sales", "accounthead", "cfo"):
        assert upload(c, login(c, who), data, acc).status_code == 403, who
    assert upload(c, fin, data, acc).status_code == 200
    assert upload(c, pmo, data, acc).status_code == 200
    from app.db import SessionLocal
    from app.models import AuditLog
    with SessionLocal() as db:
        logs = [a for a in db.query(AuditLog).filter(AuditLog.entity == "SowTracker", AuditLog.action == "import").order_by(AuditLog.id)]
    assert len(logs) >= 2
    last = logs[-1]
    assert last.entity_id == acc and last.detail["file"] == "tracker.xlsx" and last.detail["rows"] == 1


# ---- review fixes
DRAFT = {"SOW": "VF-TEST", "Ref": "TST-IMP-040", "Description": "Draft test SOW", "Type": "T&M", "GBP": 5000,
         "Start": datetime(2027, 1, 1), "End": datetime(2027, 3, 31), "Sent": "N/A", "FF Raised": "N/A", "FF Review": "N/A",
         "FF Accept": "N/A", "FF Approval": "N/A", "Client PO": "N/A", "Intermediary PO": "N/A", "Manager": "DM"}


def test_contract_fields_update_on_a_draft_sow(c):
    pmo = login(c, "pmolead")
    acc = account_id(c, pmo)
    assert upload(c, pmo, workbook([DRAFT]), acc).json()["created"] == 1
    s = sow_by_number(c, pmo, "TST-IMP-040")
    assert s["status"] == "Draft" and s["purchase_orders"] == []
    rep = upload(c, pmo, workbook([dict(DRAFT, Description="Draft test SOW v2", Type="Fixed", GBP=6000.555,
                                        End=datetime(2027, 4, 30))]), acc).json()
    assert rep["updated"] == 1 and not rep["notes"]
    s = sow_by_number(c, pmo, "TST-IMP-040")
    assert (s["title"], s["billing_model"], s["value"], s["end_date"]) == ("Draft test SOW v2", "Fixed Price", 6000.56, "2027-04-30")


def test_a_failing_row_writes_nothing(c):
    """S1: End Date before Start Date on a Draft SOW skips the row and leaves every field as it was."""
    pmo = login(c, "pmolead")
    acc = account_id(c, pmo)
    before = sow_by_number(c, pmo, "TST-IMP-040")
    bad = dict(DRAFT, Description="Should not be saved", Manager="XX", Start=datetime(2027, 5, 1), End=datetime(2027, 2, 1),
               **{"Status Update": "01st Dec - should not be saved"})
    rep = upload(c, pmo, workbook([bad]), acc).json()
    assert rep["skipped"] == [{"row": 4, "ref": "TST-IMP-040", "reason": "End Date is before Start Date"}]
    after = sow_by_number(c, pmo, "TST-IMP-040")
    for k in ("title", "client_manager", "start_date", "end_date", "status_notes", "value"):
        assert after[k] == before[k], k


def test_bad_date_or_value_skips_the_row(c):
    pmo = login(c, "pmolead")
    acc = account_id(c, pmo)
    rep = upload(c, pmo, workbook([dict(DRAFT, Ref="TST-IMP-041", Start="someday"),
                                   dict(DRAFT, Ref="TST-IMP-042", GBP="lots")]), acc).json()
    assert rep["created"] == 0
    reasons = {x["row"]: x["reason"] for x in rep["skipped"]}
    assert "Start Date" in reasons[4] and "someday" in reasons[4]
    assert "SOW Value" in reasons[5]
    assert sow_by_number(c, pmo, "TST-IMP-041") is None and sow_by_number(c, pmo, "TST-IMP-042") is None


def test_status_update_lines_match_by_date_and_text(c):
    """S2: '5th Dec - x' and '5 Dec - x' are the note the export writes as '05th Dec - x': never added twice."""
    pmo = login(c, "pmolead")
    acc = account_id(c, pmo)
    row = dict(DRAFT, **{"Status Update": "5th Dec - Short date note\n6 Dec - Plain date note"})
    upload(c, pmo, workbook([row]), acc)
    rep = upload(c, pmo, workbook([row]), acc).json()
    assert rep["unchanged"] == 1
    texts = [n["text"] for n in sow_by_number(c, pmo, "TST-IMP-040")["status_notes"]]
    assert texts.count("Short date note") == 1 and texts.count("Plain date note") == 1


def test_inr_row_and_unknown_currency(c):
    pmo = login(c, "pmolead")
    acc = account_id(c, pmo)
    inr = dict(DRAFT, Ref="TST-IMP-050", GBP=940, Other=100000)  # 100000 INR at 0.0094 = 940 GBP
    odd = dict(DRAFT, Ref="TST-IMP-051", GBP=5, Other=1000, **{"Client PO": "7700000051"})  # no rate gives 5 GBP for 1000
    rep = upload(c, pmo, workbook([inr, odd]), acc).json()
    assert rep["created"] == 2
    s = sow_by_number(c, pmo, "TST-IMP-050")
    assert (s["value"], s["currency"]) == (100000, "INR")
    t = sow_by_number(c, pmo, "TST-IMP-051")
    assert (t["value"], t["currency"]) == (5, "GBP")  # S3: falls back to the GBP column, never a 0 value
    assert t["purchase_orders"][0]["amount"] == 5
    notes = [n["note"] for n in rep["notes"] if n["ref"] == "TST-IMP-051"]
    assert any("currency" in x.lower() for x in notes)
    assert any("amount assumed" in x for x in notes) and any("validity not set" in x for x in notes)
    again = upload(c, pmo, workbook([inr, odd]), acc).json()  # re-upload is quiet once the GBP value was used
    assert again["unchanged"] == 2 and again["notes"] == []


def test_po_number_on_another_sow_is_reported(c):
    pmo = login(c, "pmolead")
    acc = account_id(c, pmo)
    rep = upload(c, pmo, workbook([dict(DRAFT, Ref="TST-IMP-060", **{"Client PO": "7700000001"})]), acc).json()
    assert rep["created"] == 1
    assert any("7700000001" in n["note"] and "TST-IMP-001" in n["note"] for n in rep["notes"])
    assert not [p for p in sow_by_number(c, pmo, "TST-IMP-060")["purchase_orders"] if p["po_number"] == "7700000001"]


def test_a_changed_client_po_round_trips(c):
    """S4: a replacement PO number on the tracker is what the export shows next time."""
    pmo = login(c, "pmolead")
    acc = account_id(c, pmo)
    upload(c, pmo, workbook([dict(NEW_FIXED, Manager="ZM", **{"Client PO": "7700000099"})]), acc)
    rows = c.get(f"/api/reports/sow-tracker?account_id={acc}", headers=pmo).json()
    row = next(r for r in rows if r["Sandhata Ref"] == "TST-IMP-001")
    assert row["Client PO"] == "7700000099" and row["Intermediary PO"] == "N/A"
