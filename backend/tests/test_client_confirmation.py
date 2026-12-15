"""E09-S07 (#30): the client confirms the monthly timesheet pack (Vodafone TRE) before the month's T&M invoice is submitted."""
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.db import SessionLocal
from app.main import app
from app.models import Account, Invoice, Milestone, Sow, Timesheet, TimesheetPackConfirmation
from app.services import exceptions, pack_confirmation

TRE = "Release Domain"  # demo Vodafone SOW: T&M by client work item, Fieldglass route; its 2026-11 pack is seeded as Sent (v1)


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
    """The TRE SOW; afterwards the demo data is put back as seeded: only the seeded pack, setting off, Fieldglass route."""
    sow = next(s for s in c.get("/api/sows", headers=login(c, "sowlead")).json() if s["title"].startswith(TRE))
    with SessionLocal() as db:
        seeded = {p.id for p in db.query(TimesheetPackConfirmation)}
    yield sow
    with SessionLocal() as db:
        for p in db.query(TimesheetPackConfirmation).filter(TimesheetPackConfirmation.id.notin_(seeded)):
            db.delete(p)
        db.get(Account, sow["account_id"]).invoice_needs_client_confirmation = False
        db.get(Sow, sow["id"]).procurement_route = "Fieldglass"
        db.commit()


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
    assert send(c, tre, "2026-07", sent_on="2026-08-03").status_code == 422  # recipient needed
    assert send(c, tre, "2026-07", who="sales", sent_on="2026-08-03", sent_to="TRE lead").status_code == 403
    assert send(c, tre, "2026-07", who="cfo", sent_on="2026-08-03", sent_to="TRE lead").status_code == 403
    r = send(c, tre, "2026-07", sent_on="2026-08-03", sent_to="Release domain lead (client)")
    assert r.status_code == 200, r.text
    p = r.json()
    assert (p["month"], p["version"], p["status"], p["sent_on"], p["sent_to"], p["sent_by"]) == \
        ("2026-07", 1, "Sent", "2026-08-03", "Release domain lead (client)", "Anil Kumar")
    again = send(c, tre, "2026-07", sent_to="TRE lead")
    assert again.status_code == 409 and "Re-issue" in again.json()["detail"]
    assert c.get(f"/api/sows/{tre['id']}/timesheet-pack/confirmations?month=2026-07", headers=login(c, "sales")).status_code == 403
    assert packs(c, tre, "2026-07", who="cfo")[0]["status"] == "Sent"  # management can see it
    assert any(a["action"] == "sent" and a["entity_id"] == p["id"] for a in audits(c))


# ---- criterion 2: the client's reply; a re-issued pack is a new version and only the latest counts
def test_reply_changes_requested_then_reissue_then_confirmed(c, tre):
    send(c, tre, "2026-07", sent_on="2026-08-03", sent_to="Release domain lead (client)")  # already sent above when run with the file
    v1 = packs(c, tre, "2026-07")[-1]
    assert reply(c, v1, status="Changes requested").status_code == 422  # say what to change
    assert reply(c, v1, status="Maybe", comment="x").status_code == 422
    assert reply(c, v1, who="sales", status="Changes requested", comment="x").status_code == 403
    r = reply(c, v1, status="Changes requested", comment="Move 2 days from RLS-1101 to RLS-1102", replied_on="2026-08-05")
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["comment"], r.json()["confirmed_on"]) == \
        ("Changes requested", "Move 2 days from RLS-1101 to RLS-1102", "2026-08-05")
    assert reply(c, v1, status="Confirmed", confirmed_by="A. Client").status_code == 409  # already answered: re-issue

    r = send(c, tre, "2026-07", reissue=True, sent_on="2026-08-06", sent_to="Release domain lead (client)")
    assert r.status_code == 200 and r.json()["version"] == v1["version"] + 1 and r.json()["status"] == "Sent"
    rows = packs(c, tre, "2026-07")
    assert [p["latest"] for p in rows] == [False] * (len(rows) - 1) + [True]
    assert rows[0]["status"] == "Changes requested"  # the old version is kept as it was
    v2 = rows[-1]
    assert reply(c, rows[0], status="Confirmed", confirmed_by="A. Client").status_code == 409  # only the latest version
    assert reply(c, v2, status="Confirmed").status_code == 422  # who confirmed
    assert reply(c, v2, status="Confirmed", confirmed_by="A. Client", replied_on="2026-08-01").status_code == 422  # before it was sent
    r = reply(c, v2, who="finance", status="Confirmed", confirmed_by="A. Client", replied_on="2026-08-07")
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["confirmed_by"], r.json()["confirmed_on"]) == ("Confirmed", "A. Client", "2026-08-07")
    assert {a["action"] for a in audits(c) if a["entity_id"] in (v1["id"], v2["id"])} >= {"sent", "reissued", "reply"}


# ---- criterion 3: 'Invoice needs client confirmation' holds the month's T&M invoice in Draft until the pack is confirmed
# TRE 2026-10 is invoiced by no other test (the Vodafone Oct-26 reconciliation is seeded Approved): two approved days are
# added for the test and removed afterwards, with the invoice, so the demo data stays as seeded.
OCT = "2026-10"


@pytest.fixture
def tre_october(tre):
    with SessionLocal() as db:
        emp_id = db.query(Timesheet.employee_id).filter(Timesheet.sow_id == tre["id"], Timesheet.job_code == "DEMO-RD-REL").first()[0]
        added = [Timesheet(employee_id=emp_id, staff_name="Anil Prakash", emp_code="SAN3001", work_date=date(2026, 10, d), hours=8,
                           job_code="DEMO-RD-REL", approval_status="Approved", sow_id=tre["id"], team="Release Domain", source="zoho_people",
                           external_id=f"test-conf-{d}") for d in (5, 6)]
        db.add_all(added)
        db.commit()
        ids = [t.id for t in added]
    yield
    with SessionLocal() as db:
        for i in db.query(Invoice).filter(Invoice.sow_id == tre["id"], Invoice.period == OCT, Invoice.kind == "Monthly"):
            db.delete(i)
        for t in db.query(Timesheet).filter(Timesheet.id.in_(ids)):
            db.delete(t)
        ms = db.query(Milestone).filter(Milestone.sow_id == tre["id"], Milestone.name == "October 2026").one()
        ms.status = "Planned"  # as seeded
        db.commit()


def _setting(c, acc_id, on):
    r = c.put(f"/api/crm/accounts/{acc_id}", json={"invoice_needs_client_confirmation": on}, headers=login(c, "pmolead"))
    assert r.status_code == 200 and r.json()["invoice_needs_client_confirmation"] is on


def _route(c, sow, route):
    assert c.put(f"/api/sows/{sow['id']}/tracker", json={"procurement_route": route}, headers=login(c, "sowlead")).status_code == 200


def test_invoice_waits_for_client_confirmation(c, tre, tre_october):
    fin = login(c, "finance")
    acc_id = tre["account_id"]
    r = c.post("/api/invoices/monthly", json={"sow_id": tre["id"], "month": OCT}, headers=fin)  # drafting is never held
    assert r.status_code == 200, r.text
    inv = r.json()
    assert inv["subtotal"] == 900  # 2 days x 450, money unchanged by this story
    get = lambda: c.get(f"/api/invoices/{inv['id']}", headers=fin).json()  # noqa: E731
    move = lambda to, **b: c.post(f"/api/invoices/{inv['id']}/transition", json={"to": to, **b}, headers=fin)  # noqa: E731
    try:
        assert get()["confirmation_block"] is None and "Milestone Submitted" in get()["allowed_transitions"]  # setting off
        _setting(c, acc_id, True)
        d = get()
        assert "Milestone Submitted" not in d["allowed_transitions"] and "Cancelled" in d["allowed_transitions"]
        assert OCT in d["confirmation_block"] and "not been sent" in d["confirmation_block"]
        r = move("Milestone Submitted", fieldglass_ref="FG-MS-CONF-1")
        assert r.status_code == 400 and "client must confirm" in r.json()["detail"]
        assert get()["status"] == "Draft"
        r = c.post(f"/api/invoices/{inv['id']}/post-accounting", headers=fin)  # no legal invoice in Books / Xero either
        assert r.status_code == 400 and "confirm" in r.json()["detail"] and not get()["accounting_id"]

        v1 = send(c, tre, OCT, sent_to="Release domain lead (client)").json()
        assert "v1" in get()["confirmation_block"] and "Sent" in get()["confirmation_block"]
        for route in ("Ariba", "Email"):  # routes that go straight to Submitted are held the same way
            _route(c, tre, route)
            assert "Submitted" not in get()["allowed_transitions"]
            r = move("Submitted", portal_ref="REF-CONF-1")
            assert r.status_code == 400 and "client must confirm" in r.json()["detail"]
        _route(c, tre, "Fieldglass")

        assert reply(c, v1, status="Confirmed", confirmed_by="Release domain lead (client)").status_code == 200
        assert get()["confirmation_block"] is None
        assert send(c, tre, OCT, reissue=True, sent_to="Release domain lead (client)").json()["version"] == 2  # re-issued: v1 no longer counts
        assert "v2" in get()["confirmation_block"]
        assert move("Milestone Submitted", fieldglass_ref="FG-MS-CONF-1").status_code == 400
        reply(c, packs(c, tre, OCT)[-1], status="Confirmed", confirmed_by="Release domain lead (client)")
        r = move("Milestone Submitted", fieldglass_ref="FG-MS-CONF-1")
        assert r.status_code == 200, r.text

        # decision on review: no re-issue while the month's invoice is past Draft
        r = send(c, tre, OCT, reissue=True, sent_to="Release domain lead (client)")
        assert r.status_code == 409 and r.json()["detail"].startswith(f"The {OCT} invoice ") and "is already Milestone Submitted" in r.json()["detail"] \
            and "cannot be re-issued. Ask finance to cancel or write off that invoice first" in r.json()["detail"]
        assert move("Draft").status_code == 200  # back to Draft is not held up
        assert send(c, tre, OCT, reissue=True, sent_to="Release domain lead (client)").status_code == 200
        assert move("Cancelled").status_code == 200
        assert send(c, tre, OCT, reissue=True, sent_to="Release domain lead (client)").status_code == 200  # a cancelled invoice does not count
    finally:
        _route(c, tre, "Fieldglass")
        _setting(c, acc_id, False)


def test_only_monthly_draft_invoices_are_held(tre):
    with SessionLocal() as db:
        acc = db.get(Account, tre["account_id"])
        acc.invoice_needs_client_confirmation = True
        db.flush()
        try:
            for kind in ("Milestone", "History"):
                assert pack_confirmation.invoice_block(db, Invoice(sow_id=tre["id"], kind=kind, status="Draft", period=OCT)) is None
            assert pack_confirmation.invoice_block(db, Invoice(sow_id=tre["id"], kind="Monthly", status="Draft", period=OCT))
            assert pack_confirmation.invoice_block(db, Invoice(sow_id=tre["id"], kind="Monthly", status="GRN Approved", period=OCT)) is None
        finally:
            db.rollback()


def test_setting_is_off_by_default_and_listed_on_accounts(c, tre):
    acc = next(a for a in c.get("/api/crm/accounts", headers=login(c, "pmolead")).json() if a["id"] == tre["account_id"])
    assert acc["invoice_needs_client_confirmation"] in (None, False)


def test_setting_editable_with_zoho_crm_as_source_and_audited(c, tre):
    pmo = login(c, "pmolead")
    name = next(a for a in c.get("/api/crm/accounts", headers=pmo).json() if a["id"] == tre["account_id"])["name"]
    old = settings.crm_source
    settings.crm_source = "zoho_crm"
    try:
        r = c.put(f"/api/crm/accounts/{tre['account_id']}", json={"name": "Renamed here", "invoice_needs_client_confirmation": True}, headers=pmo)
        assert r.status_code == 200 and r.json()["name"] == name and r.json()["invoice_needs_client_confirmation"] is True
    finally:
        settings.crm_source = old
        _setting(c, tre["account_id"], False)
    on, off = [a["detail"]["changes"] for a in audits(c, "Account") if a["entity_id"] == tre["account_id"]][1::-1]  # oldest first
    assert on == {"invoice_needs_client_confirmation": {"from": False, "to": True}}  # old -> new; the name was not changed
    assert off == {"invoice_needs_client_confirmation": {"from": True, "to": False}}


# ---- dates in the future are refused (a future sent date would hide the exception)
def test_future_dates_are_refused(c, tre):
    future = date.fromordinal(date.today().toordinal() + 1).isoformat()
    r = send(c, tre, "2026-06", sent_on=future, sent_to="Release domain lead (client)")
    assert r.status_code == 422 and "future" in r.json()["detail"]
    p = send(c, tre, "2026-06", sent_to="Release domain lead (client)").json()
    r = reply(c, p, status="Confirmed", confirmed_by="A. Client", replied_on=future)
    assert r.status_code == 422 and "future" in r.json()["detail"]
    assert c.get(f"/api/sows/{tre['id']}/timesheet-pack/confirmations?month=2026-13", headers=login(c, "pmolead")).status_code == 422


# ---- criterion 4: packs sent and not confirmed after the agreed days are exceptions
def _pack_exceptions(today):
    with SessionLocal() as db:
        return [x for x in exceptions.compute(db, today) if x["type"] == "pack_unconfirmed"]


def test_unconfirmed_pack_is_an_exception_after_the_agreed_days(c, tre):
    assert settings.confirmation_days == 5
    assert pack_confirmation.working_days_between(date(2026, 10, 2), date(2026, 10, 5)) == 1  # Friday to Monday
    assert pack_confirmation.working_days_between(date(2026, 10, 2), date(2026, 10, 9)) == 5  # a week, over a weekend
    assert pack_confirmation.working_days_between(date(2026, 10, 2), date(2026, 10, 4)) == 0
    r = send(c, tre, "2026-09", sent_on="2026-10-01", sent_to="Release domain lead (client)")  # Thursday
    assert r.status_code == 200, r.text
    mine = lambda today: [x for x in _pack_exceptions(today) if x["sow_id"] == tre["id"] and x["month"] == "2026-09"]  # noqa: E731
    assert mine(date(2026, 10, 8)) == []  # 5 working days waiting: not yet
    [x] = mine(date(2026, 10, 9))  # 6 working days
    assert (x["version"], x["days_waiting"], x["area"], x["link"]) == (1, 6, "PMO", f"/sows/{tre['id']}")
    assert tre["number"] in x["title"] and "2026-09" in x["title"] and "v1" in x["title"] and "6 working days" in x["title"]
    reply(c, r.json(), status="Confirmed", confirmed_by="Release domain lead (client)", replied_on="2026-10-09")
    assert mine(date(2026, 10, 9)) == []
    ex = c.get("/api/exceptions", headers=login(c, "pmolead")).json()["items"]  # the endpoint carries the new type
    assert all(set(x) >= {"area", "severity", "type", "title", "detail", "link"} for x in ex)
