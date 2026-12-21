"""Project 360 -> Zoho Books (India) / Xero (UK). The accounting system issues the legal invoice and holds
receivables; Project 360 sends a validated invoice and reads payment status back.

ACCOUNTING_MODE=mock simulates both systems; live uses the credentials in config. Xero refresh tokens rotate on
every refresh, so the current one is stored in the oauth_tokens table, never only in an environment variable."""
import uuid
from datetime import date, datetime, timedelta

import httpx
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Account, Entity, Invoice, OAuthToken, Project, PurchaseOrder, Sow
from . import zoho

SYSTEMS = {"zoho_books": "Zoho Books", "xero": "Xero"}


class AccountingError(RuntimeError):
    pass


def live() -> bool:
    return settings.accounting_mode == "live"


def system_for(db: Session, inv: Invoice) -> str | None:
    e = db.query(Entity).filter(Entity.code == inv.entity_code).first()
    s = (e.accounting_system if e else None) or "none"
    return s if s in SYSTEMS else None


# ------------------------------------------------------------------ Zoho Books
def _books(method: str, path: str, **kw) -> dict:
    if not settings.zoho_books_org_id:
        raise AccountingError("ZOHO_BOOKS_ORG_ID is not set")
    params = {"organization_id": settings.zoho_books_org_id, **kw.pop("params", {})}
    r = httpx.request(method, f"{settings.zoho_books_url}/{path}", params=params, timeout=30,
                      headers={"Authorization": f"Zoho-oauthtoken {zoho.access_token()}"}, **kw)
    data = r.json() if "json" in r.headers.get("content-type", "") else {}
    if r.status_code >= 400 or data.get("code") not in (0, None):
        raise AccountingError(f"Zoho Books {path}: {data.get('message') or r.text[:300]}")
    return data


def _books_customer(db: Session, acc) -> str:
    """acc: the bill-to company if the invoice has one, else the account. Either keeps its Books contact id."""
    if acc.books_customer_id:
        return acc.books_customer_id
    found = _books("GET", "contacts", params={"contact_name": acc.name}).get("contacts", [])
    cid = found[0]["contact_id"] if found else _books("POST", "contacts", json={
        "contact_name": acc.name, "company_name": acc.name, "contact_type": "customer"})["contact"]["contact_id"]
    acc.books_customer_id = cid
    return cid


def _books_post(db: Session, inv: Invoice, acc: Account, ent: Entity, reference: str) -> dict:
    cid = _books_customer(db, acc)
    tax_code = _tax_code(db, inv, ent)
    lines = [{"name": (ln["description"] or "Services")[:100], "description": ln["description"], "rate": ln["rate"],
              "quantity": ln.get("quantity", 1), **({"tax_id": tax_code} if tax_code else {})}
             for ln in inv.lines]
    body = {"customer_id": cid, "reference_number": reference[:100], "date": date.today().isoformat(),
            "payment_terms": ent.payment_terms_days, "line_items": lines,
            "notes": f"Project 360 invoice {inv.id} · {inv.kind} {inv.period or ''}".strip()}
    params = {}
    if inv.number:  # keep the client's invoice number (e.g. VF2026113001) instead of Books' auto number
        body["invoice_number"], params["ignore_auto_number_generation"] = inv.number, "true"
    out = _books("POST", "invoices", json=body, params=params)["invoice"]
    return {"id": out["invoice_id"], "number": out.get("invoice_number"), "status": out.get("status", "draft")}


def _books_status(inv: Invoice) -> dict:
    out = _books("GET", f"invoices/{inv.accounting_id}")["invoice"]
    return {"status": out.get("status"), "paid": out.get("status") == "paid", "void": out.get("status") == "void",
            "balance": out.get("balance"), "total": out.get("total"),
            "paid_date": out.get("last_payment_date") or None}


# ------------------------------------------------------------------ Xero
XERO_TOKEN_URL = "https://identity.xero.com/connect/token"  # noqa: S105  # an endpoint URL, not a secret
XERO_API = "https://api.xero.com/api.xro/2.0"


def _xero_token(db: Session) -> str:
    tok = db.query(OAuthToken).filter(OAuthToken.provider == "xero").first()
    if tok and tok.access_token and tok.expires_at and tok.expires_at > datetime.utcnow() + timedelta(minutes=2):
        return tok.access_token
    if not (settings.xero_client_id and settings.xero_client_secret):
        raise AccountingError("XERO_CLIENT_ID / XERO_CLIENT_SECRET are not set")
    if settings.xero_auth == "custom_connection":
        data = {"grant_type": "client_credentials", "scope": "accounting.transactions accounting.contacts"}
    else:
        refresh = (tok.refresh_token if tok and tok.refresh_token else None) or settings.xero_refresh_token
        if not refresh:
            raise AccountingError("No Xero refresh token. Set XERO_REFRESH_TOKEN once; rotated tokens are then kept in the database.")
        data = {"grant_type": "refresh_token", "refresh_token": refresh}
    r = httpx.post(XERO_TOKEN_URL, data=data, auth=(settings.xero_client_id, settings.xero_client_secret), timeout=20)
    body = r.json() if "json" in r.headers.get("content-type", "") else {}
    if r.status_code >= 400 or "access_token" not in body:
        raise AccountingError(f"Xero token error: {body.get('error') or r.text[:200]}")
    if not tok:
        tok = OAuthToken(provider="xero")
        db.add(tok)
    tok.access_token = body["access_token"]
    tok.expires_at = datetime.utcnow() + timedelta(seconds=int(body.get("expires_in", 1800)))
    if body.get("refresh_token"):
        tok.refresh_token = body["refresh_token"]  # rotation: the old refresh token is now dead
    db.flush()
    return tok.access_token


def _xero(db: Session, method: str, path: str, **kw) -> dict:
    headers = {"Authorization": f"Bearer {_xero_token(db)}", "Accept": "application/json"}
    if settings.xero_tenant_id:
        headers["xero-tenant-id"] = settings.xero_tenant_id
    r = httpx.request(method, f"{XERO_API}/{path}", headers=headers, timeout=30, **kw)
    if r.status_code >= 400:
        raise AccountingError(f"Xero {path} failed ({r.status_code}): {r.text[:300]}")
    return r.json()


def _tax_code(db: Session, inv: Invoice, ent: Entity) -> str | None:
    from ..models import BillToCompany
    bt = db.get(BillToCompany, inv.bill_to_id) if inv.bill_to_id else None
    if bt and bt.tax_treatment and bt.tax_treatment != "standard":
        return bt.accounting_tax_code  # e.g. the zero-rated / reverse-charge code; None lets the ledger default apply
    return (bt.accounting_tax_code if bt and bt.accounting_tax_code else None) or ent.accounting_tax_code


def _xero_contact(db: Session, acc) -> str:
    if acc.xero_contact_id:
        return acc.xero_contact_id
    safe = acc.name.replace('"', '')
    found = _xero(db, "GET", "Contacts", params={"where": f'Name=="{safe}"'}).get("Contacts", [])
    cid = found[0]["ContactID"] if found else _xero(db, "POST", "Contacts", json={"Contacts": [{"Name": acc.name}]})["Contacts"][0]["ContactID"]
    acc.xero_contact_id = cid
    return cid


def _xero_post(db: Session, inv: Invoice, acc: Account, ent: Entity, reference: str) -> dict:
    cid = _xero_contact(db, acc)
    tax_code = _tax_code(db, inv, ent)

    def line(ln):
        return {"Description": ln["description"], "Quantity": ln.get("quantity", 1), "UnitAmount": ln["rate"],
                "AccountCode": ent.accounting_account_code or "200", **({"TaxType": tax_code} if tax_code else {})}

    body = {"Invoices": [{"Type": "ACCREC", "Contact": {"ContactID": cid}, "Date": date.today().isoformat(),
                          **({"InvoiceNumber": inv.number} if inv.number else {}),
                          "DueDate": (date.today() + timedelta(days=ent.payment_terms_days)).isoformat(), "Reference": reference[:255],
                          "CurrencyCode": inv.currency, "LineAmountTypes": "Exclusive", "Status": "DRAFT",
                          "LineItems": [line(ln) for ln in inv.lines]}]}
    out = _xero(db, "POST", "Invoices", json=body)["Invoices"][0]
    return {"id": out["InvoiceID"], "number": out.get("InvoiceNumber"), "status": out.get("Status", "DRAFT")}


def _xero_date(v):
    if not v:
        return None
    if isinstance(v, str) and v.startswith("/Date("):
        return datetime.utcfromtimestamp(int(v[6:19]) / 1000).date().isoformat()
    return str(v)[:10]


def _xero_status(db: Session, inv: Invoice) -> dict:
    out = _xero(db, "GET", f"Invoices/{inv.accounting_id}")["Invoices"][0]
    return {"status": out.get("Status"), "paid": out.get("Status") == "PAID", "void": out.get("Status") in ("VOIDED", "DELETED"),
            "balance": out.get("AmountDue"), "total": out.get("Total"), "paid_date": _xero_date(out.get("FullyPaidOnDate"))}


# ------------------------------------------------------------------ public API
def post_invoice(db: Session, inv: Invoice) -> dict:
    system = system_for(db, inv)
    if not system:
        raise AccountingError(f"No accounting system is set for billing entity {inv.entity_code} (Admin → Billing entities)")
    from ..models import BillToCompany
    sow = db.get(Sow, inv.sow_id)
    acc = (db.get(BillToCompany, inv.bill_to_id) if inv.bill_to_id else None) or db.get(Account, db.get(Project, inv.project_id).account_id)
    ent = db.query(Entity).filter(Entity.code == inv.entity_code).first()
    po = db.get(PurchaseOrder, inv.po_id) if inv.po_id else None
    reference = " · ".join(x for x in [sow.number, f"PO {po.po_number}" if po and po.po_number else None, inv.period] if x)
    if not live():
        n = db.query(Invoice).filter(Invoice.accounting_system == system).count() + 1
        res = {"id": f"mock-{system}-{uuid.uuid4().hex[:10]}", "status": "draft",
               "number": inv.number or f"{'BK' if system == 'zoho_books' else 'XR'}-INV-{n:05d}"}
    else:
        res = (_books_post if system == "zoho_books" else _xero_post)(db, inv, acc, ent, reference)
    inv.accounting_system, inv.accounting_id, inv.accounting_number = system, res["id"], res["number"]
    inv.accounting_status, inv.posted_at, inv.balance_due = res["status"], datetime.utcnow(), inv.total
    return {"system": SYSTEMS[system], **res}


def invoice_status(db: Session, inv: Invoice) -> dict:
    if not live():  # simulation: an invoice submitted more than 20 days ago has been paid
        paid = bool(inv.issue_date and (date.today() - inv.issue_date).days > 20)
        return {"status": "paid" if paid else "sent", "paid": paid, "void": False, "balance": 0 if paid else inv.total,
                "total": inv.total, "paid_date": (inv.issue_date + timedelta(days=18)).isoformat() if paid else None}
    return _books_status(inv) if inv.accounting_system == "zoho_books" else _xero_status(db, inv)
