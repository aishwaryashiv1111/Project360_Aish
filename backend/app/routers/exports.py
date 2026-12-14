"""Client and finance outputs in their template layouts, plus the manual tracker fields behind them."""
from datetime import date

from fastapi import APIRouter, Body, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import TAX_TREATMENTS, Account, BillToCompany, Invoice, Project, Sow
from ..security import audit, require
from ..services import client_outputs as co
from ..services.common import get_or_404, parse_date
from .crud import apply, crud_router

router = APIRouter(tags=["exports"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
FIN = ("finance", "management")
PMO_FIN = ("pmo", "finance", "management")


def _xlsx(data: bytes, filename: str) -> Response:
    return Response(data, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def _d(v):
    try:
        return parse_date(v) if v else None
    except ValueError as e:
        raise HTTPException(422, str(e))


def _json(rows):
    return [{k: (v.isoformat() if isinstance(v, date) else v) for k, v in r.items()} for r in rows]


# ---------------------------------------------------------------- invoice register
@router.get("/reports/invoice-register")
def invoice_register(date_from: str | None = None, date_to: str | None = None, entity: str | None = None, drafts: bool = False,
                     db: Session = Depends(get_db), user=Depends(require(*FIN))):
    return _json(co.invoice_register_rows(db, _d(date_from), _d(date_to), entity, drafts))


@router.get("/exports/invoice-register.xlsx")
def invoice_register_xlsx(date_from: str | None = None, date_to: str | None = None, entity: str | None = None, drafts: bool = False,
                          db: Session = Depends(get_db), user=Depends(require(*FIN))):
    rows = co.invoice_register_rows(db, _d(date_from), _d(date_to), entity, drafts)
    return _xlsx(co.invoice_register_xlsx(rows), f"Invoice_tracker_{date.today():%Y%m%d}.xlsx")


# ---------------------------------------------------------------- SOW tracker
@router.get("/reports/sow-tracker")
def sow_tracker(account_id: int | None = None, db: Session = Depends(get_db), user=Depends(require(*PMO_FIN))):
    return _json(co.sow_tracker_rows(db, account_id))


@router.get("/exports/sow-tracker.xlsx")
def sow_tracker_xlsx(account_id: int | None = None, db: Session = Depends(get_db), user=Depends(require(*PMO_FIN))):
    acc = get_or_404(db, Account, account_id) if account_id else None
    name = (co.client_short(acc) if acc else "All") + "_SOW_Tracker"
    return _xlsx(co.sow_tracker_xlsx(co.sow_tracker_rows(db, account_id), acc), f"{name}_{date.today():%Y%m%d}.xlsx")


@router.post("/imports/sow-tracker")
async def import_sow_tracker(account_id: int, project_id: int | None = None, file: UploadFile = File(...),
                             db: Session = Depends(get_db), user=Depends(require("pmo", "finance"))):
    """Upload the client SOW tracker (.xlsx) for an account: rows match SOWs by Sandhata Ref, else create them on
    project_id (or the account's latest open project); PO numbers create or complete received POs."""
    from ..services import sow_tracker_import as sti
    acc = get_or_404(db, Account, account_id)
    project = None
    if project_id:
        project = get_or_404(db, Project, project_id)
        if project.account_id != acc.id:
            raise HTTPException(422, f"Project {project.code} is not on account {acc.name}")
    raw = await file.read()
    try:
        report = sti.import_tracker(db, raw, acc, project, user)
    except sti.TrackerError as e:
        db.rollback()
        raise HTTPException(422, str(e))
    audit(db, user, "import", "SowTracker", acc.id,
          {"file": file.filename, "project_id": project.id if project else None, "rows": report["rows"], "created": report["created"],
           "updated": report["updated"], "unchanged": report["unchanged"], "skipped": len(report["skipped"]),
           "sows": [(x["ref"], x["result"]) for x in report["sows"] if x["result"] != "unchanged"]})
    for x in report["sows"]:
        if x["result"] != "unchanged":
            audit(db, user, "create" if x["result"] == "created" else "update", "Sow", x["sow_id"],
                  {"source": "SOW tracker import", "changed": x["changed"]})
    db.commit()
    return report


TRACKER_FIELDS = ["client_division", "procurement_route", "client_ref", "client_manager", "client_po_contact", "spoc_id", "bill_to_id",
                  "cap_by_milestone", "fy_label", "sent_on", "portal_raised_on", "portal_reviewed_on", "portal_accepted_on",
                  "portal_approved_on", "tracker_status"]


@router.put("/sows/{sow_id}/tracker")
def update_tracker(sow_id: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require("pmo", "finance"))):
    """Commercial tracker fields stay editable after signature: they describe the paperwork, not the contract."""
    s = get_or_404(db, Sow, sow_id)
    if data.get("tracker_status") not in (None, "", "Open", "Closed"):
        raise HTTPException(422, "SOW status is Open or Closed, or empty to work it out from the PO")
    if data.get("procurement_route") not in (None, "", "Fieldglass", "Ariba", "Oracle", "Email", "Intermediary", "Direct"):
        raise HTTPException(422, "Procurement route is Fieldglass, Ariba, Oracle, Email, Intermediary or Direct")
    if data.get("bill_to_id"):
        bt = get_or_404(db, BillToCompany, int(data["bill_to_id"]))
        from ..models import Project
        if bt.account_id != db.get(Project, s.project_id).account_id:
            raise HTTPException(422, "That bill-to company belongs to another account")
    apply(s, data, TRACKER_FIELDS)
    audit(db, user, "update", "Sow", s.id, {"tracker": sorted(k for k in data if k in TRACKER_FIELDS)})
    db.commit()
    return {**s.to_dict(), "fy": co.fy_label(s)}


@router.post("/sows/{sow_id}/status-notes")
def add_status_note(sow_id: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require("pmo", "finance"))):
    s = get_or_404(db, Sow, sow_id)
    text = (data.get("text") or "").strip()
    if not text:
        raise HTTPException(422, "Write the status update")
    on = _d(data.get("on")) or date.today()
    s.status_notes = list(s.status_notes or []) + [{"on": on.isoformat(), "by": user.name, "text": text}]
    db.commit()
    return s.status_notes


# ---------------------------------------------------------------- client timesheet pack (e.g. Vodafone TRE)
@router.get("/sows/{sow_id}/timesheet-pack")
def timesheet_pack(sow_id: int, month: str = Query(..., pattern=r"^\d{4}-\d{2}$"), db: Session = Depends(get_db),
                   user=Depends(require(*PMO_FIN))):
    return co.timesheet_pack(db, get_or_404(db, Sow, sow_id), month)


@router.get("/exports/timesheet-pack.xlsx")
def timesheet_pack_xlsx(sow_id: int, month: str = Query(..., pattern=r"^\d{4}-\d{2}$"), db: Session = Depends(get_db),
                        user=Depends(require(*PMO_FIN))):
    s = get_or_404(db, Sow, sow_id)
    from ..models import Project
    acc = db.get(Account, db.get(Project, s.project_id).account_id)
    y, m = month.split("-")
    label = date(int(y), int(m), 1).strftime("%b%y")
    return _xlsx(co.timesheet_pack_xlsx(co.timesheet_pack(db, s, month)),
                 f"{co.client_short(acc)}_Sandhata_{s.client_division or s.number}_{label}.xlsx".replace("/", "-").replace(" ", "_"))


# ---------------------------------------------------------------- E09-S07: client confirmation of the timesheet pack
@router.get("/sows/{sow_id}/timesheet-pack/confirmations")
def pack_confirmations(sow_id: int, month: str | None = Query(None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"), db: Session = Depends(get_db),
                       user=Depends(require(*PMO_FIN))):
    from ..services import pack_confirmation as pc
    return pc.list_dicts(db, get_or_404(db, Sow, sow_id).id, month)


@router.post("/sows/{sow_id}/timesheet-pack/send")
def pack_send(sow_id: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require("pmo", "finance"))):
    """Mark the SOW-month's pack Sent to client (date, recipient; the sender is you). reissue=true sends a new version."""
    import re
    from ..services import pack_confirmation as pc
    s = get_or_404(db, Sow, sow_id)
    month = data.get("month") or ""
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
        raise HTTPException(422, "month (YYYY-MM) is required")
    p = pc.send(db, s, month, user, data.get("sent_to"), data.get("sent_on"), bool(data.get("reissue")))
    audit(db, user, "reissued" if p.version > 1 else "sent", "TimesheetPackConfirmation", p.id,
          {"sow_id": s.id, "month": month, "version": p.version, "sent_on": p.sent_on.isoformat(), "sent_to": p.sent_to})
    db.commit()
    return pc.as_dict(db, p)


@router.post("/timesheet-pack-confirmations/{pid}/reply")
def pack_reply(pid: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require("pmo", "finance"))):
    """The client's reply: Confirmed (confirmed_by, replied_on) or Changes requested (comment)."""
    from ..models import TimesheetPackConfirmation
    from ..services import pack_confirmation as pc
    p = pc.record_reply(db, get_or_404(db, TimesheetPackConfirmation, pid), data.get("status"), data.get("confirmed_by"),
                        data.get("comment"), data.get("replied_on"))
    audit(db, user, "reply", "TimesheetPackConfirmation", p.id,
          {"sow_id": p.sow_id, "month": p.month, "version": p.version, "status": p.status, "confirmed_by": p.confirmed_by,
           "on": p.confirmed_on.isoformat(), "comment": p.comment})
    db.commit()
    return pc.as_dict(db, p)


# ---------------------------------------------------------------- invoice details for the register
@router.put("/invoices/{inv_id}/details")
def invoice_details(inv_id: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require("finance"))):
    inv = get_or_404(db, Invoice, inv_id)
    fields = ["client_reference", "period_from", "period_to"]
    if "number" in data:
        if inv.status not in ("Draft", "Milestone Submitted", "GRN Approved") or inv.accounting_id:
            raise HTTPException(400, "The number can be set only before the invoice is posted or submitted")
        n = (data.get("number") or "").strip() or None
        if n and db.query(Invoice).filter(Invoice.number == n, Invoice.id != inv.id).first():
            raise HTTPException(409, f"Invoice number {n} is already used")
        inv.number = n
    apply(inv, data, fields)
    audit(db, user, "update", "Invoice", inv.id, {k: str(data[k]) for k in data if k in fields + ["number"]})
    db.commit()
    return inv.to_dict()


@router.get("/invoices/{inv_id}/next-number")
def preview_number(inv_id: int, db: Session = Depends(get_db), user=Depends(require("finance"))):
    inv = get_or_404(db, Invoice, inv_id)
    return {"number": inv.number or co.client_invoice_number(db, inv)}


bill_to_router = crud_router(BillToCompany, "/bill-to-companies",
                             ["account_id", "name", "tax_treatment", "vat_number", "address", "invoice_prefix", "invoice_number_format",
                              "accounting_tax_code", "active"], ("finance", "pmo"), ("account_id", "name"))


@router.get("/bill-to-companies/meta")
def bill_to_meta(user=Depends(require("finance", "pmo", "management"))):
    return {"tax_treatments": TAX_TREATMENTS,
            "number_tokens": ["{prefix}", "{yyyy}", "{yy}", "{mm}", "{dd}", "{seq:2}", "{run:5}"],
            "examples": {"{prefix}{yyyy}{mm}{dd}{seq:2}": "VF2026113001", "{prefix}{dd}{mm}{yy}{seq:2}": "Adexo30112601",
                         "{prefix}{run:5}": "RBS03574"}}
