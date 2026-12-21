"""Profit-and-loss by GL account, per entity and month, read from Zoho Books (India, UAE) or Xero (UK, US).

ACCOUNTING_MODE=mock builds a ledger from Project 360's own data (invoices, staff cost) plus typical overheads,
so the C-suite reports work end to end before credentials arrive."""
import hashlib
from datetime import date

from sqlalchemy.orm import Session

from ..config import settings
from ..models import Employee, Entity
from ..services.common import month_bounds
from . import accounting


def _org(ent: Entity) -> str | None:
    return ent.accounting_org_id or (settings.zoho_books_org_id if ent.accounting_system == "zoho_books" else settings.xero_tenant_id) or None


# ------------------------------------------------------------------ Zoho Books
def _books_leaves(node, section, out):
    kids = node.get("account_transactions") or []
    if kids:
        for k in kids:
            _books_leaves(k, section, out)
    elif node.get("account_id") or node.get("account_code"):
        out.append({"account_code": str(node.get("account_code") or node.get("account_id")), "account_name": node.get("name") or "?",
                    "account_type": section, "amount": float(node.get("total") or 0)})


def books_pnl(ent: Entity, month: str) -> list[dict]:
    """GET /reports/profitandloss for one month; returns the leaf accounts with the top section as their type."""
    start, end = month_bounds(month)
    org = _org(ent)
    if not org:
        raise accounting.AccountingError(f"No Zoho Books organization id for entity {ent.code} (Admin → Billing entities)")
    old = settings.zoho_books_org_id
    settings.zoho_books_org_id = org  # _books() reads the org from settings
    try:
        data = accounting._books("GET", "reports/profitandloss", params={"from_date": start.isoformat(), "to_date": end.isoformat()})
    finally:
        settings.zoho_books_org_id = old
    out = []
    for sec in data.get("profit_and_loss", []) or []:
        _books_leaves(sec, sec.get("name") or "", out)
    return out


# ------------------------------------------------------------------ Xero
def _xero_amount(v) -> float:
    try:
        return float(str(v).replace(",", "")) if v not in (None, "") else 0.0
    except ValueError:
        return 0.0


def xero_pnl(db: Session, ent: Entity, month: str) -> list[dict]:
    """GET Reports/ProfitAndLoss for one month. Leaf rows carry the account id in the first cell's attributes."""
    start, end = month_bounds(month)
    org = _org(ent)
    old = settings.xero_tenant_id
    settings.xero_tenant_id = org or old
    try:
        rep = accounting._xero(db, "GET", "Reports/ProfitAndLoss", params={"fromDate": start.isoformat(), "toDate": end.isoformat(),
                                                                          "standardLayout": "true"})["Reports"][0]
    finally:
        settings.xero_tenant_id = old
    out = []
    for sec in rep.get("Rows", []):
        title = sec.get("Title") or ""
        for row in sec.get("Rows", []) or []:
            if row.get("RowType") != "Row":
                continue
            cells = row.get("Cells") or []
            if len(cells) < 2:
                continue
            acc = next((a.get("Value") for a in (cells[0].get("Attributes") or []) if a.get("Id") == "account"), None)
            if not acc:
                continue
            out.append({"account_code": acc, "account_name": cells[0].get("Value") or "?", "account_type": title,
                        "amount": _xero_amount(cells[1].get("Value"))})
    return out


# ------------------------------------------------------------------ mock
OVERHEADS = {  # monthly, entity currency: (account, name, type, amount) - demo scale
    "UK": [("6100", "Office rent - Reading", "Expense", 2400), ("6200", "Software subscriptions", "Expense", 1100),
           ("6300", "Travel - client sites", "Expense", 900), ("6400", "Marketing & events", "Expense", 700),
           ("6500", "Audit & accountancy fees", "Expense", 600), ("6600", "Insurance & sundry", "Expense", 350),
           ("7100", "Depreciation - IT equipment", "Expense", 300), ("7200", "Bank charges & interest", "Expense", 120)],
    "IN": [("5100", "Office rent - Chennai", "Expense", 180000), ("5200", "Software & cloud", "Expense", 95000),
           ("5300", "Local conveyance & travel", "Expense", 30000), ("5400", "Professional fees", "Expense", 40000),
           ("5500", "Electricity & maintenance", "Expense", 45000), ("5600", "Printing, stationery & admin", "Expense", 15000),
           ("5700", "Depreciation", "Expense", 30000), ("5800", "Interest on borrowings", "Expense", 8000)],
}


def mock_pnl(db: Session, ent: Entity, month: str) -> list[dict]:
    from ..services.finance_service import Ctx, entity_of, monthly_ctc
    rows = []
    # books recognise invoiced revenue plus accrued (reconciled, not yet invoiced) work at month-end
    rev = _fx_to(db, Ctx(db).p360_revenue().get((ent.code, month), 0.0), settings.reporting_currency, ent.currency) if month < date.today().strftime("%Y-%m") else 0.0
    staff = 0.0
    for e in db.query(Employee).filter(Employee.active.is_(True)):
        if entity_of(e) != ent.code or (e.employment_type or "Employee") == "Contractor":
            continue
        c = monthly_ctc(db, e, month)
        if c:
            staff += _fx_to(db, c[0], c[1], ent.currency)
    if not (rev or staff):
        return []
    jitter = 0.94 + int(hashlib.md5(f"{ent.code}{month}".encode(), usedforsecurity=False).hexdigest()[:4], 16) % 120 / 1000  # stable +-6%
    if rev:
        rows.append({"account_code": "4000", "account_name": "Consulting services income", "account_type": "Income", "amount": round(rev, 2)})
    if staff:
        rows.append({"account_code": "5000" if ent.code != "IN" else "4500", "account_name": "Salaries and employer costs",
                     "account_type": "Expense", "amount": round(staff * 1.02, 2)})
    for code, name, typ, amt in OVERHEADS.get(ent.code, []):
        rows.append({"account_code": code, "account_name": name, "account_type": typ, "amount": round(amt * jitter, 2)})
    return rows


def _fx_to(db: Session, amount: float, cur: str, target: str) -> float:
    from ..services.common import fx
    if cur == target:
        return amount
    rep = fx(db, amount, cur)  # to reporting currency
    one = fx(db, 1, target) or 1
    return rep / one


def fetch(db: Session, ent: Entity, month: str) -> tuple[str, list[dict]]:
    """(source, rows) for one entity and month."""
    if not accounting.live():
        return "mock", mock_pnl(db, ent, month)
    if ent.accounting_system == "zoho_books":
        return "zoho_books", books_pnl(ent, month)
    if ent.accounting_system == "xero":
        return "xero", xero_pnl(db, ent, month)
    return "none", []


def months_to_sync(today: date | None = None, back: int = 12) -> list[str]:
    today = today or date.today()
    y, m = today.year, today.month
    out = []
    for _ in range(back + 1):
        out.append(f"{y}-{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return sorted(out)
