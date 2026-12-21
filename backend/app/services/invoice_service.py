from datetime import date, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..models import Entity, Invoice, Milestone, Project, PurchaseOrder, Reconciliation, Sow, User
from . import events
from .common import month_bounds, r2

# Draft -> (Milestone Submitted -> GRN Approved ->) Submitted -> Paid.  Clients without Fieldglass go Draft -> Submitted.
TRANSITIONS = {
    "Draft": ["Milestone Submitted", "Submitted", "Cancelled"],
    "Milestone Submitted": ["GRN Approved", "Draft", "Cancelled"],
    "GRN Approved": ["Submitted", "Cancelled"],
    "Submitted": ["Paid"],  # cancelling a submitted invoice = write-off approval
    "Paid": [],
    "Cancelled": [],
}

# E09-S08: the SOW's procurement route decides the steps. Fieldglass: milestone, GRN, then the invoice (in Ariba, Oracle or
# Fieldglass itself). Ariba and Oracle: straight to Submitted with the portal's invoice reference. Email (also Direct and
# Intermediary): straight to Submitted. A SOW with no route yet keeps every step, as before this story.
FIELDGLASS_STEPS = ("Milestone Submitted", "GRN Approved")
PORTALS = ("Ariba", "Oracle")  # invoice portals that give the invoice a reference
ROUTE_STEPS = {
    "Fieldglass": ["Draft", "Milestone Submitted", "GRN Approved", "Submitted", "Paid"],
    "Ariba": ["Draft", "Submitted", "Paid"],
    "Oracle": ["Draft", "Submitted", "Paid"],
    "Email": ["Draft", "Submitted", "Paid"],
    None: ["Draft", "Milestone Submitted", "GRN Approved", "Submitted", "Paid"],
}


def route_for(sow: Sow | None) -> str | None:
    """Fieldglass | Ariba | Oracle | Email, or None when the SOW has no procurement route yet."""
    r = ((sow.procurement_route if sow else None) or "").strip().lower()
    if not r:
        return None
    for name in ("Fieldglass", "Ariba", "Oracle"):
        if name.lower() in r:  # also 'SAP Fieldglass', 'SAP Ariba', 'Oracle iSupplier'
            return name
    return "Email"  # Email, Direct, Intermediary: the invoice is sent to the client


def _route_refusal(inv: Invoice, to: str, route: str | None) -> str | None:
    if route is None or inv.status != "Draft":  # invoices already at Milestone Submitted / GRN Approved can finish
        return None
    if to in FIELDGLASS_STEPS and route != "Fieldglass":
        return f"{to} is a Fieldglass step. This SOW's procurement route is {route}: its invoices go Draft → Submitted → Paid."
    if to == "Submitted" and route == "Fieldglass":
        return "This SOW's procurement route is Fieldglass: submit the milestone in Fieldglass (Milestone Submitted), then GRN Approved, then Submitted."
    return None


LEAVE_DRAFT = ("Milestone Submitted", "Submitted")  # the first step of every route


def confirmation_block(db: Session, inv: Invoice) -> str | None:
    """E09-S07: why the month's T&M invoice must stay in Draft until the client confirms the timesheet pack."""
    from .pack_confirmation import invoice_block
    return invoice_block(db, inv)


def allowed_transitions(db: Session, inv: Invoice) -> list[str]:
    route = route_for(db.get(Sow, inv.sow_id))
    held = confirmation_block(db, inv) is not None
    return [t for t in TRANSITIONS.get(inv.status, []) if not _route_refusal(inv, t, route) and not (held and t in LEAVE_DRAFT)]


def po_for(db: Session, sow: Sow) -> PurchaseOrder | None:
    return (db.query(PurchaseOrder).filter(PurchaseOrder.sow_id == sow.id, PurchaseOrder.status == "Received")
            .order_by(PurchaseOrder.id.desc()).first())


def po_consumed(db: Session, po: PurchaseOrder) -> float:
    return sum(i.subtotal for i in db.query(Invoice).filter(Invoice.po_id == po.id, Invoice.status != "Cancelled"))


def _checks(db: Session, sow: Sow, amount: float, override_reason: str | None, user: User) -> PurchaseOrder | None:
    if sow.status != "Signed":
        raise HTTPException(400, "SOW must be Signed before invoicing")
    po = po_for(db, sow)
    if not po:  # BR-04
        if not override_reason:
            raise HTTPException(400, "No received PO for this SOW. Finance can override with a reason.")
        if user.role not in ("finance", "admin"):
            raise HTTPException(403, "Only Finance can invoice without a PO")
        return None
    remaining = po.amount - po_consumed(db, po)
    if amount - remaining > 0.005:  # BR-05
        raise HTTPException(400, f"Invoice {amount:,.2f} exceeds remaining PO balance {remaining:,.2f} on PO {po.po_number}")
    return po


def _new_invoice(db: Session, sow: Sow, kind: str, lines: list, period: str | None, po, override_reason, **extra) -> Invoice:
    from .client_outputs import bill_to_for, tax_for
    entity = db.query(Entity).filter(Entity.code == sow.entity_code).first()
    bill_to = bill_to_for(db, sow)
    acc_name = db.get(Project, sow.project_id).account.name
    subtotal = r2(sum(ln["amount"] for ln in lines))
    tax_name, tax_rate = tax_for(bill_to, entity)  # VAT follows the bill-to company (e.g. none for Vodafone Procurement Co.)
    tax = r2(subtotal * tax_rate / 100)
    p_from, p_to = month_bounds(period) if period else (None, None)
    inv = Invoice(sow_id=sow.id, project_id=sow.project_id, po_id=po.id if po else None, kind=kind, period=period,
                  currency=sow.currency, entity_code=sow.entity_code, subtotal=subtotal, tax_name=tax_name,
                  tax_rate=tax_rate, tax=tax, total=r2(subtotal + tax), status="Draft", lines=lines,
                  override_reason=override_reason, period_from=p_from, period_to=p_to,
                  bill_to_id=bill_to.id if bill_to else None, bill_to_name=bill_to.name if bill_to else acc_name,
                  client_reference=(po.po_number if po and po.po_number else (sow.client_ref or sow.number).splitlines()[0]), **extra)
    db.add(inv)
    db.flush()
    events.emit(db, "invoice.created", {"invoice_id": inv.id, "sow_id": sow.id, "kind": kind, "total": inv.total, "currency": inv.currency})
    return inv


def invoice_milestone(db: Session, ms: Milestone, user: User, override_reason: str | None = None) -> Invoice:
    if ms.status == "Invoiced":  # BR-07
        raise HTTPException(400, "Milestone already invoiced")
    if ms.status != "Completed":
        raise HTTPException(400, "Mark the milestone Completed first")
    sow = db.get(Sow, ms.sow_id)
    po = _checks(db, sow, ms.amount, override_reason, user)
    inv = _new_invoice(db, sow, "Milestone", [{"description": f"{sow.number} · {ms.name}", "quantity": 1, "rate": ms.amount, "amount": ms.amount}],
                       ms.completed_on.strftime("%Y-%m") if ms.completed_on else None, po, override_reason, milestone_id=ms.id)
    ms.status = "Invoiced"
    return inv


def history_invoices_for(db: Session, account_id: int, month: str) -> list[Invoice]:
    """Invoices imported from the finance invoice tracker (kind History) for the account whose service period
    overlaps the month. The import may file them under a guessed SOW, so the check is by account, not SOW."""
    start, end = month_bounds(month)
    project_ids = [p.id for p in db.query(Project).filter(Project.account_id == account_id)]
    out = []
    for i in db.query(Invoice).filter(Invoice.kind == "History", Invoice.status != "Cancelled", Invoice.project_id.in_(project_ids or [-1])):
        f, t = i.period_from or i.period_to, i.period_to or i.period_from
        if f and t and f <= end and t >= start:
            out.append(i)
    return out


def invoice_month(db: Session, sow: Sow, month: str, user: User, override_reason: str | None = None,
                  history_override_reason: str | None = None) -> Invoice:
    """Month-end T&M invoice from the approved reconciliation (actual days x SOW day rate)."""
    project = db.get(Project, sow.project_id)
    rec = db.query(Reconciliation).filter(Reconciliation.account_id == project.account_id, Reconciliation.month == month).first()
    if not rec or rec.status != "Approved":
        raise HTTPException(400, f"Timesheet reconciliation for {month} must be Approved (SOW Lead → PMO Lead → PMO Head) before invoicing")
    if db.query(Invoice).filter(Invoice.sow_id == sow.id, Invoice.period == month, Invoice.kind == "Monthly",
                                Invoice.status != "Cancelled").first():
        raise HTTPException(400, f"A {month} invoice already exists for {sow.number}")
    history = history_invoices_for(db, project.account_id, month)
    if history:  # E12-S05: the month may already have been billed outside Project 360
        numbers = ", ".join(i.number or str(i.id) for i in history)
        if not (history_override_reason or "").strip():
            raise HTTPException(400, f"{month} for {project.account.name} is already billed in the invoice tracker as {numbers}. "
                                     "Finance can override with a reason.")
        if user.role not in ("finance", "admin"):
            raise HTTPException(403, "Only Finance can invoice a month already billed in the invoice tracker")
        history_note = f"Billed again despite invoice tracker {numbers}: {history_override_reason.strip()}"
    else:
        history_note = None
    from ..models import JobCodeMap
    from .client_outputs import timesheet_pack
    client_items = db.query(JobCodeMap).filter(JobCodeMap.sow_id == sow.id, (JobCodeMap.client_code.isnot(None)) |
                                               (JobCodeMap.bill_rate_day.isnot(None))).count()
    lines, pack = [], None
    if client_items:  # the client prices by work item (e.g. the Release Domain demo SOW): bill exactly what the timesheet pack shows
        pack = timesheet_pack(db, sow, month)
        for row in pack["summary"]:
            if row["Effort in Days"] > 0 and row["Rate"]:
                lines.append({"description": " · ".join(x for x in [row["Project Code"], row["Description"]] if x),
                              "quantity": row["Effort in Days"], "unit": "days", "rate": row["Rate"],
                              "amount": r2(row["Effort in Days"] * row["Rate"])})
    else:
        for ln in rec.snapshot.get("lines", []):
            if ln["sow_id"] == sow.id and ln["actual_days"] > 0 and ln["bill_rate_day"]:
                lines.append({"description": f"{ln['staff_name']} · {ln.get('role') or ''} · {ln.get('team') or ''}".strip(" ·"),
                              "quantity": ln["actual_days"], "unit": "days", "rate": ln["bill_rate_day"],
                              "amount": r2(ln["actual_days"] * ln["bill_rate_day"])})
    if not lines:
        raise HTTPException(400, f"No billable days for {sow.number} in {month}")
    extra = {"reconciliation_id": rec.id}
    if sow.cap_by_milestone:  # T&M capped at the month's milestone: invoice = MIN(timesheet value, milestone value)
        from .client_outputs import milestone_for_month
        ms = milestone_for_month(db, sow, month)
        if not ms:
            raise HTTPException(400, f"{sow.number} is capped by milestone, but no milestone is due in {month}. Add one on the SOW.")
        if ms.status == "Invoiced":
            raise HTTPException(400, f"The {month} milestone of {sow.number} is already invoiced")
        tm = r2(sum(ln["amount"] for ln in lines))
        if tm > ms.amount:
            days = r2(sum(ln["quantity"] for ln in lines))
            lines = [{"description": f"{sow.title} · {ms.name} · {days:g} days per timesheet (value {tm:,.2f}, capped at milestone)",
                      "quantity": 1, "unit": "milestone", "rate": ms.amount, "amount": ms.amount, "breakdown": lines}]
        ms.status = "Invoiced"
        extra["milestone_id"] = ms.id
    amount = sum(ln["amount"] for ln in lines)
    po = _checks(db, sow, amount, override_reason, user)  # the tracker override never waives the PO check
    saved = "\n".join(x for x in (override_reason, history_note) if x) or None
    return _new_invoice(db, sow, "Monthly", lines, month, po, saved, **extra)


def post_to_accounting(db: Session, inv: Invoice, user: User) -> dict:
    """Send the validated invoice to Zoho Books / Xero; the accounting system issues the legal invoice number."""
    from ..integrations import accounting
    if inv.kind == "History":
        raise HTTPException(400, "Imported from the invoice tracker: history invoices are never posted to Books / Xero")
    if inv.accounting_id:
        raise HTTPException(400, f"Already posted to {accounting.SYSTEMS.get(inv.accounting_system, inv.accounting_system)} as {inv.accounting_number}")
    if inv.status not in ("Draft", "GRN Approved", "Milestone Submitted"):
        raise HTTPException(400, f"Invoice is {inv.status}; it can be posted while Draft or awaiting GRN")
    held = confirmation_block(db, inv)  # E09-S07: no legal invoice in Books / Xero before the client confirms the pack
    if held:
        raise HTTPException(400, held)
    if not inv.number:
        from .client_outputs import client_invoice_number
        inv.number = client_invoice_number(db, inv)
    try:
        res = accounting.post_invoice(db, inv)
    except accounting.AccountingError as e:
        raise HTTPException(502, str(e)) from e
    if not inv.number:
        inv.number = inv.accounting_number
    events.emit(db, "invoice.posted", {"invoice_id": inv.id, "system": inv.accounting_system, "number": inv.accounting_number})
    return res


def sync_payments(db: Session) -> dict:
    """Read payment status from Zoho Books / Xero for every posted, unpaid invoice."""
    from ..integrations import accounting
    checked = paid = errors = 0
    for inv in db.query(Invoice).filter(Invoice.accounting_id.isnot(None), Invoice.status.notin_(["Paid", "Cancelled"])):
        try:
            st = accounting.invoice_status(db, inv)
        except accounting.AccountingError as e:
            errors += 1
            inv.accounting_status = f"sync error: {str(e)[:40]}"
            continue
        checked += 1
        inv.accounting_status, inv.balance_due, inv.last_synced_at = st["status"], st.get("balance"), datetime.utcnow()
        inv.amount_paid = r2((st.get("total") or inv.total) - (st.get("balance") or 0)) if st.get("balance") is not None else inv.amount_paid
        if st["paid"] and inv.status == "Submitted":
            inv.status, inv.paid_date = "Paid", (date.fromisoformat(st["paid_date"][:10]) if st.get("paid_date") else date.today())
            paid += 1
            events.emit(db, "invoice.status_changed", {"invoice_id": inv.id, "from": "Submitted", "to": "Paid", "by": "accounting sync"})
    return {"checked": checked, "marked_paid": paid, "errors": errors, "at": datetime.utcnow().isoformat()}


def account_portal(db: Session, sow: Sow | None) -> str | None:
    """The invoice portal named in the account's procurement system, e.g. 'SAP Fieldglass (SOW, GRN) + SAP Ariba (PO, invoice)'."""
    proj = db.get(Project, sow.project_id) if sow else None
    text = ((proj.account.procurement_system if proj and proj.account else None) or "").lower()
    found = [p for p in PORTALS if p.lower() in text]
    return found[0] if len(found) == 1 else None  # both or neither: no default


def default_portal(db: Session, inv: Invoice) -> str | None:
    """The portal the Submit form starts with: the route's own portal, else (Fieldglass or no route) the account's."""
    sow = db.get(Sow, inv.sow_id)
    route = route_for(sow)
    if route in PORTALS or route == "Email":
        return route
    return account_portal(db, sow)


def _portal(db: Session, inv: Invoice, route: str | None, portal_name: str | None, portal_ref: str | None,
            ariba_ref: str | None) -> tuple:
    """(portal name, reference) for an invoice being submitted."""
    portal_name = (portal_name or "").strip() or None
    ref = (portal_ref or "").strip() or (ariba_ref or "").strip() or None
    if portal_name and portal_name not in PORTALS + ("Fieldglass", "Email"):
        raise HTTPException(400, "Portal is Ariba, Oracle, Fieldglass or Email")
    if route in PORTALS:
        if portal_name and portal_name != route:
            raise HTTPException(400, f"This SOW's procurement route is {route}: submit the invoice in {route}, not {portal_name}")
        name = route
    elif route == "Email":
        name = portal_name or "Email"
    else:  # Fieldglass, or no route yet: the portal named, else an Ariba reference, else the account's invoice portal
        name = portal_name or ("Ariba" if (ariba_ref or inv.ariba_ref) else account_portal(db, db.get(Sow, inv.sow_id)))
        if not name and ref:  # a reference with no portal would leave the register's Portal blank
            choices = "Ariba or Oracle" if route == "Fieldglass" else "Ariba, Oracle or Email"
            raise HTTPException(400, f"Say which portal the invoice was uploaded to ({choices})")
    if name == "Ariba":
        ref = ref or inv.portal_ref or inv.ariba_ref
    elif name in PORTALS:
        ref = ref or inv.portal_ref
    if name in PORTALS and not ref:
        raise HTTPException(400, f"{name} invoice reference required to submit through {name}")
    return name, ref


def transition(db: Session, inv: Invoice, to: str, user: User, fieldglass_ref=None, ariba_ref=None, paid_date=None,
               portal_name=None, portal_ref=None) -> Invoice:
    refusal = _route_refusal(inv, to, route_for(db.get(Sow, inv.sow_id)))
    if refusal:
        raise HTTPException(400, refusal)
    if to not in TRANSITIONS.get(inv.status, []):
        raise HTTPException(400, f"Cannot move invoice from {inv.status} to {to}")
    if to in LEAVE_DRAFT:
        held = confirmation_block(db, inv)
        if held:
            raise HTTPException(400, held)
    if to == "Cancelled" and inv.status == "Submitted":
        raise HTTPException(400, "This invoice is with the client. Request a write-off instead; Finance must approve it.")
    if to == "Milestone Submitted":
        if not (fieldglass_ref or inv.fieldglass_ref):
            raise HTTPException(400, "Fieldglass milestone reference required")
        inv.fieldglass_ref = fieldglass_ref or inv.fieldglass_ref
    if to == "Submitted":
        inv.portal_name, inv.portal_ref = _portal(db, inv, route_for(db.get(Sow, inv.sow_id)), portal_name, portal_ref, ariba_ref)
        inv.ariba_ref = inv.portal_ref if inv.portal_name == "Ariba" else (ariba_ref or inv.ariba_ref)
        if not inv.number:  # client-specific numbering (e.g. VF2026113001); Books / Xero then use this number
            from .client_outputs import client_invoice_number
            inv.number = client_invoice_number(db, inv)
        from ..integrations import accounting
        if accounting.system_for(db, inv) and not inv.accounting_id:
            post_to_accounting(db, inv, user)  # the legal invoice comes from Zoho Books / Xero
        if inv.accounting_id:
            inv.number = inv.number or inv.accounting_number
            entity = db.query(Entity).filter(Entity.code == inv.entity_code).first()
            inv.issue_date = inv.issue_date or date.today()
            inv.due_date = inv.due_date or date.today() + timedelta(days=entity.payment_terms_days if entity else 30)
        if not inv.number:
            entity = db.query(Entity).filter(Entity.code == inv.entity_code).first()
            inv.number = f"{entity.invoice_prefix}-{datetime.utcnow():%Y}-{entity.next_invoice_no:04d}"
            entity.next_invoice_no += 1
            inv.issue_date = date.today()
            inv.due_date = date.today() + timedelta(days=entity.payment_terms_days)
    if to == "Paid":
        inv.paid_date = paid_date or date.today()
    if to == "Cancelled" and inv.milestone_id:
        ms = db.get(Milestone, inv.milestone_id)
        if ms:
            ms.status = "Completed"
    old = inv.status
    inv.status = to
    events.emit(db, "invoice.status_changed", {"invoice_id": inv.id, "from": old, "to": to, "by": user.name})
    return inv
