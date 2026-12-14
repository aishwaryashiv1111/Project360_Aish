import csv
import difflib
import io
import re

from fastapi import APIRouter, Body, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import DEAL_STAGES, STAGE_PROBABILITY, Account, Activity, Contact, Deal, PmoIntake, Project, User
from ..security import audit, current_user, require
from ..services import crm_service
from ..services.common import get_or_404, parse_date
from .crud import apply, coerce

router = APIRouter(prefix="/crm", tags=["crm"])
FINANCE_FIELDS = ["bu_id", "short_code", "invoice_prefix", "invoice_number_format", "invoice_needs_client_confirmation"]  # Project 360 billing fields (invoice register, client confirmation)
ACCOUNT_FIELDS = ["name", "industry", "country", "website", "account_head_id", "entity_code", "procurement_system", "zoho_id"] + FINANCE_FIELDS
DEAL_FIELDS = ["name", "account_id", "deal_type", "amount", "currency", "expected_close", "owner_id", "account_head_id",
               "client_requester", "description", "zoho_id", "service_line"]


# When Zoho CRM is the source of truth, Project 360 holds a read-only mirror of accounts, contacts and deals.
ACCOUNT_LOCAL_FIELDS = ["entity_code", "procurement_system"] + FINANCE_FIELDS  # not in Zoho CRM: owned here (Account Head = Zoho owner)
CONTACT_LOCAL_FIELDS = ["whatsapp_opt_in", "do_not_record"]  # consent flags used by the dialer and WhatsApp


def zoho_is_source() -> bool:
    from ..config import settings
    return settings.crm_source == "zoho_crm"


def _zoho_managed(deal: Deal | None = None):
    if zoho_is_source() or (deal is not None and deal.crm_source == "zoho_crm"):
        raise HTTPException(409, "Deals are managed in Zoho CRM and are read-only here. Make the change in Zoho CRM; it syncs in automatically.")
CONTACT_FIELDS = ["account_id", "name", "email", "phone", "title", "whatsapp_opt_in", "do_not_record"]
W = ("sales", "pmo")


def deal_dict(db: Session, d: Deal) -> dict:
    out = d.to_dict()
    out["account_name"] = d.account.name if d.account else None
    intake = db.query(PmoIntake).filter(PmoIntake.deal_id == d.id).first()
    out["intake_status"] = intake.status if intake else None
    out["project_id"] = intake.project_id if intake else None
    from ..config import settings
    out["zoho_url"] = f"{settings.zoho_crm_web_url}/tab/Potentials/{d.zoho_id}" if settings.zoho_crm_web_url and d.zoho_id else None
    return out


# ---------------- accounts
@router.get("/accounts")
def accounts(db: Session = Depends(get_db), user=Depends(current_user)):
    users = {u.id: u.name for u in db.query(User)}
    out = []
    for a in db.query(Account).order_by(Account.name):
        d = a.to_dict()
        d["account_head"] = users.get(a.account_head_id)
        d["open_deals"] = db.query(Deal).filter(Deal.account_id == a.id, Deal.stage.notin_(["Closed-Won", "Closed-Lost"])).count()
        d["projects"] = db.query(Project).filter(Project.account_id == a.id).count()
        out.append(d)
    return out


# ---------------- duplicate detection (used by the account lookup and on create)
_SUFFIXES = r"\b(ltd|limited|plc|inc|incorporated|llc|llp|pvt|private|corp|corporation|co|company|group|gmbh|sa|ag|bv|fz|fzco|fze|the)\b"


def normalise(name: str) -> str:
    n = re.sub(r"[^a-z0-9 ]", " ", (name or "").lower().replace("&", " "))
    n = re.sub(_SUFFIXES, " ", n)
    return re.sub(r"\s+", " ", n).strip()


def similar_accounts(db: Session, name: str, limit: int = 5) -> list[dict]:
    target = normalise(name)
    if not target:
        return []
    out = []
    for a in db.query(Account):
        n = normalise(a.name)
        ratio = difflib.SequenceMatcher(None, target, n).ratio()
        contains = len(target) >= 3 and (target in n.split() or n in target.split() or n.startswith(target) or target.startswith(n))
        if n == target or ratio >= 0.8 or contains:
            out.append({"id": a.id, "name": a.name, "country": a.country, "exact": n == target, "score": round(ratio, 2)})
    return sorted(out, key=lambda x: (not x["exact"], -x["score"]))[:limit]


@router.get("/accounts/similar")
def accounts_similar(name: str, db: Session = Depends(get_db), user=Depends(current_user)):
    return similar_accounts(db, name)


@router.get("/accounts/{account_id}")
def account(account_id: int, db: Session = Depends(get_db), user=Depends(current_user)):
    a = get_or_404(db, Account, account_id)
    d = a.to_dict()
    d["contacts"] = [c.to_dict() for c in a.contacts]
    d["deals"] = [deal_dict(db, x) for x in db.query(Deal).filter(Deal.account_id == a.id).order_by(Deal.id.desc())]
    d["projects"] = [p.to_dict() for p in db.query(Project).filter(Project.account_id == a.id)]
    return d


@router.post("/accounts")
def create_account(data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*W))):
    if zoho_is_source():
        raise HTTPException(409, "Accounts come from Zoho CRM. Create the account there; it syncs in automatically.")
    if not (data.get("name") or "").strip():
        raise HTTPException(422, "name is required")
    data["name"] = data["name"].strip()
    dupes = [m for m in similar_accounts(db, data["name"]) if m["exact"]]
    if dupes and not data.get("force"):
        raise HTTPException(409, f"An account named '{dupes[0]['name']}' already exists. Use it, or confirm to create a separate account.")
    if not data.get("account_head_id") and user.role == "sales":
        data["account_head_id"] = user.id
    a = Account(**coerce(Account, data, ACCOUNT_FIELDS))
    db.add(a)
    db.flush()
    audit(db, user, "create", "Account", a.id)
    db.commit()
    return a.to_dict()


@router.put("/accounts/{account_id}")
def update_account(account_id: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*W))):
    fields = ACCOUNT_LOCAL_FIELDS if zoho_is_source() else ACCOUNT_FIELDS
    a = get_or_404(db, Account, account_id)
    before = {k: getattr(a, k) for k in fields}
    apply(a, data, fields)
    changes = {k: {"from": before[k], "to": getattr(a, k)} for k in fields if getattr(a, k) != before[k]}
    audit(db, user, "update", "Account", a.id, {"changes": changes})
    db.commit()
    return a.to_dict()


# ---------------- contacts
@router.post("/contacts")
def create_contact(data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*W))):
    if zoho_is_source():
        raise HTTPException(409, "Contacts come from Zoho CRM. Add the contact there; it syncs in automatically.")
    c = Contact(**coerce(Contact, data, CONTACT_FIELDS))
    db.add(c)
    db.commit()
    return c.to_dict()


@router.put("/contacts/{cid}")
def update_contact(cid: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*W))):
    c = apply(get_or_404(db, Contact, cid), data, CONTACT_LOCAL_FIELDS if zoho_is_source() else CONTACT_FIELDS)
    db.commit()
    return c.to_dict()


@router.delete("/contacts/{cid}")
def delete_contact(cid: int, db: Session = Depends(get_db), user=Depends(require(*W))):
    if zoho_is_source():
        raise HTTPException(409, "Contacts are managed in Zoho CRM")
    db.delete(get_or_404(db, Contact, cid))
    db.commit()
    return {"ok": True}


# ---------------- deals
@router.get("/stages")
def stages(user=Depends(current_user)):
    return [{"stage": s, "probability": STAGE_PROBABILITY[s]} for s in DEAL_STAGES]


@router.get("/deals")
def deals(stage: str | None = None, account_id: int | None = None, db: Session = Depends(get_db), user=Depends(current_user)):
    q = db.query(Deal)
    if stage:
        q = q.filter(Deal.stage == stage)
    if account_id:
        q = q.filter(Deal.account_id == account_id)
    return [deal_dict(db, d) for d in q.order_by(Deal.id.desc())]


@router.get("/deals/{deal_id}")
def deal(deal_id: int, db: Session = Depends(get_db), user=Depends(current_user)):
    d = get_or_404(db, Deal, deal_id)
    out = deal_dict(db, d)
    users = {u.id: u.name for u in db.query(User)}
    out["activities"] = [{**a.to_dict(), "user": users.get(a.user_id)} for a in
                         db.query(Activity).filter(Activity.deal_id == d.id).order_by(Activity.id.desc())]
    return out


@router.post("/deals")
def create_deal(data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*W))):
    _zoho_managed()
    if not data.get("name") or not data.get("account_id"):
        raise HTTPException(422, "name and account_id are required")
    d = Deal(**coerce(Deal, data, DEAL_FIELDS))
    d.crm_source = "project360"
    d.owner_id = d.owner_id or user.id
    if not d.account_head_id:
        acc = db.get(Account, d.account_id)
        d.account_head_id = acc.account_head_id if acc else None
    db.add(d)
    db.flush()
    db.add(Activity(deal_id=d.id, kind="System", note="Deal created", user_id=user.id))
    stage = data.get("stage") or "Qualification"
    d.probability = STAGE_PROBABILITY.get(stage, 10)
    if stage != "Qualification":
        crm_service.change_stage(db, d, stage, user)
    audit(db, user, "create", "Deal", d.id)
    db.commit()
    return deal_dict(db, d)


@router.put("/deals/{deal_id}")
def update_deal(deal_id: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*W))):
    d = get_or_404(db, Deal, deal_id)
    _zoho_managed(d)
    d = apply(d, data, DEAL_FIELDS)
    if data.get("stage") and data["stage"] != d.stage:
        crm_service.change_stage(db, d, data["stage"], user)
    audit(db, user, "update", "Deal", d.id)
    db.commit()
    return deal_dict(db, d)


@router.post("/deals/{deal_id}/stage")
def set_stage(deal_id: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*W))):
    d = get_or_404(db, Deal, deal_id)
    _zoho_managed(d)
    d = crm_service.change_stage(db, d, data.get("stage"), user)
    audit(db, user, "stage", "Deal", d.id, {"stage": d.stage})
    db.commit()
    return deal_dict(db, d)


@router.post("/deals/{deal_id}/activities")
def add_activity(deal_id: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*W))):
    get_or_404(db, Deal, deal_id)
    a = Activity(deal_id=deal_id, kind=data.get("kind") or "Note", note=data.get("note") or "", user_id=user.id)
    db.add(a)
    db.commit()
    return a.to_dict()


# ---------------- Zoho CRM migration
ZOHO_STAGE_MAP = {
    "qualification": "Qualification", "needs analysis": "Needs Analysis", "value proposition": "Proposal",
    "id. decision makers": "Needs Analysis", "identify decision makers": "Needs Analysis", "perception analysis": "Needs Analysis",
    "proposal/price quote": "Proposal", "proposal": "Proposal", "negotiation/review": "Negotiation", "negotiation": "Negotiation",
    "closed won": "Closed-Won", "closed-won": "Closed-Won", "closed lost": "Closed-Lost", "closed-lost": "Closed-Lost",
    "closed lost to competition": "Closed-Lost",
}


def _g(row: dict, *names):
    low = {k.strip().lower(): v for k, v in row.items() if k}
    for n in names:
        if low.get(n.lower()) not in (None, ""):
            return low[n.lower()].strip()
    return None


@router.post("/import/zoho")
async def import_zoho(kind: str, file: UploadFile = File(...), trigger_handoff: bool = False,
                      db: Session = Depends(get_db), user=Depends(require("sales", "pmo"))):
    """Import a Zoho CRM CSV export (only when Project 360 is its own CRM). kind = accounts | contacts | deals.
    Historic Closed-Won deals do not create PMO intakes unless trigger_handoff=true."""
    if zoho_is_source():
        raise HTTPException(409, "Zoho CRM is the source of truth: data syncs in through the API, so CSV import is switched off")
    text = (await file.read()).decode("utf-8-sig", errors="replace")
    rows = list(csv.DictReader(io.StringIO(text)))
    created = updated = skipped = 0
    errors = []
    accounts_by_name = {a.name.lower(): a for a in db.query(Account)}
    for i, row in enumerate(rows, start=2):
        try:
            if kind == "accounts":
                name = _g(row, "Account Name", "Name")
                if not name:
                    skipped += 1
                    continue
                a = accounts_by_name.get(name.lower())
                fields = dict(industry=_g(row, "Industry"), country=_g(row, "Billing Country", "Country"),
                              website=_g(row, "Website"), zoho_id=_g(row, "Record Id", "Id", "ACCOUNTID"))
                if a:
                    for k, v in fields.items():
                        if v:
                            setattr(a, k, v)
                    updated += 1
                else:
                    a = Account(name=name, **fields)
                    db.add(a)
                    db.flush()
                    accounts_by_name[name.lower()] = a
                    created += 1
            elif kind == "contacts":
                acc = accounts_by_name.get((_g(row, "Account Name") or "").lower())
                name = " ".join(x for x in [_g(row, "First Name"), _g(row, "Last Name")] if x) or _g(row, "Contact Name", "Full Name")
                if not acc or not name:
                    skipped += 1
                    continue
                db.add(Contact(account_id=acc.id, name=name, email=_g(row, "Email"), phone=_g(row, "Phone", "Mobile"), title=_g(row, "Title")))
                created += 1
            elif kind == "deals":
                acc_name = _g(row, "Account Name")
                acc = accounts_by_name.get((acc_name or "").lower())
                if not acc and acc_name:
                    acc = Account(name=acc_name)
                    db.add(acc)
                    db.flush()
                    accounts_by_name[acc_name.lower()] = acc
                name = _g(row, "Deal Name", "Potential Name", "Name")
                if not acc or not name:
                    skipped += 1
                    continue
                zid = _g(row, "Record Id", "Id", "POTENTIALID")
                stage = ZOHO_STAGE_MAP.get((_g(row, "Stage") or "").lower(), "Qualification")
                d = db.query(Deal).filter(Deal.zoho_id == zid).first() if zid else None
                amount = float((_g(row, "Amount") or "0").replace(",", ""))
                close = _g(row, "Closing Date", "Close Date")
                vals = dict(name=name, account_id=acc.id, amount=amount, currency=_g(row, "Currency") or "GBP",
                            expected_close=parse_date(close) if close else None, description=_g(row, "Description"),
                            client_requester=_g(row, "Contact Name"), account_head_id=acc.account_head_id, zoho_id=zid)
                if d:
                    for k, v in vals.items():
                        setattr(d, k, v)
                    updated += 1
                else:
                    d = Deal(**vals, stage="Qualification", probability=10, owner_id=user.id)
                    db.add(d)
                    db.flush()
                    created += 1
                if stage != d.stage:
                    if stage == "Closed-Won" and not trigger_handoff:
                        d.stage, d.probability = stage, 100
                    else:
                        crm_service.change_stage(db, d, stage, user)
            else:
                raise HTTPException(422, "kind must be accounts, contacts or deals")
        except HTTPException:
            raise
        except Exception as exc:
            errors.append({"row": i, "error": str(exc)[:200]})
    audit(db, user, "import", f"zoho_{kind}", None, {"created": created, "updated": updated})
    db.commit()
    return {"kind": kind, "rows": len(rows), "created": created, "updated": updated, "skipped": skipped, "errors": errors[:50]}
