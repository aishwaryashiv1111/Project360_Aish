"""Zoho CRM -> Project 360. Deals stay in Zoho CRM; Closed-Won deals (and their accounts) are synced in and
handed to the PMO automatically. ZOHO_CRM_MODE=mock uses fixtures so the flow can be tried without credentials."""
from datetime import date, datetime

import httpx
from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Account, Deal, IntegrationRun, PmoIntake, User
from ..services import crm_service, events
from ..services.common import parse_date
from . import zoho

STAGE_MAP = {
    "qualification": "Qualification", "needs analysis": "Needs Analysis", "value proposition": "Proposal",
    "id. decision makers": "Needs Analysis", "identify decision makers": "Needs Analysis", "perception analysis": "Needs Analysis",
    "proposal/price quote": "Proposal", "proposal": "Proposal", "negotiation/review": "Negotiation", "negotiation": "Negotiation",
    "closed won": "Closed-Won", "closed-won": "Closed-Won", "closed lost": "Closed-Lost", "closed-lost": "Closed-Lost",
    "closed lost to competition": "Closed-Lost",
}

MOCK_DEALS = [
    {"id": "zcrm_mock_101", "Deal_Name": "Rail operations API platform", "Stage": "Closed Won", "Amount": 180000, "Currency": "GBP",
     "Closing_Date": "2026-12-04", "Account_Name": {"id": "zcrm_acc_201", "name": "Meridian Rail"}, "Owner": {"email": "accounthead@sandhata.com"},
     "Service_Line": "Integration", "Contact_Name": {"name": "Head of Digital"}, "Description": "Synced from Zoho CRM (demo)"},
    {"id": "zcrm_mock_102", "Deal_Name": "Claims automation pilot", "Stage": "Closed Won", "Amount": 95000, "Currency": "USD",
     "Closing_Date": "2026-12-06", "Account_Name": {"id": "zcrm_acc_202", "name": "Arcadia Insurance"}, "Owner": {"email": "accounthead@sandhata.com"},
     "Service_Line": "Agentic Operations and Automation", "Contact_Name": {"name": "VP Quality Engineering"}},
    {"id": "zcrm_mock_103", "Deal_Name": "Cloud landing zone", "Stage": "Negotiation/Review", "Amount": 240000, "Currency": "GBP",
     "Closing_Date": "2027-01-30", "Account_Name": {"id": "zcrm_acc_201", "name": "Meridian Rail"}, "Owner": {"email": "sales@sandhata.com"},
     "Service_Line": "DevSecOps and Cloud"},
]
MOCK_ACCOUNTS = {"zcrm_acc_201": {"id": "zcrm_acc_201", "Account_Name": "Meridian Rail", "Industry": "Transport", "Billing_Country": "United Kingdom",
                                  "Website": "https://meridianrail.example"},
                 "zcrm_acc_202": {"id": "zcrm_acc_202", "Account_Name": "Arcadia Insurance", "Industry": "Insurance", "Billing_Country": "United States"}}


def live() -> bool:
    return settings.zoho_crm_mode == "live"


def _get(path: str, params: dict | None = None) -> dict:
    r = httpx.get(f"{settings.zoho_crm_url}/crm/v8/{path}", params=params, timeout=30,
                  headers={"Authorization": f"Zoho-oauthtoken {zoho.access_token()}"})
    if r.status_code == 204:
        return {"data": []}
    if r.status_code >= 400:
        raise zoho.ZohoError(f"Zoho CRM {path} failed ({r.status_code}): {r.text[:300]}")
    return r.json()


def fetch_deals(stage: str = "Closed Won") -> list[dict]:
    if not live():
        return MOCK_DEALS
    rows, page = [], 1
    while True:
        data = _get("Deals/search", {"criteria": f"(Stage:equals:{stage})", "page": page, "per_page": 200})
        rows += data.get("data", [])
        if not (data.get("info") or {}).get("more_records"):
            return rows
        page += 1


def fetch_deal(deal_id: str) -> dict:
    if not live():
        d = next((x for x in MOCK_DEALS if x["id"] == deal_id), None)
        if not d:
            raise HTTPException(404, "Unknown Zoho CRM deal")
        return d
    data = _get(f"Deals/{deal_id}").get("data") or []
    if not data:
        raise HTTPException(404, "Zoho CRM deal not found")
    return data[0]


def fetch_account(account_id: str) -> dict:
    if not live():
        return MOCK_ACCOUNTS.get(account_id, {"id": account_id})
    data = _get(f"Accounts/{account_id}").get("data") or []
    return data[0] if data else {"id": account_id}


def _account(db: Session, ref: dict | None) -> Account | None:
    if not ref:
        return None
    zid, name = str(ref.get("id") or ""), ref.get("name")
    acc = db.query(Account).filter(Account.zoho_id == zid).first() if zid else None
    if not acc and name:
        from ..routers.crm import normalise
        target = normalise(name)
        acc = next((a for a in db.query(Account) if normalise(a.name) == target), None)
    zacc = fetch_account(zid) if zid else {}
    if not acc:
        acc = Account(name=zacc.get("Account_Name") or name, entity_code="UK")
        db.add(acc)
    acc.zoho_id = zid or acc.zoho_id
    acc.industry = acc.industry or zacc.get("Industry")
    acc.country = acc.country or zacc.get("Billing_Country")
    acc.website = acc.website or zacc.get("Website")
    db.flush()
    return acc


def upsert_deal(db: Session, z: dict) -> dict:
    """Create or update one deal from Zoho CRM; Closed-Won hands it to the PMO (once)."""
    acc = _account(db, z.get("Account_Name"))
    if not acc:
        return {"zoho_id": z.get("id"), "result": "skipped", "reason": "no account on the Zoho deal"}
    deal = db.query(Deal).filter(Deal.zoho_id == str(z["id"])).first()
    created = deal is None
    owner_email = ((z.get("Owner") or {}).get("email") or "").lower()
    owner = db.query(User).filter(User.email == owner_email).first() if owner_email else None
    if created:
        deal = Deal(zoho_id=str(z["id"]), account_id=acc.id, name=z.get("Deal_Name") or "Untitled deal", stage="Qualification", probability=10)
        db.add(deal)
    deal.crm_source = "zoho_crm"
    deal.name = z.get("Deal_Name") or deal.name
    deal.account_id = acc.id
    deal.amount = float(z.get("Amount") or deal.amount or 0)
    deal.currency = z.get("Currency") or deal.currency or "GBP"
    deal.expected_close = parse_date(z.get("Closing_Date")) or deal.expected_close
    deal.description = z.get("Description") or deal.description
    deal.client_requester = (z.get("Contact_Name") or {}).get("name") or deal.client_requester
    deal.service_line = z.get("Service_Line") or deal.service_line
    deal.owner_id = owner.id if owner else deal.owner_id
    if owner and owner.role == "sales" and not acc.account_head_id:
        acc.account_head_id = owner.id
    deal.account_head_id = deal.account_head_id or acc.account_head_id or (owner.id if owner else None)
    db.flush()
    stage = STAGE_MAP.get((z.get("Stage") or "").lower(), deal.stage)
    result = "created" if created else "updated"
    deal.crm_sync_error = None
    if stage != deal.stage:
        try:
            crm_service.change_stage(db, deal, stage, None)
            if stage == "Closed-Won":
                result = "handed to PMO"
        except HTTPException as e:  # e.g. Closed-Won without an Account Head: keep it visible as an exception
            deal.crm_sync_error = str(e.detail)[:300]
            result = "needs attention"
    return {"zoho_id": deal.zoho_id, "deal_id": deal.id, "deal": deal.name, "stage": deal.stage, "result": result,
            "error": deal.crm_sync_error}


def sync(db: Session, include_open: bool = True) -> dict:
    deals = fetch_deals("Closed Won")
    if include_open and live():
        for st in ("Negotiation/Review", "Proposal/Price Quote", "Value Proposition", "Needs Analysis", "Qualification"):
            deals += fetch_deals(st)
    results = [upsert_deal(db, z) for z in deals]
    summary = {"mode": settings.zoho_crm_mode, "deals": len(results),
               "handed_to_pmo": sum(1 for r in results if r["result"] == "handed to PMO"),
               "needs_attention": [r for r in results if r["result"] == "needs attention"],
               "at": datetime.utcnow().isoformat()}
    db.add(IntegrationRun(integration="zoho_crm", mode=settings.zoho_crm_mode, status="success",
                          detail={k: v for k, v in summary.items() if k != "needs_attention"} | {"needs_attention": len(summary["needs_attention"])}))
    events.emit(db, "crm.synced", {k: v for k, v in summary.items() if k != "needs_attention"})
    return {**summary, "results": results}
