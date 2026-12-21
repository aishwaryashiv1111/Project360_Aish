"""Fixes for the company code review (VibeChecker): maker-checker for everyone, safe printable documents,
no demo password in code."""
import pathlib

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.db import SessionLocal
from app.main import app
from app.models import Approval, ForecastLine, Invoice, Sow, User
from app.services import controls

PAYLOAD = '<script>alert("x")</script>'
SHORT = "<script>"  # fits a String(20) column such as forecast_lines.location


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as client:
        yield client


def login(c, who):
    r = c.post("/api/auth/login", json={"email": f"{who}@sandhata.com", "password": "Project360!"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_admin_cannot_approve_own_request(c):
    with SessionLocal() as db:
        admin = db.query(User).filter(User.role == "admin").first()
        a = controls.request(db, "rate_exception", "forecast_line", 999999, "Self-approval check", admin)
        with pytest.raises(HTTPException) as err:
            controls.decide(db, a, admin, True, None)
        assert err.value.status_code == 403
        db.rollback()


def test_admin_list_does_not_offer_own_requests(c):
    with SessionLocal() as db:
        admin = db.query(User).filter(User.role == "admin").first()
        a = controls.request(db, "rate_exception", "forecast_line", 999998, "Own request", admin)
        db.commit()
        aid = a.id
    try:
        rows = c.get("/api/approvals?status=all", headers=login(c, "admin")).json()
        assert next(r for r in rows if r["id"] == aid)["can_decide"] is False
    finally:  # leave no pending approval behind for other tests
        with SessionLocal() as db:
            db.delete(db.get(Approval, aid))
            db.commit()


def test_sow_document_escapes_values_and_blocks_scripts(c):
    with SessionLocal() as db:
        fl = db.query(ForecastLine).join(Sow, Sow.id == ForecastLine.sow_id).first()
        fid, old, fl.location = fl.id, fl.location, SHORT
        db.commit()
        sid = fl.sow_id
    try:
        r = c.get(f"/api/sows/{sid}/document", headers=login(c, "cfo"))
    finally:
        with SessionLocal() as db:
            db.get(ForecastLine, fid).location = old
            db.commit()
    assert r.status_code == 200
    assert f"<td>{SHORT}</td>" not in r.text and "<td>&lt;script&gt;</td>" in r.text
    assert "Content-Security-Policy" in r.text and "default-src 'none'" in r.text


def test_invoice_document_escapes_values_and_blocks_scripts(c):
    with SessionLocal() as db:
        inv = db.query(Invoice).first()
        iid, old = inv.id, inv.fieldglass_ref
        inv.fieldglass_ref = PAYLOAD  # String(60); period is String(7), too short for a payload
        db.commit()
    try:
        r = c.get(f"/api/invoices/{iid}/document", headers=login(c, "finance"))
    finally:
        with SessionLocal() as db:
            db.get(Invoice, iid).fieldglass_ref = old
            db.commit()
    assert r.status_code == 200
    assert PAYLOAD not in r.text and "&lt;script&gt;" in r.text
    assert "default-src 'none'" in r.text


def test_no_demo_password_in_code():
    app_dir = pathlib.Path(__file__).resolve().parents[1] / "app"
    for f in app_dir.rglob("*.py"):
        assert "Project360!" not in f.read_text(encoding="utf-8"), f


def test_demo_password_is_required(monkeypatch):
    from app.seed import demo_password
    monkeypatch.delenv("DEMO_PASSWORD", raising=False)
    with pytest.raises(RuntimeError):
        demo_password()
    monkeypatch.setenv("DEMO_PASSWORD", "long-enough")
    assert demo_password() == "long-enough"
