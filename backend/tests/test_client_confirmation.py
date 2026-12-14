"""E09-S07 (#30): the client confirms the monthly timesheet pack (Vodafone TRE) before the month's T&M invoice is submitted."""
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.db import SessionLocal
from app.main import app
from app.services import exceptions

TRE = "TRE Domain"  # demo Vodafone SOW: T&M by client work item, Fieldglass route; its 2026-11 pack is seeded as Sent (v1)


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as client:
        yield client


def login(c, who):
    r = c.post("/api/auth/login", json={"email": f"{who}@sandhata.com", "password": "Project360!"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def tre(c):
    return next(s for s in c.get("/api/sows", headers=login(c, "sowlead")).json() if s["title"].startswith(TRE))


def packs(c, sow, month, who="pmolead"):
    r = c.get(f"/api/sows/{sow['id']}/timesheet-pack/confirmations?month={month}", headers=login(c, who))
    assert r.status_code == 200, r.text
    return r.json()


def send(c, sow, month, who="pmolead", **body):
    return c.post(f"/api/sows/{sow['id']}/timesheet-pack/send", json={"month": month, **body}, headers=login(c, who))


def reply(c, pack, who="pmolead", **body):
    return c.post(f"/api/timesheet-pack-confirmations/{pack['id']}/reply", json=body, headers=login(c, who))


def audits(c, entity="TimesheetPackConfirmation"):
    return [a for a in c.get("/api/admin/audit", headers=login(c, "finance")).json() if a["entity"] == entity]


# ---- criterion 1: marked Sent to client, with date, sender and recipient
def test_demo_pack_is_sent_and_waiting(c, tre):
    rows = packs(c, tre, "2026-11")
    assert [(p["version"], p["status"]) for p in rows] == [(1, "Sent")]
    assert rows[0]["sent_on"] and rows[0]["sent_to"] and rows[0]["sent_by"] == "Priya Nair" and rows[0]["latest"] is True


def test_mark_sent_with_date_sender_and_recipient(c, tre):
    assert send(c, tre, "2026-10", sent_on="2026-11-03").status_code == 422  # recipient needed
    assert send(c, tre, "2026-10", who="sales", sent_on="2026-11-03", sent_to="TRE lead").status_code == 403
    assert send(c, tre, "2026-10", who="cfo", sent_on="2026-11-03", sent_to="TRE lead").status_code == 403
    r = send(c, tre, "2026-10", sent_on="2026-11-03", sent_to="TRE domain lead (client)")
    assert r.status_code == 200, r.text
    p = r.json()
    assert (p["month"], p["version"], p["status"], p["sent_on"], p["sent_to"], p["sent_by"]) == \
        ("2026-10", 1, "Sent", "2026-11-03", "TRE domain lead (client)", "Anil Kumar")
    again = send(c, tre, "2026-10", sent_to="TRE lead")
    assert again.status_code == 409 and "Re-issue" in again.json()["detail"]
    assert c.get(f"/api/sows/{tre['id']}/timesheet-pack/confirmations?month=2026-10", headers=login(c, "sales")).status_code == 403
    assert packs(c, tre, "2026-10", who="cfo")[0]["status"] == "Sent"  # management can see it
    assert any(a["action"] == "sent" and a["entity_id"] == p["id"] for a in audits(c))


# ---- criterion 2: the client's reply; a re-issued pack is a new version and only the latest counts
def test_reply_changes_requested_then_reissue_then_confirmed(c, tre):
    send(c, tre, "2026-10", sent_on="2026-11-03", sent_to="TRE domain lead (client)")  # already sent above when run with the file
    v1 = packs(c, tre, "2026-10")[-1]
    assert reply(c, v1, status="Changes requested").status_code == 422  # say what to change
    assert reply(c, v1, status="Maybe", comment="x").status_code == 422
    assert reply(c, v1, who="sales", status="Changes requested", comment="x").status_code == 403
    r = reply(c, v1, status="Changes requested", comment="Move 2 days from STLVF-2003 to STLVF-2004", replied_on="2026-11-05")
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["comment"], r.json()["confirmed_on"]) == \
        ("Changes requested", "Move 2 days from STLVF-2003 to STLVF-2004", "2026-11-05")
    assert reply(c, v1, status="Confirmed", confirmed_by="A. Client").status_code == 409  # already answered: re-issue

    r = send(c, tre, "2026-10", reissue=True, sent_on="2026-11-06", sent_to="TRE domain lead (client)")
    assert r.status_code == 200 and r.json()["version"] == v1["version"] + 1 and r.json()["status"] == "Sent"
    rows = packs(c, tre, "2026-10")
    assert [p["latest"] for p in rows] == [False] * (len(rows) - 1) + [True]
    assert rows[0]["status"] == "Changes requested"  # the old version is kept as it was
    v2 = rows[-1]
    assert reply(c, rows[0], status="Confirmed", confirmed_by="A. Client").status_code == 409  # only the latest version
    assert reply(c, v2, status="Confirmed").status_code == 422  # who confirmed
    assert reply(c, v2, status="Confirmed", confirmed_by="A. Client", replied_on="2026-11-01").status_code == 422  # before it was sent
    r = reply(c, v2, who="finance", status="Confirmed", confirmed_by="A. Client", replied_on="2026-11-07")
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["confirmed_by"], r.json()["confirmed_on"]) == ("Confirmed", "A. Client", "2026-11-07")
    assert {a["action"] for a in audits(c) if a["entity_id"] in (v1["id"], v2["id"])} >= {"sent", "reissued", "reply"}


# ---- criterion 3: 'Invoice needs client confirmation' holds the month's T&M invoice in Draft until the pack is confirmed
def _approved_recon(c, acc_id, month):
    pmo = login(c, "sowlead")
    rec = next((r for r in c.get("/api/reconciliations", headers=pmo).json() if r["account_id"] == acc_id and r["month"] == month), None)
    if not rec or rec["status"] != "Approved":
        rec = c.post("/api/reconciliations/build", json={"account_id": acc_id, "month": month}, headers=pmo).json()
        for who in ("sowlead", "pmolead", "pmohead"):  # three different people; a comment because of the unmapped job code
            body = {"comment": "Infra support job code is not billable"} if who == "pmohead" else {}
            assert c.post(f"/api/reconciliations/{rec['id']}/review", json=body, headers=login(c, who)).status_code == 200


def _setting(c, acc_id, on):
    r = c.put(f"/api/crm/accounts/{acc_id}", json={"invoice_needs_client_confirmation": on}, headers=login(c, "pmolead"))
    assert r.status_code == 200 and r.json()["invoice_needs_client_confirmation"] is on


def test_invoice_waits_for_client_confirmation(c, tre):
    fin = login(c, "finance")
    acc_id = tre["account_id"]
    _approved_recon(c, acc_id, "2026-11")
    r = c.post("/api/invoices/monthly", json={"sow_id": tre["id"], "month": "2026-11"}, headers=fin)  # drafting is never blocked
    assert r.status_code == 200, r.text
    inv = r.json()
    get = lambda: c.get(f"/api/invoices/{inv['id']}", headers=fin).json()  # noqa: E731
    move = lambda to, **b: c.post(f"/api/invoices/{inv['id']}/transition", json={"to": to, **b}, headers=fin)  # noqa: E731
    try:
        assert get()["confirmation_block"] is None and "Milestone Submitted" in get()["allowed_transitions"]  # setting off
        _setting(c, acc_id, True)
        d = get()
        assert "Milestone Submitted" not in d["allowed_transitions"] and "Cancelled" in d["allowed_transitions"]
        assert "2026-11" in d["confirmation_block"] and "v1" in d["confirmation_block"] and "Sent" in d["confirmation_block"]
        r = move("Milestone Submitted", fieldglass_ref="FG-MS-CONF-1")
        assert r.status_code == 400 and "client" in r.json()["detail"].lower() and "confirm" in r.json()["detail"].lower()
        assert get()["status"] == "Draft"
        r = c.post(f"/api/invoices/{inv['id']}/post-accounting", headers=fin)  # no legal invoice in Books / Xero either
        assert r.status_code == 400 and "confirm" in r.json()["detail"] and not get()["accounting_id"]

        v1 = packs(c, tre, "2026-11")[-1]
        assert reply(c, v1, status="Confirmed", confirmed_by="TRE domain lead (client)").status_code == 200
        assert get()["confirmation_block"] is None
        assert send(c, tre, "2026-11", reissue=True, sent_to="TRE domain lead (client)").json()["version"] == 2  # re-issued: v1 no longer counts
        assert "v2" in get()["confirmation_block"]
        assert move("Milestone Submitted", fieldglass_ref="FG-MS-CONF-1").status_code == 400
        reply(c, packs(c, tre, "2026-11")[-1], status="Confirmed", confirmed_by="TRE domain lead (client)")
        r = move("Milestone Submitted", fieldglass_ref="FG-MS-CONF-1")
        assert r.status_code == 200, r.text
        assert move("Draft").status_code == 200  # back to Draft is not held up
    finally:  # leave the demo data as it was for the other test files (they invoice TRE 2026-11 themselves)
        if get()["status"] != "Draft":
            move("Draft")
        assert move("Cancelled").status_code == 200
        _setting(c, acc_id, False)


def test_setting_is_off_by_default_and_listed_on_accounts(c, tre):
    acc = next(a for a in c.get("/api/crm/accounts", headers=login(c, "pmolead")).json() if a["id"] == tre["account_id"])
    assert acc["invoice_needs_client_confirmation"] in (None, False)


# ---- criterion 4: packs sent and not confirmed after the agreed days are exceptions
def _pack_exceptions(today):
    with SessionLocal() as db:
        return [x for x in exceptions.compute(db, today) if x["type"] == "pack_unconfirmed"]


def test_unconfirmed_pack_is_an_exception_after_the_agreed_days(c, tre):
    assert settings.confirmation_days == 5
    r = send(c, tre, "2026-09", sent_on="2026-10-01", sent_to="TRE domain lead (client)")  # Thursday
    assert r.status_code == 200, r.text
    mine = lambda today: [x for x in _pack_exceptions(today) if x["sow_id"] == tre["id"] and x["month"] == "2026-09"]  # noqa: E731
    assert mine(date(2026, 10, 8)) == []  # 5 working days waiting: not yet
    [x] = mine(date(2026, 10, 9))  # 6 working days
    assert (x["version"], x["days_waiting"], x["area"], x["link"]) == (1, 6, "PMO", f"/sows/{tre['id']}")
    assert tre["number"] in x["title"] and "2026-09" in x["title"] and "v1" in x["title"] and "6 working days" in x["title"]
    reply(c, r.json(), status="Confirmed", confirmed_by="TRE domain lead (client)", replied_on="2026-10-09")
    assert mine(date(2026, 10, 9)) == []
    ex = c.get("/api/exceptions", headers=login(c, "pmolead")).json()["items"]  # the endpoint carries the new type
    assert all(set(x) >= {"area", "severity", "type", "title", "detail", "link"} for x in ex)
