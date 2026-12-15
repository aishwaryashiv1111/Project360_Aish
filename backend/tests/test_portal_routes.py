"""E09-S08 (#31): the SOW's procurement route (Fieldglass, Ariba, Oracle, Email) decides the invoice steps."""
import io

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.main import app

TAAS = "TaaS Support - FY27 Q3"  # demo VF-GROUP SOW: Signed, PO 9900000102 received, procurement route Ariba
NORTH = "Integration platform modernisation"  # demo Northbridge SOW: Signed, no PO, account procurement system Coupa


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as client:
        yield client


def login(c, who):
    r = c.post("/api/auth/login", json={"email": f"{who}@sandhata.com", "password": "Project360!"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def taas(c):
    pmo = login(c, "sowlead")
    sow = next(s for s in c.get("/api/sows", headers=pmo).json() if s["title"] == TAAS)
    yield sow
    c.put(f"/api/sows/{sow['id']}/tracker", json={"procurement_route": "Ariba"}, headers=pmo)  # leave the demo data as it was


@pytest.fixture(scope="module")
def north(c):
    pmo = login(c, "sowlead")
    sow = next(s for s in c.get("/api/sows", headers=pmo).json() if s["title"] == NORTH)
    yield sow
    c.put(f"/api/sows/{sow['id']}/tracker", json={"procurement_route": None}, headers=pmo)


def set_route(c, sow, route):
    r = c.put(f"/api/sows/{sow['id']}/tracker", json={"procurement_route": route}, headers=login(c, "sowlead"))
    assert r.status_code == 200, r.text


def draft_invoice(c, sow, name):
    pmo, fin = login(c, "pmohead"), login(c, "finance")
    ms = c.post(f"/api/sows/{sow['id']}/milestones", json={"name": name, "amount": 100, "due_date": "2026-11-30"}, headers=pmo).json()
    assert c.post(f"/api/milestones/{ms['id']}/complete", headers=pmo).status_code == 200
    body = {} if sow["title"] == TAAS else {"override_reason": "Test: PO on its way"}
    r = c.post(f"/api/invoices/milestone/{ms['id']}", json=body, headers=fin)
    assert r.status_code == 200, r.text
    return r.json()


def move(c, inv, to, **body):
    return c.post(f"/api/invoices/{inv['id']}/transition", json={"to": to, **body}, headers=login(c, "finance"))


def get(c, inv):
    return c.get(f"/api/invoices/{inv['id']}", headers=login(c, "finance")).json()


def posted(sub):  # Submitted still posts to Zoho Books / Xero (mock mode here)
    return sub["accounting_system"] in ("xero", "zoho_books") and sub["accounting_id"] and sub["accounting_status"]


# ---- criterion 1 and 3: the route decides the steps; a step that does not apply is refused
def test_fieldglass_route_goes_milestone_grn_then_submitted(c, taas):
    set_route(c, taas, "Fieldglass")
    inv = draft_invoice(c, taas, "Portal test - Fieldglass")
    d = get(c, inv)
    assert d["route"] == "Fieldglass"
    assert d["steps"] == ["Draft", "Milestone Submitted", "GRN Approved", "Submitted", "Paid"]
    assert d["allowed_transitions"] == ["Milestone Submitted", "Cancelled"]
    r = move(c, inv, "Submitted")
    assert r.status_code == 400 and "Fieldglass" in r.json()["detail"] and "Milestone Submitted" in r.json()["detail"]
    assert move(c, inv, "Milestone Submitted", fieldglass_ref="FG-MS-T1").status_code == 200
    assert get(c, inv)["allowed_transitions"] == ["GRN Approved", "Draft", "Cancelled"]
    assert move(c, inv, "GRN Approved").status_code == 200
    r = move(c, inv, "Submitted", portal_name="Ariba", portal_ref="ARIBA-T1")  # Vodafone style: Fieldglass milestone, Ariba invoice
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "Submitted" and r.json()["portal_name"] == "Ariba" and r.json()["portal_ref"] == "ARIBA-T1"
    assert r.json()["ariba_ref"] == "ARIBA-T1"  # still filled for existing screens and the invoice document
    assert posted(r.json())


def test_fieldglass_submit_with_legacy_ariba_ref(c, taas):
    set_route(c, taas, "Fieldglass")
    inv = draft_invoice(c, taas, "Portal test - Fieldglass legacy")
    move(c, inv, "Milestone Submitted", fieldglass_ref="FG-MS-T2")
    move(c, inv, "GRN Approved")
    r = move(c, inv, "Submitted", ariba_ref="ARIBA-T2")
    assert r.status_code == 200 and r.json()["portal_name"] == "Ariba" and r.json()["portal_ref"] == "ARIBA-T2"


@pytest.mark.parametrize("route", ["Ariba", "Oracle"])
def test_ariba_and_oracle_go_straight_to_submitted_with_reference(c, taas, route):
    set_route(c, taas, route)
    inv = draft_invoice(c, taas, f"Portal test - {route}")
    d = get(c, inv)
    assert d["route"] == route and d["steps"] == ["Draft", "Submitted", "Paid"]
    assert d["allowed_transitions"] == ["Submitted", "Cancelled"]
    r = move(c, inv, "Milestone Submitted", fieldglass_ref="FG-X")
    assert r.status_code == 400 and route in r.json()["detail"] and "Fieldglass" in r.json()["detail"]
    r = move(c, inv, "GRN Approved")
    assert r.status_code == 400 and route in r.json()["detail"]
    # criterion 2: the portal reference is needed
    r = move(c, inv, "Submitted")
    assert r.status_code == 400 and f"{route} invoice reference" in r.json()["detail"]
    r = move(c, inv, "Submitted", portal_ref=f"{route.upper()}-INV-77")
    assert r.status_code == 200, r.text
    assert r.json()["portal_name"] == route and r.json()["portal_ref"] == f"{route.upper()}-INV-77"
    assert posted(r.json())
    assert get(c, inv)["allowed_transitions"] == ["Paid"]


def test_portal_must_match_the_route(c, taas):
    set_route(c, taas, "Oracle")
    inv = draft_invoice(c, taas, "Portal test - wrong portal")
    r = move(c, inv, "Submitted", portal_name="Ariba", portal_ref="AR-9")
    assert r.status_code == 400 and "Oracle" in r.json()["detail"]


@pytest.mark.parametrize("route", ["Email", "Direct", "Intermediary"])
def test_email_goes_straight_to_submitted(c, taas, route):
    set_route(c, taas, route)
    inv = draft_invoice(c, taas, f"Portal test - {route}")
    d = get(c, inv)
    assert d["route"] == "Email" and d["steps"] == ["Draft", "Submitted", "Paid"]
    assert d["allowed_transitions"] == ["Submitted", "Cancelled"]
    r = move(c, inv, "Milestone Submitted", fieldglass_ref="FG-X")
    assert r.status_code == 400 and "Fieldglass" in r.json()["detail"]
    r = move(c, inv, "Submitted")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "Submitted" and r.json()["portal_name"] == "Email"
    assert posted(r.json())


# ---- criterion 3: invoices already in progress keep working
def test_invoice_in_progress_can_finish_after_route_change(c, taas):
    set_route(c, taas, "Fieldglass")
    inv = draft_invoice(c, taas, "Portal test - in progress")
    assert move(c, inv, "Milestone Submitted", fieldglass_ref="FG-MS-T3").status_code == 200
    set_route(c, taas, "Oracle")
    assert get(c, inv)["allowed_transitions"] == ["GRN Approved", "Draft", "Cancelled"]
    assert move(c, inv, "GRN Approved").status_code == 200
    assert move(c, inv, "Submitted").status_code == 400  # Oracle still needs its reference
    r = move(c, inv, "Submitted", portal_ref="ORA-T3")
    assert r.status_code == 200 and r.json()["portal_name"] == "Oracle"


# ---- criterion 2: portal name and reference in the invoice register
def test_register_shows_portal_name_and_reference(c, taas):
    set_route(c, taas, "Oracle")
    inv = draft_invoice(c, taas, "Portal test - register")
    num = move(c, inv, "Submitted", portal_ref="ORA-REG-1").json()["number"]
    fin = login(c, "finance")
    rows = c.get("/api/reports/invoice-register", headers=fin).json()
    row = next(r for r in rows if r["Invoice Number"] == num)
    assert row["Portal"] == "Oracle" and row["Portal Ref"] == "ORA-REG-1"
    seeded = next(r for r in rows if r["Comments"] and r["Invoice Number"] and r["Portal Ref"] and r["Portal Ref"].startswith("ARIBA-INV-"))
    assert seeded["Portal"] == "Ariba"  # demo Vodafone invoices submitted through Ariba before this story
    ws = load_workbook(io.BytesIO(c.get("/api/exports/invoice-register.xlsx", headers=fin).content)).active
    head = [x.value for x in ws[1]]
    assert head[:16] == ["BU ID", "Invoice Number", "Company Name", "Invoice Date", "Inv From", "Inv To", "Rate", "Days/Hrs",
                         "Net Invoice Amount", "VAT", "Gross Invoice Amount", "Paid Amount", "Paid Date", "Comments", "PO Number",
                         "Currency"]  # the Invoice_tracker template's columns, unchanged
    assert head[16:] == ["Portal", "Portal Ref"]
    xl = next(r for r in ws.iter_rows(min_row=2, values_only=True) if r[1] == num)
    assert xl[16:] == ("Oracle", "ORA-REG-1")


# ---- criterion 4: SOW tracker Fieldglass dates stay N/A unless the route is Fieldglass
def test_tracker_offers_oracle_and_email_and_keeps_fieldglass_dates(c, taas):
    pmo = login(c, "sowlead")
    assert c.put(f"/api/sows/{taas['id']}/tracker", json={"procurement_route": "Coupa"}, headers=pmo).status_code == 422
    for route in ("Oracle", "Email", "Ariba"):
        set_route(c, taas, route)
        row = next(r for r in c.get("/api/reports/sow-tracker", headers=pmo).json() if r["sow_id"] == taas["id"])
        assert row["Portal Raised"] == "N/A" and row["Portal Approval"] == "N/A"
    tre = next(r for r in c.get("/api/reports/sow-tracker", headers=pmo).json() if r["SOW Description"].startswith("Release Domain"))
    assert tre["Portal Raised"] == "2026-09-11" and tre["Portal Approval"] == "2026-09-17"


# ---- review of PR #37: the Vodafone flow is Fieldglass milestone, GRN, then the invoice uploaded to the account's portal
def to_grn(c, inv, ref):
    assert move(c, inv, "Milestone Submitted", fieldglass_ref=ref).status_code == 200
    assert move(c, inv, "GRN Approved").status_code == 200


def test_fieldglass_invoice_portal_defaults_to_the_accounts_ariba(c, taas):
    set_route(c, taas, "Fieldglass")  # Vodafone UK: 'SAP Fieldglass (SOW, GRN) + SAP Ariba (PO, invoice)'
    inv = draft_invoice(c, taas, "Portal test - Fieldglass default Ariba")
    assert get(c, inv)["default_portal"] == "Ariba"
    to_grn(c, inv, "FG-MS-T5")
    r = move(c, inv, "Submitted")
    assert r.status_code == 400 and "Ariba invoice reference required" in r.json()["detail"]
    r = move(c, inv, "Submitted", portal_ref="ARIBA-999")  # reference typed, portal left as the default
    assert r.status_code == 200, r.text
    sub = r.json()
    assert (sub["portal_name"], sub["portal_ref"], sub["ariba_ref"]) == ("Ariba", "ARIBA-999", "ARIBA-999")
    assert posted(sub)


def test_fieldglass_reference_without_a_portal_is_refused(c, north):
    set_route(c, north, "Fieldglass")  # Northbridge: Coupa, so no default invoice portal
    inv = draft_invoice(c, north, "Portal test - Fieldglass no default")
    assert get(c, inv)["default_portal"] is None
    to_grn(c, inv, "FG-MS-T6")
    r = move(c, inv, "Submitted", portal_ref="ARIBA-999")
    assert r.status_code == 400 and r.json()["detail"] == "Say which portal the invoice was uploaded to (Ariba or Oracle)"
    r = move(c, inv, "Submitted", portal_name="Oracle", portal_ref="ORA-T6")
    assert r.status_code == 200 and r.json()["portal_name"] == "Oracle" and r.json()["ariba_ref"] is None and posted(r.json())


def test_fieldglass_portal_is_never_fieldglass_by_default(c, north):
    set_route(c, north, "Fieldglass")
    inv = draft_invoice(c, north, "Portal test - Fieldglass no portal")
    to_grn(c, inv, "FG-MS-T7")
    r = move(c, inv, "Submitted")
    assert r.status_code == 200 and r.json()["portal_name"] is None and posted(r.json())
    inv = draft_invoice(c, north, "Portal test - Fieldglass chosen")
    to_grn(c, inv, "FG-MS-T8")
    r = move(c, inv, "Submitted", portal_name="Fieldglass", portal_ref="FG-INV-T8")  # only when picked
    assert r.status_code == 200 and (r.json()["portal_name"], r.json()["portal_ref"]) == ("Fieldglass", "FG-INV-T8")


def test_no_route_reference_without_a_portal_is_refused(c, north):
    set_route(c, north, None)
    inv = draft_invoice(c, north, "Portal test - no route")
    r = move(c, inv, "Submitted", portal_ref="REF-1")
    assert r.status_code == 400 and r.json()["detail"] == "Say which portal the invoice was uploaded to (Ariba, Oracle or Email)"
    r = move(c, inv, "Submitted", portal_name="Email", portal_ref="REF-1")
    assert r.status_code == 200 and (r.json()["portal_name"], r.json()["portal_ref"]) == ("Email", "REF-1")


def test_invoice_document_shows_ariba_only_when_set(c, taas):
    set_route(c, taas, "Oracle")
    inv = draft_invoice(c, taas, "Portal test - document")
    assert move(c, inv, "Submitted", portal_ref="ORA-DOC-1").status_code == 200
    html = c.get(f"/api/invoices/{inv['id']}/document", headers=login(c, "finance")).text
    assert "Ariba:" not in html and "ORA-DOC-1" in html
