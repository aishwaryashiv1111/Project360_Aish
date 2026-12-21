"""The three client/finance templates: Release Domain client timesheet pack, VF SOW tracker and the invoice register."""
import io

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.main import app
from app.services.client_outputs import render_number


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as client:
        yield client


def login(c, who):
    r = c.post("/api/auth/login", json={"email": f"{who}@sandhata.com", "password": "Project360!"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _sow(c, h, title):
    return next(s for s in c.get("/api/sows", headers=h).json() if s["title"].startswith(title))


def test_invoice_number_formats():
    from datetime import date
    end = date(2026, 11, 30)
    assert render_number("{prefix}{yyyy}{mm}{dd}{seq:2}", "VF", end, 1, 1) == "VF2026113001"
    assert render_number("{prefix}{dd}{mm}{yy}{seq:2}", "Adexo", end, 3, 1) == "Adexo30112603"
    assert render_number("{prefix}{dd}{mm}{yyyy}{seq:2}", "MSG", end, 1, 1) == "MSG3011202601"
    assert render_number("{prefix}{run:5}", "RBS", end, 1, 3573) == "RBS03573"
    assert render_number("{prefix}{yyyy}{mm}{dd}{seq:2}", "AVIVA", date(2026, 10, 31), 4, 1) == "AVIVA2026103104"


def test_release_domain_pack_matches_the_nov26_template(c):
    pmo = login(c, "sowlead")
    rd = _sow(c, pmo, "Release Domain")
    pack = c.get(f"/api/sows/{rd['id']}/timesheet-pack?month=2026-11", headers=pmo).json()
    assert pack["total_days"] == 63 and pack["timesheet_value"] == 28800
    assert pack["milestone_value"] == 28500 and pack["invoice_value"] == 28500 and pack["capped"] is True
    codes = {r["Project Code"]: (r["Effort in Days"], r["Rate"], r["Budget Group"]) for r in pack["summary"]}
    assert codes == {"RLS-1101": (20, 450, "Release and Deployment"), "RLS-1102": (20, 450, "Release and Deployment"),
                     "RLS-1103": (20, 450, "Test Management"), "RLS-1201": (3, 600, "Release and Deployment")}
    assert {r["PO"] for r in pack["detail"]} == {"9900000101"}

    r = c.get(f"/api/exports/timesheet-pack.xlsx?sow_id={rd['id']}&month=2026-11", headers=pmo)
    assert r.status_code == 200
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames == ["Budget Summary", "Summary", "Detailed timesheet"]
    dt = wb["Detailed timesheet"]
    assert [x.value for x in dt[1]] == ["Supplier", "Name ", "Project Code / Defect ID / PBI ", "Budget Group",
                                        "Project /Defect /PBI Description", "Additional Comments ", "Effort in Days", "Rate", "Value",
                                        "Project Manager / Lead", "WBS", "CC", "AUC", "Status", "PO"]
    assert dt["I2"].value == "=G2*H2" and dt["F7"].value == "Milestone payable" and dt["I7"].value == 28500
    sm = wb["Summary"]
    assert [x.value for x in sm[1]][:8] == ["Supplier", "Budget Group", "Project Code / Defect ID / PBI ",
                                            "Project /Defect /PBI Description", "Additional Comments ", "Effort in Days", "Rate", "Value"]
    bs = wb["Budget Summary"]
    assert [bs["A3"].value, bs["B3"].value, bs["C3"].value] == ["Budget Group", "Days", "Sandhata Value"]
    labels = [bs.cell(row=i, column=1).value for i in range(4, 12)]
    assert "Total (as per timesheets)" in labels and "Milestone Value" in labels and "Invoice Value" in labels
    iv = 4 + labels.index("Invoice Value")
    assert bs.cell(row=iv, column=3).value.startswith("=MIN(")


def test_capped_monthly_invoice_and_client_number(c):
    pmo, fin = login(c, "sowlead"), login(c, "finance")
    rd = _sow(c, pmo, "Release Domain")
    acc_id = rd["account_id"]
    recs = [r for r in c.get("/api/reconciliations", headers=pmo).json() if r["account_id"] == acc_id and r["month"] == "2026-11"]
    rec = recs[0] if recs else None
    if not rec or rec["status"] != "Approved":
        rec = c.post("/api/reconciliations/build", json={"account_id": acc_id, "month": "2026-11"}, headers=pmo).json()
        for who in ("sowlead", "pmolead", "pmohead"):
            body = {"comment": "Infra support job code is not billable"} if who == "pmohead" else {}
            assert c.post(f"/api/reconciliations/{rec['id']}/review", json=body, headers=login(c, who)).status_code == 200
    r = c.post("/api/invoices/monthly", json={"sow_id": rd["id"], "month": "2026-11"}, headers=fin)
    assert r.status_code == 200, r.text
    inv = r.json()
    assert inv["subtotal"] == 28500 and inv["tax"] == 5700 and inv["bill_to_name"] == "Vodafone Ltd"
    assert inv["lines"][0]["breakdown"] and inv["period_from"] == "2026-11-01" and inv["period_to"] == "2026-11-30"
    assert inv["client_reference"] == "9900000101"
    # the same month cannot be billed twice through the milestone
    assert c.post("/api/invoices/monthly", json={"sow_id": rd["id"], "month": "2026-11"}, headers=fin).status_code == 400
    # The Release Domain SOW's procurement route is Fieldglass: milestone and GRN come before the invoice is submitted (#31)
    for step, body in [("Milestone Submitted", {"fieldglass_ref": "FG-MS-DEMO-202611"}), ("GRN Approved", {})]:
        assert c.post(f"/api/invoices/{inv['id']}/transition", json={"to": step, **body}, headers=fin).status_code == 200
    # ... and Vodafone's invoice portal is Ariba (account procurement system), so its reference is needed (#31)
    sub = c.post(f"/api/invoices/{inv['id']}/transition", json={"to": "Submitted", "portal_ref": "ARIBA-INV-DEMO2-202611"}, headers=fin).json()
    assert sub["number"] == "VF2026113001"


def test_invoice_register_layout_and_vat_by_bill_to(c):
    fin = login(c, "finance")
    rows = c.get("/api/reports/invoice-register", headers=fin).json()
    vpc = next(r for r in rows if r["Company Name"].startswith("Vodafone Procurement"))
    assert vpc["Invoice Number"] == "VPC2026113001" and vpc["VAT"] == 0 and vpc["BU ID"] == "BU901"
    assert vpc["Inv From"] == "2026-11-01" and vpc["Inv To"] == "2026-11-30" and vpc["PO Number"] == "9900000102"
    vf = next(r for r in rows if r["Invoice Number"] == "VF2026113001")
    assert vf["Net Invoice Amount"] == 28500 and vf["VAT"] == 5700 and vf["Days/Hrs"] == 63
    r = c.get("/api/exports/invoice-register.xlsx", headers=fin)
    ws = load_workbook(io.BytesIO(r.content)).active
    assert [x.value for x in ws[1]][:15] == ["BU ID", "Invoice Number", "Company Name", "Invoice Date", "Inv From", "Inv To", "Rate",
                                             "Days/Hrs", "Net Invoice Amount", "VAT", "Gross Invoice Amount", "Paid Amount", "Paid Date",
                                             "Comments", "PO Number"]
    assert ws["K2"].value == "=I2+J2"
    assert c.get("/api/reports/invoice-register", headers=login(c, "sowlead")).status_code == 403  # finance only


def test_sow_tracker_columns_and_derived_values(c):
    pmo = login(c, "sowlead")
    rd = _sow(c, pmo, "Release Domain")
    rows = c.get(f"/api/reports/sow-tracker?account_id={rd['account_id']}", headers=pmo).json()
    row = next(r for r in rows if r["sow_id"] == rd["id"])
    assert row["SOW"] == "VF-UK" and row["FY"] == "FY 26/27" and row["Type"] == "T&M"
    assert row["Client PO"] == "9900000101" and row["Intermediary PO"] == "N/A" and row["SOW status"] == "Closed"
    assert row["Portal Approval"] == "2026-09-17" and "Received PO 9900000101" in row["Status Update"]
    grp = next(r for r in rows if r["Client Ref"] == "DEMO-CPR-0001")
    assert grp["Portal Raised"] == "N/A" and grp["Type"] == "Fixed" and grp["SOW"] == "VF-GROUP"
    # manual columns stay editable on a signed SOW
    r = c.put(f"/api/sows/{rd['id']}/tracker", json={"client_manager": "JF", "tracker_status": "Open"}, headers=pmo)
    assert r.status_code == 200
    assert c.put(f"/api/sows/{rd['id']}/tracker", json={"tracker_status": "Maybe"}, headers=pmo).status_code == 422
    assert c.post(f"/api/sows/{rd['id']}/status-notes", json={"text": "Dec timesheets sent to AP", "on": "2026-12-05"},
                  headers=pmo).status_code == 200
    x = c.get(f"/api/exports/sow-tracker.xlsx?account_id={rd['account_id']}", headers=pmo)
    ws = load_workbook(io.BytesIO(x.content)).active
    assert [h.value for h in ws[1]] == ["SOW", "FY", "Sandhata\nRef", "FF number / RICOH Ref / \nBid ID", "SOW Description", "Type",
                                        "Vodafone Manager", "VF PO\nSPOC", "Sandhata SPOC", "SOW Value\n(GBP)", "SOW Value\n(Euro / INR)",
                                        "Start \nDate", "End Date", "Sent to Vodafone", "FF\nRaised\nDate", "FF\nReview\nDate",
                                        "FF\nAccept \nDate", "FF\nApproval \nDate", "Vodafone PO", "RICOH PO", "SOW status", "Status Update"]
    c.put(f"/api/sows/{rd['id']}/tracker", json={"client_manager": "XC", "tracker_status": ""}, headers=pmo)


def test_timesheet_upload_accepts_excel(c):
    """Release 1: the PMO uploads the Zoho People export as it is, in Excel."""
    from datetime import date as d_

    from openpyxl import Workbook
    pmo = login(c, "sowlead")
    wb = Workbook()
    ws = wb.active
    ws.append(["Staff Name", "Employee ID", "Job Code", "Project Description", "Approving Manager", "Date", "Hours"])
    for day in (2, 3, 4):
        ws.append(["Excel Person", "XL001", "XL-001", "Excel upload test", "Mgr", d_(2026, 11, day), 8.0])
    buf = io.BytesIO()
    wb.save(buf)
    r = c.post("/api/timesheets/upload-ctr", headers=pmo,
               files={"file": ("timesheets.xlsx", io.BytesIO(buf.getvalue()),
                               "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    assert r.status_code == 200, r.text
    assert r.json()["rows"] == 3
    bad = c.post("/api/timesheets/upload-ctr", headers=pmo, files={"file": ("broken.xlsx", io.BytesIO(b"PK-not-really"), "application/octet-stream")})
    assert bad.status_code == 422
