from datetime import date

from fastapi import APIRouter, Body, Depends, File, HTTPException, UploadFile
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Account, Entity, Invoice, Milestone, Project, PurchaseOrder, Sow
from ..security import audit, require
from ..services import invoice_service
from ..services.common import get_or_404, parse_date

router = APIRouter(prefix="/invoices", tags=["invoices"])
FIN = ("finance", "pmo")
INVOICE_READ = ("finance", "pmo", "management")  # never sales (story #3)


def inv_dict(db: Session, i: Invoice) -> dict:
    s = db.get(Sow, i.sow_id)
    p = db.get(Project, i.project_id)
    po = db.get(PurchaseOrder, i.po_id) if i.po_id else None
    d = i.to_dict()
    d.update(sow_number=s.number, project_code=p.code, project=p.name, account=p.account.name, po_number=po.po_number if po else None,
             allowed_transitions=invoice_service.allowed_transitions(db, i), route=invoice_service.route_for(s),
             steps=invoice_service.ROUTE_STEPS[invoice_service.route_for(s)], default_portal=invoice_service.default_portal(db, i),
             confirmation_block=invoice_service.confirmation_block(db, i),
             overdue=bool(i.status == "Submitted" and i.due_date and i.due_date < date.today()))
    return d


@router.get("")
def invoices(status: str | None = None, db: Session = Depends(get_db), user=Depends(require(*INVOICE_READ))):
    q = db.query(Invoice)
    if status:
        q = q.filter(Invoice.status == status)
    return [inv_dict(db, i) for i in q.order_by(Invoice.id.desc())]


@router.get("/billable")
def billable(month: str, db: Session = Depends(get_db), user=Depends(require(*INVOICE_READ))):
    """What can be invoiced now: completed milestones and T&M SOWs with an approved reconciliation for the month."""
    from ..models import Reconciliation
    ms = []
    for m in db.query(Milestone).filter(Milestone.status == "Completed"):
        s = db.get(Sow, m.sow_id)
        ms.append({**m.to_dict(), "sow_number": s.number, "currency": s.currency, "account": db.get(Project, s.project_id).account.name})
    monthly = []
    for s in db.query(Sow).filter(Sow.status == "Signed", Sow.billing_model.in_(["Time & Material", "Retainer"])):
        p = db.get(Project, s.project_id)
        rec = db.query(Reconciliation).filter(Reconciliation.account_id == p.account_id, Reconciliation.month == month).first()
        done = db.query(Invoice).filter(Invoice.sow_id == s.id, Invoice.period == month, Invoice.kind == "Monthly", Invoice.status != "Cancelled").first()
        val = sum(x["invoiceable_value"] for x in ((rec.snapshot or {}).get("sow_summary", []) if rec else []) if x["sow_id"] == s.id)
        monthly.append({"sow_id": s.id, "sow_number": s.number, "title": s.title, "account": p.account.name, "currency": s.currency,
                        "recon_status": rec.status if rec else "Not built", "invoiceable_value": round(val, 2),
                        "invoice_id": done.id if done else None})
    return {"month": month, "milestones": ms, "monthly": monthly}


@router.post("/import-tracker")
async def import_tracker(file: UploadFile = File(...), db: Session = Depends(get_db), user=Depends(require("finance"))):
    """Upload the finance Invoice_tracker workbook: past invoices become history (never posted to Books / Xero)."""
    from ..services import invoice_tracker_import as iti
    raw = await file.read(iti.MAX_BYTES + 1)
    if len(raw) > iti.MAX_BYTES:
        raise HTTPException(413, "The file is over 10 MB. Upload the invoice tracker sheet only.")
    try:
        result = iti.import_tracker(db, iti.read_tracker(raw))
    except iti.TrackerImportError as e:
        db.rollback()
        raise HTTPException(422, str(e)) from e
    audit(db, user, "upload", "InvoiceTracker", None, {"file": file.filename, "rows": result["rows"], "created": result["created"],
                                                        "updated": result["updated"], "skipped": len(result["skipped"]),
                                                        "totals": result["totals"]})
    db.commit()
    return result


@router.get("/{inv_id}")
def invoice(inv_id: int, db: Session = Depends(get_db), user=Depends(require(*INVOICE_READ))):
    return inv_dict(db, get_or_404(db, Invoice, inv_id))


@router.post("/milestone/{milestone_id}")
def from_milestone(milestone_id: int, data: dict = Body(default={}), db: Session = Depends(get_db), user=Depends(require(*FIN))):
    i = invoice_service.invoice_milestone(db, get_or_404(db, Milestone, milestone_id), user, data.get("override_reason"))
    audit(db, user, "create", "Invoice", i.id, {"kind": "Milestone"})
    db.commit()
    return inv_dict(db, i)


@router.post("/monthly")
def monthly(data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*FIN))):
    s = get_or_404(db, Sow, int(data.get("sow_id") or 0))
    if not data.get("month"):
        raise HTTPException(422, "month (YYYY-MM) is required")
    i = invoice_service.invoice_month(db, s, data["month"], user, data.get("override_reason"), data.get("history_override_reason"))
    detail = {"kind": "Monthly", "month": data["month"]}
    if data.get("history_override_reason"):
        detail["history_override_reason"] = data["history_override_reason"]
    audit(db, user, "create", "Invoice", i.id, detail)
    db.commit()
    return inv_dict(db, i)


@router.post("/{inv_id}/transition")
def transition(inv_id: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*FIN))):
    i = invoice_service.transition(db, get_or_404(db, Invoice, inv_id), data.get("to"), user, data.get("fieldglass_ref"),
                                   data.get("ariba_ref"), parse_date(data.get("paid_date")), data.get("portal_name"), data.get("portal_ref"))
    audit(db, user, "transition", "Invoice", i.id, {"to": i.status})
    db.commit()
    return inv_dict(db, i)


def _num(v, spec: str) -> str:
    return "" if v is None else format(v, spec)  # imported history lines may have no days or rate


@router.get("/{inv_id}/document")
def document(inv_id: int, db: Session = Depends(get_db), user=Depends(require(*INVOICE_READ))):
    from ..services.common import h
    i = get_or_404(db, Invoice, inv_id)
    d = inv_dict(db, i)
    e = db.query(Entity).filter(Entity.code == i.entity_code).first()
    acc = db.get(Account, db.get(Project, i.project_id).account_id)
    rows = "".join(f"<tr><td>{h(ln['description'])}</td><td style=text-align:right>{_num(ln.get('quantity', 1), 'g')} {h(ln.get('unit'))}</td>"
                   f"<td style=text-align:right>{_num(ln.get('rate'), ',.2f')}</td><td style=text-align:right>{ln['amount']:,.2f}</td></tr>" for ln in i.lines)
    return HTMLResponse(f"""<!doctype html><html><head><meta charset=utf-8><meta http-equiv=Content-Security-Policy content="default-src 'none'; style-src 'unsafe-inline'"><title>{h(i.number or 'Draft invoice')}</title><style>
body{{font-family:Arial,sans-serif;max-width:800px;margin:40px auto;color:#222}} table{{border-collapse:collapse;width:100%}}
td,th{{border-bottom:1px solid #ddd;padding:8px;font-size:13px;text-align:left}} .r{{text-align:right}}</style></head><body>
<h2>{h(e.name if e else '')}</h2><h1>{'TAX INVOICE ' + h(i.number) if i.number else 'DRAFT INVOICE'}</h1>
<p><b>Bill to:</b> {h(acc.name)}<br><b>SOW:</b> {h(d['sow_number'])} &nbsp; <b>PO:</b> {h(d['po_number'] or '—')} &nbsp; <b>Period:</b> {h(i.period or '—')}<br>
<b>Issue date:</b> {h(i.issue_date or '—')} &nbsp; <b>Due:</b> {h(i.due_date or '—')}<br><b>Fieldglass:</b> {h(i.fieldglass_ref or '—')} {f" &nbsp; <b>Ariba:</b> {h(i.ariba_ref)}" if i.ariba_ref else ''}{f" &nbsp; <b>{h(i.portal_name)}:</b> {h(i.portal_ref or '—')}" if i.portal_name and i.portal_name != 'Ariba' else ''}</p>
<table><tr><th>Description</th><th class=r>Qty</th><th class=r>Rate</th><th class=r>Amount ({h(i.currency)})</th></tr>{rows}
<tr><td colspan=3 class=r>Subtotal</td><td class=r>{i.subtotal:,.2f}</td></tr>
<tr><td colspan=3 class=r>{h(i.tax_name or 'Tax')} @ {i.tax_rate:g}%</td><td class=r>{i.tax:,.2f}</td></tr>
<tr><td colspan=3 class=r><b>Total</b></td><td class=r><b>{h(i.currency)} {i.total:,.2f}</b></td></tr></table></body></html>""")
