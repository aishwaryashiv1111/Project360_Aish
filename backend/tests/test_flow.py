"""End-to-end business flow: deal -> Closed-Won -> PMO intake -> SOW -> PO -> timesheets -> reconciliation -> invoice -> P&L."""
import io
import os
import tempfile

os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.mkdtemp()}/test.db")
os.environ["SEED_DEMO"] = "true"
os.environ["JWT_SECRET"] = "test-secret-key-that-is-long-enough-123"

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as client:
        yield client


def login(c, who):
    r = c.post("/api/auth/login", json={"email": f"{who}@sandhata.com", "password": "Project360!"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_auth_and_roles(c):
    assert c.get("/api/crm/deals").status_code == 401
    assert c.post("/api/auth/login", json={"email": "admin@sandhata.com", "password": "wrong"}).status_code == 401
    mgmt = login(c, "cfo")
    assert c.get("/api/reports/pnl", headers=mgmt).status_code == 200
    assert c.post("/api/crm/accounts", json={"name": "X"}, headers=mgmt).status_code == 403


def test_full_lead_to_cash(c):
    sales, pmo, fin = login(c, "accounthead"), login(c, "sowlead"), login(c, "finance")
    head = c.get("/api/auth/me", headers=sales).json()

    acc = c.post("/api/crm/accounts", json={"name": "Test Telco", "entity_code": "IN", "account_head_id": head["id"]}, headers=sales).json()
    deal = c.post("/api/crm/deals", json={"name": "Test deal", "account_id": acc["id"], "amount": 100000, "currency": "INR"}, headers=sales).json()
    assert deal["account_head_id"] == head["id"]

    # Closed-Won creates exactly one intake + project (BR-02), idempotent
    r = c.post(f"/api/crm/deals/{deal['id']}/stage", json={"stage": "Closed-Won"}, headers=sales)
    assert r.status_code == 200 and r.json()["intake_status"] == "New"
    project_id = r.json()["project_id"]
    intakes = [i for i in c.get("/api/pmo/intakes", headers=pmo).json() if i["deal_id"] == deal["id"]]
    assert len(intakes) == 1
    assert c.post(f"/api/pmo/intakes/{intakes[0]['id']}/accept", json={}, headers=pmo).status_code == 200

    # SOW from template with merge fields
    tpl = next(t for t in c.get("/api/sow-templates", headers=pmo).json() if t["name"] == "Sandhata Standard SOW")
    sow = c.post("/api/sows", json={"project_id": project_id, "template_id": tpl["id"], "title": "Test SOW", "value": 100000,
                                    "start_date": "2026-11-01", "end_date": "2027-01-31"}, headers=pmo).json()
    assert "Test Telco" in sow["sections"][0]["body"] and "{{" not in sow["sections"][0]["body"]

    emp = c.post("/api/employees", json={"emp_code": "T001", "name": "Test Person", "location": "India", "cost_rate_day": 2000,
                                         "cost_currency": "INR"}, headers=pmo).json()
    fl = c.post(f"/api/sows/{sow['id']}/forecast", json={"role": "Engineer", "employee_id": emp["id"], "bill_rate_day": 5000,
                                                          "cost_rate_day": 2000, "mandays": {"2026-11": 20}}, headers=pmo).json()
    fc = c.get(f"/api/sows/{sow['id']}/forecast", headers=pmo).json()
    assert fc["revenue"] == 100000 and fc["cost"] == 40000 and fc["margin_pct"] == 60

    # workflow rules (BR-03)
    assert c.post(f"/api/sows/{sow['id']}/transition", json={"to": "Signed"}, headers=pmo).status_code == 400
    for to in ["In Review", "Approved", "Sent to Client"]:
        assert c.post(f"/api/sows/{sow['id']}/transition", json={"to": to}, headers=pmo).status_code == 200
    assert c.post(f"/api/sows/{sow['id']}/transition", json={"to": "Signed", "fieldglass_sow_id": "FG-1"}, headers=pmo).status_code == 200
    assert c.put(f"/api/sows/{sow['id']}", json={"value": 1}, headers=pmo).status_code == 400  # locked

    # PO auto-raised on signature; chase then receive
    po = next(p for p in c.get("/api/purchase-orders", headers=pmo).json() if p["sow_id"] == sow["id"])
    assert po["status"] == "Requested"
    assert c.post(f"/api/purchase-orders/{po['id']}/chase", json={"channel": "Email", "notes": "chased", "next_follow_up": "2026-11-10"},
                  headers=pmo).json()["status"] == "Awaiting Client Approval"

    # roster + job code + CTR upload (wide format, one column per day)
    c.post("/api/roster", json={"account_id": acc["id"], "employee_id": emp["id"], "sow_id": sow["id"], "team": "Core"}, headers=pmo)
    c.post("/api/job-codes", json={"job_code": "TT-001", "sow_id": sow["id"], "team": "Core"}, headers=pmo)
    days = [f"2026-11-{d:02d}" for d in range(1, 31)]
    header = "Staff Name,Employee ID,Job Code,Project Description,Approving Manager," + ",".join(days)
    from datetime import date
    vals = ["8" if date.fromisoformat(d).weekday() < 5 else "" for d in days]
    csv_text = header + "\nTest Person,T001,TT-001,Test project,Mgr," + ",".join(vals) + "\n"
    r = c.post("/api/timesheets/upload-ctr", files={"file": ("ctr.csv", io.BytesIO(csv_text.encode()), "text/csv")}, headers=pmo)
    assert r.status_code == 200 and r.json()["created"] == 21

    rec = c.post("/api/reconciliations/build", json={"account_id": acc["id"], "month": "2026-11"}, headers=pmo).json()
    assert rec["snapshot"]["totals"]["actual_days"] == 21
    assert rec["snapshot"]["totals"]["invoiceable_value"] == 105000

    # invoice blocked until recon approved
    assert c.post("/api/invoices/monthly", json={"sow_id": sow["id"], "month": "2026-11"}, headers=fin).status_code == 400
    # review order enforced by title: PMO Lead cannot do the SOW-Lead step? (PMO Lead is allowed); SOW Lead cannot approve
    assert c.post(f"/api/reconciliations/{rec['id']}/review", json={}, headers=pmo).status_code == 200
    assert c.post(f"/api/reconciliations/{rec['id']}/review", json={}, headers=pmo).status_code == 403
    assert c.post(f"/api/reconciliations/{rec['id']}/review", json={}, headers=login(c, "pmolead")).status_code == 200
    assert c.post(f"/api/reconciliations/{rec['id']}/review", json={}, headers=login(c, "pmohead")).json()["status"] == "Approved"

    # no PO received yet -> blocked (BR-04); then over PO balance (BR-05)
    assert c.post("/api/invoices/monthly", json={"sow_id": sow["id"], "month": "2026-11"}, headers=fin).status_code == 400
    c.post(f"/api/purchase-orders/{po['id']}/receive", json={"po_number": "ARIBA-1", "amount": 100000}, headers=pmo)
    r = c.post("/api/invoices/monthly", json={"sow_id": sow["id"], "month": "2026-11"}, headers=fin)
    assert r.status_code == 400 and "exceeds remaining PO" in r.json()["detail"]
    c.put(f"/api/purchase-orders/{po['id']}", json={"amount": 150000}, headers=fin)
    inv = c.post("/api/invoices/monthly", json={"sow_id": sow["id"], "month": "2026-11"}, headers=fin).json()
    assert inv["subtotal"] == 105000 and inv["tax_rate"] == 18 and inv["total"] == 123900

    # client flow: Fieldglass milestone -> GRN -> Ariba submit (number assigned) -> paid
    assert c.post(f"/api/invoices/{inv['id']}/transition", json={"to": "Milestone Submitted"}, headers=fin).status_code == 400
    c.post(f"/api/invoices/{inv['id']}/transition", json={"to": "Milestone Submitted", "fieldglass_ref": "FG-MS-1"}, headers=fin)
    c.post(f"/api/invoices/{inv['id']}/transition", json={"to": "GRN Approved"}, headers=fin)
    sub = c.post(f"/api/invoices/{inv['id']}/transition", json={"to": "Submitted", "ariba_ref": "AR-1"}, headers=fin).json()
    assert sub["number"].startswith("SIN-") and sub["due_date"]

    pnl = c.get("/api/reports/pnl", headers=fin).json()
    row = next(p for p in pnl["projects"] if p["project_id"] == project_id)
    assert row["revenue"] == pytest.approx(105000 * 0.0094, rel=1e-3)  # INR -> GBP
    assert row["cost"] == pytest.approx(21 * 2000 * 0.0094, rel=1e-3)


def test_milestone_invoice_once(c):
    fin, pmo = login(c, "finance"), login(c, "pmohead")
    billable = c.get("/api/invoices/billable?month=2026-11", headers=fin).json()
    ms = billable["milestones"][0]
    # Northbridge PO not received: finance may override with a reason
    assert c.post(f"/api/invoices/milestone/{ms['id']}", json={}, headers=fin).status_code == 400
    r = c.post(f"/api/invoices/milestone/{ms['id']}", json={"override_reason": "CFO approved billing ahead of PO"}, headers=fin)
    assert r.status_code == 200
    assert c.post(f"/api/invoices/milestone/{ms['id']}", json={"override_reason": "again"}, headers=fin).status_code == 400  # BR-07


def test_zoho_mock_sync_and_analytics_push(c):
    pmo, fin = login(c, "sowlead"), login(c, "finance")
    r = c.post("/api/timesheets/sync", json={"month": "2026-11", "source": "zoho_analytics"}, headers=pmo)
    assert r.status_code == 200 and r.json()["mode"] == "mock"
    r = c.post("/api/integrations/zoho-analytics/push", json={"year": 2026}, headers=fin)
    assert r.status_code == 200 and r.json()["tables"]["pnl"] >= 1


def test_zoho_crm_import(c):
    sales = login(c, "accounthead")
    csv_text = ("Record Id,Deal Name,Account Name,Stage,Amount,Closing Date,Currency\n"
                "z1,Imported deal,Imported Co,Negotiation/Review,\"12,000\",2026-12-31,GBP\n"
                "z2,Old win,Imported Co,Closed Won,5000,2025-01-10,GBP\n")
    r = c.post("/api/crm/import/zoho?kind=deals", files={"file": ("deals.csv", io.BytesIO(csv_text.encode()), "text/csv")}, headers=sales)
    assert r.status_code == 200 and r.json()["created"] == 2
    deals = {d["name"]: d for d in c.get("/api/crm/deals", headers=sales).json()}
    assert deals["Imported deal"]["stage"] == "Negotiation" and deals["Imported deal"]["amount"] == 12000
    assert deals["Old win"]["stage"] == "Closed-Won" and deals["Old win"]["intake_status"] is None  # historic: no handoff


def test_account_lookup_and_duplicates(c):
    sales = login(c, "accounthead")
    # near-duplicates of the seeded "Vodafone UK" are suggested
    names = [a["name"] for a in c.get("/api/crm/accounts/similar?name=Vodafone UK Ltd", headers=sales).json()]
    assert "Vodafone UK" in names
    assert "Vodafone UK" in [a["name"] for a in c.get("/api/crm/accounts/similar?name=vodafone", headers=sales).json()]
    assert c.get("/api/crm/accounts/similar?name=Zephyr Logistics", headers=sales).json() == []
    # exact duplicate (ignoring case and legal suffix) is blocked unless confirmed
    r = c.post("/api/crm/accounts", json={"name": "vodafone uk limited"}, headers=sales)
    assert r.status_code == 409 and "Vodafone UK" in r.json()["detail"]
    assert c.post("/api/crm/accounts", json={"name": "Vodafone UK Ltd", "force": True}, headers=sales).status_code == 200
    # a brand-new client is created with the creating Account Head as owner
    me = c.get("/api/auth/me", headers=sales).json()
    acc = c.post("/api/crm/accounts", json={"name": "Zephyr Logistics", "entity_code": "UK"}, headers=sales).json()
    assert acc["account_head_id"] == me["id"]
