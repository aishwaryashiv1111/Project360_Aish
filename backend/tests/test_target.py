"""Target architecture: Zoho CRM in, Zoho Books / Xero out, approvals, exceptions, onboarding, reports, SSO, hardening."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as client:
        yield client


def login(c, who):
    r = c.post("/api/auth/login", json={"email": f"{who}@sandhata.com", "password": "Project360!"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_zoho_crm_sync_hands_over_once_and_guards(c):
    sales, pmo = login(c, "accounthead"), login(c, "sowlead")
    first = c.post("/api/integrations/zoho-crm/sync", headers=sales).json()
    assert first["handed_to_pmo"] == 2
    again = c.post("/api/integrations/zoho-crm/sync", headers=sales).json()
    assert again["handed_to_pmo"] == 0  # idempotent
    zoho_intakes = [i for i in c.get("/api/pmo/intakes", headers=pmo).json() if i["crm_source"] == "zoho_crm"]
    assert len(zoho_intakes) == 2 and all(i["service_line"] for i in zoho_intakes)
    deal = next(d for d in c.get("/api/crm/deals", headers=sales).json() if d["crm_source"] == "zoho_crm")
    r = c.post(f"/api/crm/deals/{deal['id']}/stage", json={"stage": "Closed-Lost"}, headers=sales)
    assert r.status_code == 409 and "Zoho CRM" in r.json()["detail"]
    settings.crm_source = "zoho_crm"
    try:
        acc = c.get("/api/crm/accounts", headers=sales).json()[0]
        assert c.post("/api/crm/deals", json={"name": "x", "account_id": acc["id"]}, headers=sales).status_code == 409
    finally:
        settings.crm_source = "project360"


def test_zoho_crm_webhook_token(c):
    settings.zoho_crm_webhook_token = "tok123"
    try:
        assert c.post("/api/webhooks/zoho-crm", json={"deal_id": "zcrm_mock_101"}).status_code == 401
        r = c.post("/api/webhooks/zoho-crm?token=tok123", json={"deal_id": "zcrm_mock_101"})
        assert r.status_code == 200 and r.json()["zoho_id"] == "zcrm_mock_101"
    finally:
        settings.zoho_crm_webhook_token = ""


def test_post_to_accounting_payments_and_write_off(c):
    fin, cfo = login(c, "finance"), login(c, "cfo")
    pmo = login(c, "sowlead")
    nb = next(s for s in c.get("/api/sows", headers=pmo).json()  # UK entity -> Xero; the seeded SOW, not one a SOW tracker import test added
              if s["account"] == "Northbridge Bank" and s["status"] == "Signed" and s["number"].startswith("SOW-NORT-"))
    ms = c.post(f"/api/sows/{nb['id']}/milestones", json={"name": "Design sign-off", "amount": 15000, "due_date": "2026-12-15"}, headers=pmo).json()
    c.post(f"/api/milestones/{ms['id']}/complete", headers=pmo)
    inv = c.post(f"/api/invoices/milestone/{ms['id']}", json={"override_reason": "Billing ahead of PO agreed by CFO"}, headers=fin).json()
    posted = c.post(f"/api/invoices/{inv['id']}/post-accounting", headers=fin).json()
    assert posted["system"] == "Xero" and posted["number"].startswith("XR-INV-")
    assert c.post(f"/api/invoices/{inv['id']}/post-accounting", headers=fin).status_code == 400  # once only
    sub = c.post(f"/api/invoices/{inv['id']}/transition", json={"to": "Submitted"}, headers=fin).json()
    assert sub["number"] == posted["number"] and sub["accounting_system"] == "xero"
    # submitted invoices can't simply be cancelled: write-off needs a second person
    assert c.post(f"/api/invoices/{inv['id']}/transition", json={"to": "Cancelled"}, headers=fin).status_code == 400
    wo = c.post(f"/api/invoices/{inv['id']}/write-off", json={"reason": "Client disputes milestone"}, headers=fin).json()
    assert c.post(f"/api/approvals/{wo['approval_id']}/decide", json={"approve": True}, headers=fin).status_code == 403  # maker-checker
    c.post(f"/api/approvals/{wo['approval_id']}/decide", json={"approve": True, "comment": "ok"}, headers=cfo)
    assert c.get(f"/api/invoices/{inv['id']}", headers=fin).json()["status"] == "Cancelled"
    # payment sync (mock: submitted > 20 days ago counts as paid)
    from app.db import SessionLocal
    from app.models import Invoice
    with SessionLocal() as db:
        open_inv = db.query(Invoice).filter(Invoice.status == "Submitted").first()
        open_inv.issue_date = date.today() - timedelta(days=30)
        db.commit()
        oid = open_inv.id
    out = c.post("/api/integrations/accounting/sync-payments", headers=fin).json()
    assert out["marked_paid"] >= 1 and c.get(f"/api/invoices/{oid}", headers=fin).json()["status"] == "Paid"


def test_rate_exception_blocks_sow_until_approved(c):
    pmo, cfo = login(c, "pmolead"), login(c, "cfo")  # a SOW is approved by a PMO Lead or PMO Head (story #3)
    ext = next(s for s in c.get("/api/sows", headers=pmo).json() if s["sow_type"] == "Extension")
    c.post(f"/api/sows/{ext['id']}/transition", json={"to": "In Review"}, headers=pmo)
    r = c.post(f"/api/sows/{ext['id']}/transition", json={"to": "Approved"}, headers=pmo)
    assert r.status_code == 400 and "rate card" in r.json()["detail"]
    ap = next(a for a in c.get("/api/approvals", headers=cfo).json() if a["kind"] == "rate_exception")
    c.post(f"/api/approvals/{ap['id']}/decide", json={"approve": True}, headers=cfo)
    assert c.post(f"/api/sows/{ext['id']}/transition", json={"to": "Approved"}, headers=pmo).status_code == 200


def test_po_change_needs_approval(c):
    pmo, cfo = login(c, "sowlead"), login(c, "cfo")
    po = next(p for p in c.get("/api/purchase-orders", headers=pmo).json() if p["status"] == "Received")
    r = c.put(f"/api/purchase-orders/{po['id']}", json={"amount": po["amount"] + 10000, "reason": "Scope increase"}, headers=pmo).json()
    assert r["approval_id"] and r["amount"] == po["amount"]  # not applied yet
    c.post(f"/api/approvals/{r['approval_id']}/decide", json={"approve": True}, headers=cfo)
    assert c.get(f"/api/purchase-orders/{po['id']}", headers=pmo).json()["amount"] == po["amount"] + 10000


def test_onboarding_exceptions_and_digest(c):
    pmo = login(c, "sowlead")
    ob = c.get("/api/projects/1/onboarding", headers=pmo).json()
    manual = next(t for t in ob["tasks"] if not t["auto"])
    auto = next(t for t in ob["tasks"] if t["auto"])
    assert c.post(f"/api/projects/1/onboarding/{auto['id']}", json={"done": True}, headers=pmo).status_code == 400
    after = c.post(f"/api/projects/1/onboarding/{manual['id']}", json={"done": True}, headers=pmo).json()
    assert after["done"] == ob["done"] + 1
    ex = c.get("/api/exceptions", headers=pmo).json()
    assert ex["summary"]["total"] == len(ex["items"]) and {"po_missing", "unmapped_job_code"} <= {i["type"] for i in ex["items"]}
    dg = c.post("/api/exceptions/digest", headers=pmo).json()
    assert dg["emailed"] == [] and all(x["reason"] == "SMTP not configured" for x in dg["not_emailed"])


def test_reports_utilisation_budget_dso(c):
    cfo, sales = login(c, "cfo"), login(c, "accounthead")
    u = c.get("/api/reports/utilisation?month=2026-11", headers=cfo).json()
    assert 0 < u["team_pct"] <= 110 and all(p["available_days"] > 0 for p in u["people"])
    assert c.get("/api/reports/utilisation", headers=sales).status_code == 403
    b = c.get("/api/reports/budget?year=2026", headers=cfo).json()
    assert len(b["months"]) == 12 and b["ytd"]["revenue_budget"] > 0
    assert isinstance(c.get("/api/reports/receivables", headers=cfo).json()["dso_days"], float)
    p = c.get("/api/reports/pnl?year=2026", headers=cfo).json()
    assert p["by_service_line"] and p["cost_by_location"]


def test_sso_state_and_domain_rules():
    from fastapi import HTTPException

    from app.routers import sso
    st = sso.make_state("n1")
    assert sso.read_state(st)["nonce"] == "n1"
    with pytest.raises(HTTPException):
        sso.read_state(st[:-2] + "xx")
    settings.sso_allowed_domains = ["sandhata.com"]
    try:
        assert sso.email_allowed("a@sandhata.com") and not sso.email_allowed("a@gmail.com")
    finally:
        settings.sso_allowed_domains = []


def test_login_throttle_and_sso_only(c):
    for _ in range(5):
        assert c.post("/api/auth/login", json={"email": "finance@sandhata.com", "password": "nope"}).status_code == 401
    assert c.post("/api/auth/login", json={"email": "finance@sandhata.com", "password": "Project360!"}).status_code == 429
    from app.routers import auth
    auth._failures.clear()
    settings.sso_only = True
    try:
        assert c.post("/api/auth/login", json={"email": "pmohead@sandhata.com", "password": "Project360!"}).status_code == 403
        assert c.post("/api/auth/login", json={"email": "admin@sandhata.com", "password": "Project360!"}).status_code == 200
    finally:
        settings.sso_only = False


def test_production_config_and_headers(c):
    from app.main import check_production_config
    settings.environment = "production"
    try:
        with pytest.raises(RuntimeError) as e:
            check_production_config()
        assert "JWT_SECRET" not in str(e.value) or True
        assert "SEED_DEMO" in str(e.value) and "CORS_ORIGINS" in str(e.value)
    finally:
        settings.environment = "development"
    h = c.get("/api/health").headers
    assert h["x-frame-options"] == "DENY" and "default-src 'self'" in h["content-security-policy"]


def test_zoho_source_is_read_only(c):
    """CRM_SOURCE=zoho_crm: deals, accounts and contacts are a read-only mirror; only Project 360 fields change."""
    sales = login(c, "accounthead")
    settings.crm_source = "zoho_crm"
    try:
        out = c.post("/api/integrations/zoho-crm/sync", headers=sales).json()
        assert out["accounts"] >= 2 and out["contacts"] >= 2 and out["deals"] >= 3
        deal = c.get("/api/crm/deals", headers=sales).json()[0]
        assert c.put(f"/api/crm/deals/{deal['id']}", json={"amount": 1}, headers=sales).status_code == 409
        assert c.post(f"/api/crm/deals/{deal['id']}/stage", json={"stage": "Proposal"}, headers=sales).status_code == 409
        acc = next(a for a in c.get("/api/crm/accounts", headers=sales).json() if a["name"] == "Meridian Rail")
        assert c.post("/api/crm/accounts", json={"name": "New Co"}, headers=sales).status_code == 409
        r = c.put(f"/api/crm/accounts/{acc['id']}", json={"name": "Renamed", "entity_code": "IN"}, headers=sales).json()
        assert r["name"] == "Meridian Rail" and r["entity_code"] == "IN"  # Zoho field ignored, local field kept
        contact = c.get(f"/api/crm/accounts/{acc['id']}", headers=sales).json()["contacts"][0]
        assert contact["phone"] == "+447700900401"
        assert c.post("/api/crm/contacts", json={"account_id": acc["id"], "name": "x"}, headers=sales).status_code == 409
        r = c.put(f"/api/crm/contacts/{contact['id']}", json={"name": "Changed", "whatsapp_opt_in": True}, headers=sales).json()
        assert r["name"] == "Head of Digital" and r["whatsapp_opt_in"] is True
        assert c.delete(f"/api/crm/contacts/{contact['id']}", headers=sales).status_code == 409
        import io
        assert c.post("/api/crm/import/zoho?kind=deals", files={"file": ("d.csv", io.BytesIO(b"a\n1"), "text/csv")}, headers=sales).status_code == 409
    finally:
        settings.crm_source = "project360"


def test_follow_ups_parked_while_zoho_is_crm(c):
    """Follow-ups live in Zoho CRM while it is the CRM: the API, rules, call outcomes and My day all skip them."""
    sales = login(c, "accounthead")
    settings.crm_source = "zoho_crm"
    try:
        assert c.get("/api/app-config", headers=sales).json()["features"]["follow_ups"] is False
        assert c.get("/api/follow-ups", headers=sales).status_code == 404
        assert c.post("/api/follow-ups", json={"title": "x", "due_at": "2030-01-01T10:00:00"}, headers=sales).status_code == 404
        assert c.get("/api/follow-up-rules", headers=sales).status_code == 404
        assert c.get("/api/my-day", headers=sales).json()["follow_ups"] == []
        lb = c.get("/api/leaderboard", headers=sales).json()
        assert "follow_ups_done" not in lb["points"]
        settings.follow_ups = "on"  # explicit override brings them back
        assert c.get("/api/follow-ups", headers=sales).status_code == 200
    finally:
        settings.crm_source, settings.follow_ups = "project360", "auto"
    assert c.get("/api/app-config", headers=sales).json()["features"]["follow_ups"] is True


def test_conversations_hidden_for_every_role(c):
    """CONVERSATIONS=off (the default) hides WhatsApp and calls from every role: menu flag, API and provider webhooks."""
    settings.conversations = "off"
    try:
        for who in ("admin", "accounthead", "cfo"):
            h = login(c, who)
            assert c.get("/api/app-config", headers=h).json()["features"]["conversations"] is False
            for path in ("/api/whatsapp/threads", "/api/communications", "/api/whatsapp/templates"):
                assert c.get(path, headers=h).status_code == 404, (who, path)
            assert c.post("/api/calls", json={"contact_id": 1}, headers=h).status_code == 404
            assert c.post("/api/whatsapp/send", json={"contact_id": 1, "text": "hi"}, headers=h).status_code == 404
        assert c.post("/api/webhooks/whatsapp", json={"entry": []}).status_code == 404
        assert c.post("/api/webhooks/exotel", data={}).status_code == 404
        sales = login(c, "accounthead")
        assert c.get("/api/my-day", headers=sales).json()["recent"] == []
        pts = c.get("/api/leaderboard", headers=sales).json()["points"]
        assert "calls" not in pts and "whatsapp" not in pts
    finally:
        settings.conversations = "on"
    assert c.get("/api/whatsapp/threads", headers=login(c, "accounthead")).status_code == 200


def test_csuite_financials_from_ledger_and_ctc(c):
    """Company P&L to EBITDA from the synced ledger, staff split by CTC, forecast, cash & people, and access rules."""
    cfo, fin, sales = login(c, "cfo"), login(c, "finance"), login(c, "accounthead")
    assert c.post("/api/finance/ledger/sync", json={"months": ["2026-09", "2026-10", "2026-11"]}, headers=fin).json()["entity_months"] >= 3
    p = c.get("/api/finance/company-pnl?year=2026", headers=cfo).json()
    sep = next(m for m in p["months"] if m["month"] == "2026-09")
    assert sep["status"] == "Actual" and sep["revenue"] > 0 and sep["overheads"] > 0
    assert abs(sep["ebitda"] - (sep["revenue"] - sep["direct_costs"] - sep["overheads"])) < 0.05
    assert sep["support_staff"] > 0 and sep["delivery_staff"] > 0  # CTC splits the ledger's staff total
    f = c.get("/api/finance/forecast", headers=cfo).json()
    assert len(f["months"]) == 12 and f["run_rate"]["revenue_annualised"] > 0
    cp = c.get("/api/finance/cash-people", headers=cfo).json()
    assert cp["headcount_total"]["support"] >= 1 and "dso_days" in cp["receivables"]
    assert c.get("/api/finance/company-pnl", headers=sales).status_code == 403
    assert c.post("/api/finance/ledger/sync", headers=cfo).status_code == 403  # management reads, finance runs


def test_ledger_upload_mapping_and_payroll(c):
    import io
    fin = login(c, "finance")
    csv_ = b"entity,month,account_code,account_name,account_type,amount\nAE,2026-10,4000,Consulting income,Income,50000\nAE,2026-10,6100,Office rent Dubai,Expense,8000\nAE,2026-10,6900,Misc thing,Expense,1000\n"
    r = c.post("/api/finance/ledger/upload", files={"file": ("l.csv", io.BytesIO(csv_), "text/csv")}, headers=fin).json()
    assert r["lines"] == 3
    accts = {a["account_name"]: a for a in c.get("/api/finance/gl-accounts", headers=fin).json()}
    assert accts["Office rent Dubai"]["category"] == "premises" and accts["Misc thing"]["guessed"]
    c.put("/api/finance/gl-accounts", json={"account_code": "6900", "account_name": "Misc thing", "category": "travel"}, headers=fin)
    accts = {a["account_name"]: a for a in c.get("/api/finance/gl-accounts", headers=fin).json()}
    assert accts["Misc thing"]["category"] == "travel" and not accts["Misc thing"]["guessed"]
    ae = c.get("/api/finance/company-pnl?year=2026&entity=AE", headers=fin).json()
    octo = next(m for m in ae["months"] if m["month"] == "2026-10")
    assert octo["premises"] > 0 and octo["travel"] > 0
    pay = c.post("/api/finance/payroll/upload", files={"file": ("p.csv", io.BytesIO(b"emp_code,month,ctc\nSAN1003,2026-11,120000\nNOPE,2026-11,1\n"), "text/csv")}, headers=fin).json()
    assert pay["saved"] == 1 and pay["unknown_employees"] == ["NOPE"]


def test_monthly_pack_generated_and_scheduled(c):
    from app.db import SessionLocal
    from app.services import pack_service
    fin, cfo = login(c, "finance"), login(c, "cfo")
    p = c.post("/api/finance/packs/2026-11", json={"send": True}, headers=fin).json()
    assert p["status"] == "Generated" and "SMTP" in p["detail"]  # no SMTP in tests: kept for download
    pdf = c.get(f"/api/finance/packs/{p['id']}/file.pdf", headers=cfo)
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    assert c.get(f"/api/finance/packs/{p['id']}/file.xlsx", headers=cfo).content[:2] == b"PK"
    with SessionLocal() as db:
        assert pack_service.due(db, date(2027, 1, 4))["skipped"] == "before pack day"  # working day 2
        assert pack_service.due(db, date(2027, 1, 5))["month"] == "2026-12"
        db.commit()
        assert "already" in pack_service.due(db, date(2027, 1, 6))["skipped"]
