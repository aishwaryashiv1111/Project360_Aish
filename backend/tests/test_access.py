"""E01-S03 Role-based access: every role is enforced on the server, sales never see P&L/receivables/invoices/cost,
and sign-off titles decide who may approve at each review level."""
import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as client:
        yield client


_TOKENS: dict = {}


def login(c, who):
    """Sign in once per demo user (password hashing makes each login slow)."""
    if who not in _TOKENS:
        r = c.post("/api/auth/login", json={"email": f"{who}@sandhata.com", "password": "Project360!"})
        assert r.status_code == 200, r.text
        _TOKENS[who] = {"Authorization": f"Bearer {r.json()['token']}"}
    return _TOKENS[who]


# who -> role: admin, sales (sales, accounthead), pmo (sowlead, pmolead, pmohead), finance, management (cfo)
ALL = ["admin", "sales", "accounthead", "sowlead", "pmolead", "pmohead", "finance", "cfo"]
PMO_FIN_MGT = {"admin": 200, "sales": 403, "accounthead": 403, "sowlead": 200, "pmolead": 200, "pmohead": 200, "finance": 200, "cfo": 200}
FIN_MGT = {"admin": 200, "sales": 403, "accounthead": 403, "sowlead": 403, "pmolead": 403, "pmohead": 403, "finance": 200, "cfo": 200}
OPEN = {w: 200 for w in ALL}


def _first_id(c, path):
    rows = c.get(path, headers=login(c, "admin")).json()
    assert rows, f"seed data has no rows for {path}"
    return rows[0]["id"]


def _invoice_id(c):
    return _first_id(c, "/api/invoices")


def _rec_id(c):
    return _first_id(c, "/api/reconciliations")


# ---- criterion 1 + 2 + 4: the role matrix (path templates use {invoice}, {rec}) ----
MATRIX = [
    ("/api/invoices", PMO_FIN_MGT),
    ("/api/invoices/billable?month=2026-11", PMO_FIN_MGT),
    ("/api/invoices/{invoice}", PMO_FIN_MGT),
    ("/api/invoices/{invoice}/document", PMO_FIN_MGT),
    ("/api/reports/monthly", PMO_FIN_MGT),
    ("/api/reports/pnl", PMO_FIN_MGT),
    ("/api/reports/receivables", PMO_FIN_MGT),
    ("/api/timesheets?month=2026-11", PMO_FIN_MGT),
    ("/api/leaves", PMO_FIN_MGT),
    ("/api/reconciliations", PMO_FIN_MGT),
    ("/api/reconciliations/{rec}", PMO_FIN_MGT),
    ("/api/budgets", PMO_FIN_MGT),  # same as /api/reports/budget
    ("/api/employees", OPEN),
    ("/api/rate-cards", OPEN),
    ("/api/sows", OPEN),
    ("/api/purchase-orders", OPEN),
    ("/api/users", OPEN),
    ("/api/crm/deals", OPEN),
    ("/api/reports/dashboard", OPEN),
    ("/api/approvals", OPEN),
]


@pytest.mark.parametrize("who", ALL)
@pytest.mark.parametrize("path,expected", MATRIX, ids=[m[0] for m in MATRIX])
def test_role_matrix_status_codes(c, who, path, expected):
    """Criteria 1, 2, 4: 'Roles ... are enforced on every API call'; 'Sales users cannot open company P&L, receivables or invoices'."""
    if "{invoice}" in path or "{rec}" in path:
        path = path.replace("{invoice}", str(_invoice_id(c))).replace("{rec}", str(_rec_id(c)))
    r = c.get(path, headers=login(c, who))
    assert r.status_code == expected[who], f"{who} GET {path}: {r.status_code} {r.text[:200]}"


@pytest.mark.parametrize("who", ["sales", "accounthead"])
def test_sales_cannot_open_pnl_receivables_or_invoices(c, who):
    """Criterion 2: 'Sales users cannot open company P&L, receivables or invoices.'"""
    h = login(c, who)
    for p in ("/api/reports/pnl", "/api/reports/receivables", "/api/invoices", "/api/invoices/billable?month=2026-11", "/api/reports/monthly"):
        assert c.get(p, headers=h).status_code == 403, p


# ---- cost hiding for sales ----
@pytest.mark.parametrize("path", ["/api/employees", "/api/rate-cards"])
@pytest.mark.parametrize("who", ["sales", "accounthead"])
def test_sales_rows_have_no_cost_fields(c, who, path):
    """Criterion 1: sales get the list but every row lacks cost_rate_day and cost_currency."""
    rows = c.get(path, headers=login(c, who)).json()
    assert rows
    for row in rows:
        assert "cost_rate_day" not in row and "cost_currency" not in row


@pytest.mark.parametrize("path", ["/api/employees", "/api/rate-cards"])
@pytest.mark.parametrize("who", ["admin", "sowlead", "finance", "cfo"])
def test_cost_fields_still_visible_to_pmo_finance_management(c, who, path):
    """Criterion 1: pmo, finance and management (and admin) keep cost_rate_day / cost_currency."""
    rows = c.get(path, headers=login(c, who)).json()
    assert rows and all("cost_rate_day" in r for r in rows)
    if path == "/api/employees":  # rate cards carry only `currency`, no separate cost_currency column
        assert all("cost_currency" in r for r in rows)


def _sow_with_forecast(c):
    pmo = login(c, "sowlead")
    for s in c.get("/api/sows", headers=pmo).json():
        full = c.get(f"/api/sows/{s['id']}", headers=pmo).json()
        if full["forecast_lines"]:
            return full
    pytest.fail("seed data has no SOW with forecast lines")


def _has_cost_or_margin(d):
    return [k for k in d if "cost" in k or "margin" in k]


@pytest.mark.parametrize("who", ["sales", "accounthead"])
def test_sow_detail_hides_invoices_and_cost_for_sales(c, who):
    """Criterion 1/2: a SOW opened by sales has no invoices, no cost_rate_day on forecast lines, no cost/margin in the forecast summary."""
    sid = _sow_with_forecast(c)["id"]
    d = c.get(f"/api/sows/{sid}", headers=login(c, who)).json()
    assert "invoices" not in d
    assert d["forecast_lines"] and all("cost_rate_day" not in fl for fl in d["forecast_lines"])
    assert _has_cost_or_margin(d["forecast"]) == []
    assert _has_cost_or_margin(d["forecast"]["months"][0]) == [] if d["forecast"]["months"] else True


@pytest.mark.parametrize("who", ["admin", "sowlead", "finance", "cfo"])
def test_sow_detail_keeps_invoices_and_cost_for_pmo_finance_management(c, who):
    """Criterion 1: pmo, finance and management still see invoices, cost_rate_day, cost and margin on a SOW."""
    sid = _sow_with_forecast(c)["id"]
    d = c.get(f"/api/sows/{sid}", headers=login(c, who)).json()
    assert "invoices" in d
    assert all("cost_rate_day" in fl for fl in d["forecast_lines"])
    assert {"cost", "margin", "margin_pct"} <= set(d["forecast"])


# ---- anonymous ----
PUBLIC = {"/api/health", "/api/app-config", "/api/docs", "/api/openapi.json"}


def _protected_get_paths():
    out = []
    for p, ops in app.openapi()["paths"].items():
        if "get" not in ops or "{" in p or p in PUBLIC or p.startswith("/api/auth/sso/") or p.startswith("/api/webhooks/"):
            continue
        out.append(p)
    return sorted(out)


def test_there_are_protected_paths_to_check():
    assert len(_protected_get_paths()) > 30


@pytest.mark.parametrize("path", _protected_get_paths())
def test_anonymous_gets_401(c, path):
    """Criterion 1: every API call is enforced on the server; no token means no data."""
    assert c.get(path).status_code in (401, 403), path


# ---- criterion 3: SOW approval by title ----
def _sow_in_review(c):
    pmo = login(c, "sowlead")
    project_id = c.get("/api/projects", headers=pmo).json()[0]["id"]
    s = c.post("/api/sows", json={"project_id": project_id, "title": "Access test SOW", "value": 1000,
                                  "start_date": "2026-11-01", "end_date": "2026-12-31"}, headers=pmo)
    assert s.status_code == 200, s.text
    sid = s.json()["id"]
    assert c.post(f"/api/sows/{sid}/transition", json={"to": "In Review"}, headers=pmo).status_code == 200
    return sid


@pytest.mark.parametrize("who", ["sowlead", "finance"])
def test_sow_lead_and_finance_cannot_approve_a_sow(c, who):
    """Criterion 3: only PMO Lead or PMO Head (and admin) approve a SOW; SOW Lead and finance get 403."""
    sid = _sow_in_review(c)
    assert c.post(f"/api/sows/{sid}/transition", json={"to": "Approved"}, headers=login(c, who)).status_code == 403
    assert c.get(f"/api/sows/{sid}", headers=login(c, "admin")).json()["status"] == "In Review"


@pytest.mark.parametrize("who", ["pmolead", "pmohead", "admin"])
def test_pmo_lead_head_and_admin_can_approve_a_sow(c, who):
    """Criterion 3: PMO Lead, PMO Head and admin may approve a SOW."""
    sid = _sow_in_review(c)
    r = c.post(f"/api/sows/{sid}/transition", json={"to": "Approved"}, headers=login(c, who))
    assert r.status_code == 200 and r.json()["status"] == "Approved"


# ---- criterion 3: reconciliation review ----
_used = iter(["2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06", "2026-07", "2026-08", "2026-09", "2026-10",
              "2025-12", "2025-11", "2025-10", "2025-09", "2025-08", "2025-07", "2025-06", "2025-05", "2025-04", "2025-03",
              "2025-02", "2025-01", "2024-12", "2024-11", "2024-10", "2024-09", "2024-08"])


def _build(c):
    h = login(c, "sowlead")
    acc = c.get("/api/crm/accounts", headers=h).json()[0]["id"]
    r = c.post("/api/reconciliations/build", json={"account_id": acc, "month": next(_used)}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "Draft"
    return r.json()["id"]


def _review(c, rid, who, **body):
    body.setdefault("comment", "ok")
    return c.post(f"/api/reconciliations/{rid}/review", json=body, headers=login(c, who))


def _status(c, rid):
    return c.get(f"/api/reconciliations/{rid}", headers=login(c, "admin")).json()["status"]


@pytest.mark.parametrize("who", ["finance", "sales", "accounthead", "cfo"])
def test_non_pmo_roles_cannot_review_a_reconciliation(c, who):
    """Criterion 1/3: finance, sales and management cannot sign off a reconciliation."""
    rid = _build(c)
    assert _review(c, rid, who).status_code == 403
    assert _status(c, rid) == "Draft"


def test_review_levels_follow_titles_with_different_people(c):
    """Criterion 3: SOW Lead -> PMO Lead -> PMO Head, each level done by a different person."""
    rid = _build(c)
    assert _review(c, rid, "sowlead").json()["status"] == "SOW Lead Reviewed"
    assert _review(c, rid, "pmolead").json()["status"] == "PMO Lead Reviewed"
    assert _review(c, rid, "pmohead").json()["status"] == "Approved"


def test_sow_lead_cannot_do_the_pmo_lead_level(c):
    """Criterion 3: title decides the level; a SOW Lead cannot do level 2 or 3."""
    rid = _build(c)
    assert _review(c, rid, "pmolead").status_code == 200
    assert _review(c, rid, "sowlead").status_code == 403
    assert _status(c, rid) == "SOW Lead Reviewed"


def test_pmo_lead_cannot_do_the_approval_level(c):
    """Criterion 3: only the PMO Head approves."""
    rid = _build(c)
    assert _review(c, rid, "sowlead").status_code == 200
    assert _review(c, rid, "pmolead").status_code == 200
    assert _review(c, rid, "sowlead").status_code == 403
    assert _review(c, rid, "pmolead").status_code == 403
    assert _status(c, rid) == "PMO Lead Reviewed"


def test_same_person_cannot_do_two_levels_pmo_head(c):
    """Criterion 3: pmohead does level 1, then is refused level 2 although the title allows it; pmolead can."""
    rid = _build(c)
    assert _review(c, rid, "pmohead").status_code == 200
    assert _review(c, rid, "pmohead").status_code == 403
    assert _status(c, rid) == "SOW Lead Reviewed"
    assert _review(c, rid, "pmolead").status_code == 200
    assert _review(c, rid, "pmohead").status_code == 403  # pmohead already did level 1
    assert _status(c, rid) == "PMO Lead Reviewed"


def test_same_person_cannot_do_two_levels_pmo_lead(c):
    """Criterion 3: pmolead does level 1 and is then refused level 2."""
    rid = _build(c)
    assert _review(c, rid, "pmolead").status_code == 200
    assert _review(c, rid, "pmolead").status_code == 403
    assert _status(c, rid) == "SOW Lead Reviewed"


def test_rebuild_starts_a_new_review_cycle(c):
    """Criterion 3: 'in the same review cycle' - after sending back, the same people may review again."""
    rid = _build(c)
    assert _review(c, rid, "sowlead").status_code == 200
    assert _review(c, rid, "pmolead").status_code == 200
    assert _review(c, rid, "pmohead").status_code == 200
    assert _review(c, rid, "pmohead", reject=True, comment="redo").status_code == 200
    assert _status(c, rid) == "Draft"
    assert _review(c, rid, "pmolead").status_code == 200
    assert _review(c, rid, "pmohead").status_code == 200


@pytest.mark.parametrize("who", ["sowlead", "pmolead"])
def test_only_pmo_head_can_send_back_an_approved_reconciliation(c, who):
    """Criterion 3: sending an Approved reconciliation back needs the PMO Head."""
    rid = _build(c)
    for w in ("sowlead", "pmolead", "pmohead"):
        assert _review(c, rid, w).status_code == 200
    assert _review(c, rid, who, reject=True, comment="no").status_code == 403
    assert _status(c, rid) == "Approved"


def test_pmo_head_can_send_back_an_approved_reconciliation(c):
    """Criterion 3: the PMO Head may send an Approved reconciliation back to Draft."""
    rid = _build(c)
    for w in ("sowlead", "pmolead", "pmohead"):
        assert _review(c, rid, w).status_code == 200
    assert _review(c, rid, "pmohead", reject=True, comment="no").status_code == 200
    assert _status(c, rid) == "Draft"


def test_reject_needs_title_for_the_next_level(c):
    """Criterion 3: at 'SOW Lead Reviewed' a SOW Lead cannot send back, a PMO Lead can."""
    rid = _build(c)
    assert _review(c, rid, "sowlead").status_code == 200
    assert _review(c, rid, "sowlead", reject=True, comment="no").status_code == 403
    assert _status(c, rid) == "SOW Lead Reviewed"
    assert _review(c, rid, "pmolead", reject=True, comment="no").status_code == 200
    assert _status(c, rid) == "Draft"


@pytest.mark.parametrize("who", ["finance", "sales", "cfo"])
def test_non_pmo_roles_cannot_send_back_a_reconciliation(c, who):
    """Criterion 1/3: finance, sales, management cannot reject a reconciliation."""
    rid = _build(c)
    assert _review(c, rid, "sowlead").status_code == 200
    assert _review(c, rid, who, reject=True, comment="no").status_code == 403
    assert _status(c, rid) == "SOW Lead Reviewed"


# ---- review findings: more places sales could see invoices or costs, and review-cycle edge cases ----
def test_project_detail_has_no_invoices_for_sales(c):
    pid = c.get("/api/projects", headers=login(c, "finance")).json()[0]["id"]
    for who in ("sales", "accounthead"):
        assert "invoices" not in c.get(f"/api/projects/{pid}", headers=login(c, who)).json()
    assert "invoices" in c.get(f"/api/projects/{pid}", headers=login(c, "finance")).json()


def test_po_invoiced_amounts_hidden_for_sales(c):
    fin_rows = c.get("/api/purchase-orders", headers=login(c, "finance")).json()
    assert fin_rows and all("consumed" in r and "remaining" in r for r in fin_rows)
    for who in ("sales", "accounthead"):
        h = login(c, who)
        rows = c.get("/api/purchase-orders", headers=h).json()
        assert rows and all("consumed" not in r and "remaining" not in r for r in rows)
        one = c.get(f"/api/purchase-orders/{rows[0]['id']}", headers=h).json()
        assert "consumed" not in one and "remaining" not in one
        sow = c.get(f"/api/sows/{rows[0]['sow_id']}", headers=h).json()
        assert all("consumed" not in x and "remaining" not in x for x in sow["purchase_orders"])


def test_sow_forecast_endpoint_hides_cost_for_sales(c):
    sid = c.get("/api/sows", headers=login(c, "finance")).json()[0]["id"]
    f = c.get(f"/api/sows/{sid}/forecast", headers=login(c, "sales")).json()
    assert not [k for k in f if "cost" in k or "margin" in k]
    assert all(not [k for k in m if "cost" in k or "margin" in k] for m in f["months"])
    assert "cost" in c.get(f"/api/sows/{sid}/forecast", headers=login(c, "pmohead")).json()


@pytest.mark.parametrize("who,code", [("sales", 403), ("accounthead", 403), ("pmohead", 200), ("finance", 200), ("cfo", 200)])
def test_integration_events_are_not_open_to_sales(c, who, code):
    assert c.get("/api/integrations/events", headers=login(c, who)).status_code == code


def test_write_off_approvals_are_not_shown_to_sales(c):
    for who in ("sales", "accounthead"):
        rows = c.get("/api/approvals?status=all", headers=login(c, who)).json()
        assert not [a for a in rows if a["kind"] == "write_off"]


def test_reopen_starts_a_new_review_cycle(c):
    rid = _build(c)
    for w in ("sowlead", "pmolead", "pmohead"):
        assert _review(c, rid, w).status_code == 200
    assert c.post(f"/api/reconciliations/{rid}/reopen", json={"comment": "late CTR"}, headers=login(c, "pmohead")).status_code == 200
    for w in ("sowlead", "pmolead", "pmohead"):
        assert _review(c, rid, w).status_code == 200


def test_legacy_review_entries_without_ids_still_count(c):
    from app.db import SessionLocal
    from app.models import Reconciliation
    rid = _build(c)
    with SessionLocal() as db:
        r = db.get(Reconciliation, rid)
        r.status = "SOW Lead Reviewed"
        r.reviews = list(r.reviews) + [{"action": "SOW Lead Reviewed", "by": "Anil Kumar"}]  # pmolead, before ids were stored
        db.commit()
    assert _review(c, rid, "pmolead").status_code == 403
    assert _review(c, rid, "pmohead").status_code == 200


def test_send_back_from_draft_is_refused(c):
    rid = _build(c)
    assert _review(c, rid, "pmohead", reject=True, comment="x").status_code == 400


def test_admin_cannot_sign_two_levels_either(c):
    rid = _build(c)
    assert _review(c, rid, "admin").status_code == 200
    assert _review(c, rid, "admin").status_code == 403
