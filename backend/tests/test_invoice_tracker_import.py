"""E12-S05: import the invoice tracker history (the invoice register in reverse).

Synthetic workbook in the Invoice_tracker layout: made-up invoice numbers and amounts, demo accounts from seed.py.
"""
import io
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from app.main import app

HEADERS = ["BU ID", "Invoice Number", "Company Name", "Invoice Date", "Inv From", "Inv To", "Rate", "Days/Hrs",
           "Net Invoice Amount", "VAT", "Gross Invoice Amount", "Paid Amount", "Paid Date", "Comments", "PO Number"]
DEMO_PO = "ARIBA-PO-4500981234"  # the demo Vodafone UK PO in seed.py
RD_PO = "9900000101"  # the demo Release Domain SOW's PO


def row(bu, number, company, net, vat, gross=None, paid=None, paid_on=None, rate=None, days=None, comment=None, po=None,
        on=date(2026, 5, 31), start=date(2026, 5, 1), end=date(2026, 5, 31)):
    return [bu, number, company, datetime.combine(on, datetime.min.time()), datetime.combine(start, datetime.min.time()),
            datetime.combine(end, datetime.min.time()), rate, days, net, vat, gross, paid,
            datetime.combine(paid_on, datetime.min.time()) if paid_on else None, comment, po]


# Row 2 is the first data row (the header is row 1).
ROWS = [
    row("BU901", "TSTH0001", "Vodafone Ltd", 5000, 1000, None, 6000, date(2026, 6, 30), 500, 10, "TST SOW 1", DEMO_PO),  # gross: formula
    row("BU901", "TSTH0002", "Vodafone Procurement Company S.a r.l.", 1234.56, 0, 1234.56, 234.56, date(2026, 6, 15),
        comment="TST note 2", po="TST-PO-777"),
    row(None, "TSTH0003", "Vodafone Ltd", 800, 160, 960, comment="TST note 3", po=RD_PO),  # no BU ID: found by company
    row("BU999", "TSTH0004", "Vodafone Ltd", 100, 20, 120),  # unknown BU ID
    row("BU901", "TSTH0005", "Unknown Company Ltd", 100, 20, 120),  # unknown company
    row("BU901", None, "Vodafone Ltd", 100, 20, 120),  # no invoice number
    row("BU901", "TSTH0006", "Vodafone Ltd", "abc", 20, 120),  # net not a number
    row("BU901", "TSTH0007", "Vodafone Ltd", 100, 20, 120),  # two Vodafone Ltd SOWs and no PO: cannot pick one
    row("BU901", "TSTH0008", "Vodafone Ltd", 100, 20, 150, po=DEMO_PO),  # gross is not net + VAT
]
IMPORTED = {"TSTH0001", "TSTH0002", "TSTH0003"}
FILE_TOTALS = {"net": 7034.56, "vat": 1160.0, "gross": 8194.56, "paid": 6234.56}  # the three importable rows


def workbook(rows=ROWS, gross_formula_rows=(2,)) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(HEADERS)
    for r in rows:
        ws.append(r)
    for n in gross_formula_rows:  # as in the real tracker: Gross = Net + VAT, saved without a cached value by openpyxl
        ws.cell(row=n, column=11, value=f"=I{n}+J{n}")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as client:
        yield client


def login(c, who):
    r = c.post("/api/auth/login", json={"email": f"{who}@sandhata.com", "password": "Project360!"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def upload(c, h, data, name="Invoice_tracker.xlsx"):
    return c.post("/api/invoices/import-tracker", headers=h,
                  files={"file": (name, data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})


@pytest.fixture(scope="module")
def first(c, monkeypatch_module):
    """Upload once with accounting.post_invoice made to fail, so any posting attempt would show."""
    from app.db import SessionLocal
    from app.integrations import accounting
    from app.models import Entity, Event

    def boom(*a, **k):
        raise AssertionError("history invoices must never be posted to Books / Xero")
    monkeypatch_module.setattr(accounting, "post_invoice", boom)
    with SessionLocal() as db:
        events_before = db.query(Event).count()
        next_no = {e.code: e.next_invoice_no for e in db.query(Entity)}
    r = upload(c, login(c, "finance"), workbook())
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        events_after = db.query(Event).count()
        next_after = {e.code: e.next_invoice_no for e in db.query(Entity)}
    return {"report": r.json(), "events": (events_before, events_after), "next_no": (next_no, next_after)}


@pytest.fixture(scope="module")
def monkeypatch_module():
    mp = pytest.MonkeyPatch()
    yield mp
    mp.undo()


def _inv(number):
    from app.db import SessionLocal
    from app.models import Invoice
    with SessionLocal() as db:
        return db.query(Invoice).filter(Invoice.number == number).one()


# ---------------------------------------------------------------- 1. the report
def test_report_counts_and_skipped_rows(first):
    rep = first["report"]
    assert rep["rows"] == 9 and rep["created"] == 3 and rep["updated"] == 0
    skipped = {s["row"]: s["reason"] for s in rep["skipped"]}
    assert set(skipped) == {5, 6, 7, 8, 9, 10}
    assert "SOWs" in skipped[9] and "PO number" in skipped[9]
    assert "Net + VAT" in skipped[10]
    assert "BU999" in skipped[5]
    assert "Unknown Company Ltd" in skipped[6]
    assert "invoice number" in skipped[7].lower()
    assert "net" in skipped[8].lower()


# ---------------------------------------------------------------- 2. fields
def test_row_fields_are_imported(first):
    a = _inv("TSTH0001")
    assert a.bill_to_name == "Vodafone Ltd" and a.bill_to_id is not None
    assert a.issue_date == date(2026, 5, 31) and a.period_from == date(2026, 5, 1) and a.period_to == date(2026, 5, 31)
    assert (a.subtotal, a.tax, a.total) == (5000, 1000, 6000)  # gross was a formula with no cached value: Net + VAT
    assert a.amount_paid == 6000 and a.paid_date == date(2026, 6, 30)
    assert a.client_reference == "TST SOW 1" and a.po_id is not None  # PO matched to the demo PO, so to its SOW
    assert a.lines[0]["rate"] == 500 and a.lines[0]["quantity"] == 10 and a.lines[0]["unit"] == "days"
    b = _inv("TSTH0002")
    assert b.bill_to_name == "Vodafone Procurement Company S.a r.l." and b.tax == 0 and b.subtotal == 1234.56
    assert b.po_id is None and b.client_reference == "TST note 2"
    from app.db import SessionLocal
    from app.models import Account, Project
    with SessionLocal() as db:
        assert db.get(Account, db.get(Project, _inv("TSTH0003").project_id).account_id).bu_id == "BU901"


def test_receivables_use_the_balance_due(first):
    from app.db import SessionLocal
    from app.services import report_service
    with SessionLocal() as db:
        items = {x["number"]: x for x in report_service.receivables(db)["invoices"]}
    assert items["TSTH0002"]["balance_due"] == 1000 and items["TSTH0003"]["balance_due"] == 960
    assert "TSTH0001" not in items  # paid


def test_due_date_from_payment_terms(first):
    from datetime import timedelta

    from app.db import SessionLocal
    from app.models import Entity
    inv = _inv("TSTH0003")
    with SessionLocal() as db:
        terms = db.query(Entity).filter(Entity.code == inv.entity_code).one().payment_terms_days
    assert inv.due_date == inv.issue_date + timedelta(days=terms)


def test_sow_is_reported_and_matches_currency(first):
    from app.db import SessionLocal
    from app.models import PurchaseOrder, Sow
    done = {x["number"]: x for x in first["report"]["imported"]}
    with SessionLocal() as db:
        demo_sow = db.get(Sow, db.query(PurchaseOrder).filter(PurchaseOrder.po_number == DEMO_PO).one().sow_id)
        vpc_sow = db.get(Sow, _inv("TSTH0002").sow_id)
    assert done["TSTH0001"]["sow_number"] == demo_sow.number and done["TSTH0001"]["action"] == "created"
    assert done["TSTH0002"]["sow_number"] == vpc_sow.number and vpc_sow.bill_to_id == _inv("TSTH0002").bill_to_id
    assert {_inv(n).currency for n in IMPORTED} == {"GBP"}


def test_paid_total_in_the_database(first):
    from app.db import SessionLocal
    from app.models import Invoice
    with SessionLocal() as db:
        invs = db.query(Invoice).filter(Invoice.number.in_(IMPORTED)).all()
        assert round(sum(i.amount_paid or 0 for i in invs), 2) == FILE_TOTALS["paid"]


def test_reupload_updates_by_invoice_number(c, first):
    rows = [list(r) for r in ROWS[:3]]
    rows[1][11] = 1234.56  # TSTH0002 now fully paid
    rows.append(row("BU901", "TSTH0009", "Vodafone Procurement Company S.a r.l.", 50, 0, 50, on=date(2026, 4, 30),
                    start=date(2026, 4, 1), end=date(2026, 4, 30)))  # a new one in the same file
    r = upload(c, login(c, "finance"), workbook(rows))
    assert r.status_code == 200, r.text
    rep = r.json()
    assert rep["created"] == 1 and rep["updated"] == 3 and rep["skipped"] == []
    b = _inv("TSTH0002")
    assert b.status == "Paid" and b.amount_paid == 1234.56 and b.balance_due == 0
    from app.db import SessionLocal
    from app.models import Invoice
    with SessionLocal() as db:
        assert db.query(Invoice).filter(Invoice.number.in_(IMPORTED | {"TSTH0009"})).count() == 4


def test_reupload_does_not_unpay_a_paid_invoice(c, first):
    r = upload(c, login(c, "finance"), workbook([ROWS[1]], ()))  # the older file: TSTH0002 part paid
    assert r.json()["updated"] == 1
    b = _inv("TSTH0002")
    assert b.status == "Paid" and b.amount_paid == 1234.56 and b.balance_due == 0


def test_invoice_raised_in_project360_is_not_overwritten(c, first):
    from app.db import SessionLocal
    from app.models import Invoice
    with SessionLocal() as db:
        own = db.query(Invoice).filter(Invoice.number.isnot(None), Invoice.kind != "History").first()
    if own is None:
        pytest.skip("no numbered invoice in the demo data")
    r = upload(c, login(c, "finance"), workbook([row("BU901", own.number, "Vodafone Ltd", 1, 0, 1)], ()))
    rep = r.json()
    assert rep["created"] == rep["updated"] == 0 and rep["skipped"][0]["row"] == 2
    assert "raised in Project 360" in rep["skipped"][0]["reason"]  # no PO number: said before any SOW lookup
    assert _inv(own.number).subtotal == own.subtotal


# ---------------------------------------------------------------- 3. history, never posted
def test_history_status_and_balance(first):
    a, c3 = _inv("TSTH0001"), _inv("TSTH0003")
    for inv in (a, c3):
        assert inv.kind == "History" and inv.accounting_id is None and inv.accounting_system is None
    assert a.status == "Paid" and a.balance_due == 0
    assert c3.status == "Submitted" and c3.balance_due == 960 and c3.amount_paid is None


def test_no_posting_no_events_no_numbering(first):
    before, after = first["events"]
    assert before == after
    assert first["next_no"][0] == first["next_no"][1]


def test_history_invoice_cannot_be_posted(c, first):
    from fastapi import HTTPException

    from app.db import SessionLocal
    from app.models import Invoice, User
    from app.services import invoice_service
    with SessionLocal() as db:
        inv = db.query(Invoice).filter(Invoice.number == "TSTH0003").one()
        inv.status = "Draft"  # even if someone moved it back, it must not reach Books / Xero
        with pytest.raises(HTTPException):
            invoice_service.post_to_accounting(db, inv, db.query(User).filter(User.role == "finance").first())
        db.rollback()


# ---------------------------------------------------------------- 4. totals
def test_totals_equal_the_file(first):
    tot = first["report"]["totals"]
    assert tot == {"GBP": FILE_TOTALS}
    from app.db import SessionLocal
    from app.models import Invoice
    with SessionLocal() as db:
        invs = db.query(Invoice).filter(Invoice.number.in_(IMPORTED)).all()
        assert round(sum(i.subtotal for i in invs), 2) == FILE_TOTALS["net"]
        assert round(sum(i.tax for i in invs), 2) == FILE_TOTALS["vat"]
        assert round(sum(i.total for i in invs), 2) == FILE_TOTALS["gross"]


# ---------------------------------------------------------------- 5. register export
def test_register_export_lists_imported_invoices_in_the_same_layout(c, first):
    h = login(c, "finance")
    r = c.get("/api/exports/invoice-register.xlsx?date_from=2026-05-31&date_to=2026-05-31", headers=h)
    assert r.status_code == 200
    ws = load_workbook(io.BytesIO(r.content)).active
    head = [x.value for x in ws[1]]
    assert head[:15] == HEADERS
    got = {x[1]: x for x in ws.iter_rows(min_row=2, values_only=True) if x[1] in IMPORTED}
    assert set(got) == IMPORTED
    a = got["TSTH0001"]
    assert a[0] == "BU901" and a[2] == "Vodafone Ltd" and a[6] == 500 and a[7] == 10
    assert (a[8], a[9]) == (5000, 1000) and str(a[10]).startswith("=I") and a[13] == "TST SOW 1" and a[14] == DEMO_PO
    assert a[11] == 6000  # Gross is the template's =Net+VAT formula; the JSON register carries the value
    js = {x["Invoice Number"]: x for x in c.get("/api/reports/invoice-register?date_from=2026-05-31&date_to=2026-05-31", headers=h).json()}
    assert js["TSTH0001"]["Gross Invoice Amount"] == 6000 and js["TSTH0003"]["Gross Invoice Amount"] == 960
    b = got["TSTH0002"]
    assert b[2] == "Vodafone Procurement Company S.a r.l." and b[13] == "TST note 2" and b[14] == "TST-PO-777"
    c3 = got["TSTH0003"]
    assert c3[13] == "TST note 3" and c3[14] == RD_PO
    assert c3[6] is None and c3[7] is None and c3[11] is None and (c3[8], c3[9]) == (800, 160)


# ---------------------------------------------------------------- 6. finance only, audited
@pytest.mark.parametrize("who", ["sowlead", "cfo", "sales"])
def test_only_finance_can_upload(c, who):
    assert upload(c, login(c, who), workbook()).status_code == 403


def test_upload_is_audited(first):
    from app.db import SessionLocal
    from app.models import AuditLog
    with SessionLocal() as db:
        log = db.query(AuditLog).filter(AuditLog.entity == "InvoiceTracker").order_by(AuditLog.id).first()
    assert log is not None and log.action == "upload"
    assert log.detail["file"] == "Invoice_tracker.xlsx" and log.detail["created"] == 3 and log.detail["skipped"] == 6


def test_large_file_is_rejected(c):
    r = upload(c, login(c, "finance"), b"0" * (10 * 1024 * 1024 + 1))
    assert r.status_code == 413 and "10 MB" in r.json()["detail"]


def test_history_is_left_out_of_payment_sync(first, monkeypatch):
    from app.db import SessionLocal
    from app.integrations import accounting
    from app.services import invoice_service
    asked = []
    monkeypatch.setattr(accounting, "invoice_status", lambda db, inv: asked.append(inv.number) or {"status": "sent", "paid": False})
    with SessionLocal() as db:
        invoice_service.sync_payments(db)
        db.rollback()
    assert not set(asked) & IMPORTED


# ---------------------------------------------------------------- review: the same month billed twice
def _guard_setup(db):
    from app.models import Account, Invoice, Reconciliation, Sow
    vf = db.query(Account).filter(Account.bu_id == "BU901").one()
    sow = db.get(Sow, db.query(PurchaseOrder_()).filter_by(po_number=DEMO_PO).one().sow_id)
    other = db.get(Sow, db.query(PurchaseOrder_()).filter_by(po_number=RD_PO).one().sow_id)
    rec = db.query(Reconciliation).filter(Reconciliation.account_id == vf.id, Reconciliation.month == "2026-11").one()
    rec.status = "Approved"
    # billed in the tracker across two months (period None), filed under another SOW of the account
    db.add(Invoice(number="TSTH-GUARD", sow_id=other.id, project_id=other.project_id, kind="History", currency="GBP", entity_code="UK",
                   subtotal=10, tax=2, total=12, status="Submitted", lines=[], period_from=date(2026, 10, 15), period_to=date(2026, 11, 14)))
    db.flush()
    return vf, sow


def PurchaseOrder_():
    from app.models import PurchaseOrder
    return PurchaseOrder


def test_month_billed_in_the_tracker_cannot_be_invoiced_again(first):
    from fastapi import HTTPException

    from app.db import SessionLocal
    from app.models import User
    from app.services import invoice_service
    with SessionLocal() as db:
        vf, sow = _guard_setup(db)
        fin = db.query(User).filter(User.role == "finance").first()
        pmo = db.query(User).filter(User.role == "pmo").first()
        with pytest.raises(HTTPException) as e:
            invoice_service.invoice_month(db, sow, "2026-11", fin)
        assert e.value.status_code == 400 and "already billed in the invoice tracker as TSTH-GUARD" in e.value.detail
        with pytest.raises(HTTPException) as e:
            invoice_service.invoice_month(db, sow, "2026-11", pmo, history_override_reason="client asked")
        assert e.value.status_code == 403
        inv = invoice_service.invoice_month(db, sow, "2026-11", fin, override_reason="PO pending", history_override_reason="tracker row was a credit")
        assert "TSTH-GUARD" in inv.override_reason and "tracker row was a credit" in inv.override_reason
        db.rollback()


def test_tracker_override_does_not_waive_the_po_check(first):
    from fastapi import HTTPException

    from app.db import SessionLocal
    from app.models import PurchaseOrder, User
    from app.services import invoice_service
    with SessionLocal() as db:
        vf, sow = _guard_setup(db)
        for po in db.query(PurchaseOrder).filter(PurchaseOrder.sow_id == sow.id):
            po.status = "Requested"  # no received PO on this SOW
        db.flush()
        fin = db.query(User).filter(User.role == "finance").first()
        with pytest.raises(HTTPException) as e:
            invoice_service.invoice_month(db, sow, "2026-11", fin, history_override_reason="tracker row was a credit")
        assert e.value.status_code == 400 and "No received PO" in e.value.detail
        inv = invoice_service.invoice_month(db, sow, "2026-11", fin, override_reason="PO on its way",
                                            history_override_reason="tracker row was a credit")
        assert inv.po_id is None and "PO on its way" in inv.override_reason and "TSTH-GUARD" in inv.override_reason
        db.rollback()


def test_month_billed_in_the_tracker_is_not_unbilled_wip(first):
    from app.db import SessionLocal
    from app.models import Project
    from app.services import report_service
    with SessionLocal() as db:
        from app.models import Account
        vf = db.query(Account).filter(Account.bu_id == "BU901").one()
        vf_projects = {p.id for p in db.query(Project).filter(Project.account_id == vf.id)}
        before = [r for r in report_service._wip_rows(db) if r[0] in vf_projects and r[1] == "2026-11"]
        _guard_setup(db)
        after = [r for r in report_service._wip_rows(db) if r[0] in vf_projects and r[1] == "2026-11"]
        db.rollback()
    assert before and not after


def test_not_a_workbook_is_rejected(c):
    r = upload(c, login(c, "finance"), b"not a spreadsheet", "x.xlsx")
    assert r.status_code == 422


def test_missing_columns_are_rejected(c):
    wb = Workbook()
    wb.active.append(["Invoice Number", "Something"])
    wb.active.append(["X1", 1])
    buf = io.BytesIO()
    wb.save(buf)
    r = upload(c, login(c, "finance"), buf.getvalue())
    assert r.status_code == 422 and "BU ID" in r.json()["detail"]
