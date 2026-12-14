"""Shared helpers for role-based access (story #3): crud_router read_roles/strip and the cost-visibility rule."""
from types import SimpleNamespace

from app.security import can_see_cost, strip_cost


def u(role):
    return SimpleNamespace(role=role)


def test_cost_is_visible_to_finance_management_pmo_and_admin_only():
    assert [r for r in ("admin", "finance", "management", "pmo", "sales") if can_see_cost(u(r))] == ["admin", "finance", "management", "pmo"]


def test_strip_cost_removes_cost_fields_for_sales_only():
    row = {"name": "X", "cost_rate_day": 300.0, "cost_currency": "GBP", "bill_rate_day": 600.0}
    assert strip_cost(row, u("sales")) == {"name": "X", "bill_rate_day": 600.0}
    assert strip_cost(row, u("finance")) == row


def test_crud_router_read_roles_and_strip():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.db import Base, engine
    from app.models import Holiday
    from app.routers.crud import crud_router
    from app.security import current_user

    Base.metadata.create_all(engine)
    app = FastAPI()
    app.include_router(crud_router(Holiday, "/h", ["location", "day", "name"], ("pmo",), read_roles=("pmo",),
                                   strip=lambda row, user: {k: v for k, v in row.items() if k != "name"}))
    for role, code in (("sales", 403), ("pmo", 200), ("admin", 200)):
        app.dependency_overrides[current_user] = lambda role=role: SimpleNamespace(role=role)
        r = TestClient(app).get("/h")
        assert r.status_code == code
        if code == 200:
            assert all("name" not in row for row in r.json())
