"""Import the finance invoice tracker history (story E12-S05): the invoice register export in reverse.

Each row creates or updates an invoice by its invoice number. Imported invoices are history: kind "History",
never posted to Zoho Books / Xero (no accounting id, no events), keep the number in the file and do not move
any numbering on. Fully paid rows are Paid, the rest Submitted with the balance due.

The register maps columns as follows (client_outputs.invoice_register_rows), and the import does the inverse:
BU ID -> Account.bu_id, Company Name -> bill-to company (or the account name), Invoice Date -> issue_date,
Inv From / Inv To -> period_from / period_to, Rate and Days/Hrs -> one invoice line, Net / VAT / Gross ->
subtotal / tax / total, Paid Amount / Paid Date -> amount_paid / paid_date, Comments -> client_reference,
PO Number -> the received PO when Project 360 has it, else kept on the line.

An invoice needs a SOW (sow_id and project_id are required): the SOW of the PO number when it is the account's;
else the one SOW in the account's entity and currency billed to the same bill-to company, else the one such SOW
of the account. None, or more than one: the row is skipped with the reason. Currency and entity come from the SOW.
Accounts are never created here: Zoho CRM owns them.
"""
import io
import re
from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

from ..models import Account, BillToCompany, Entity, Invoice, Project, PurchaseOrder, Sow
from .common import parse_date, r2

HISTORY = "History"
LINE_DESCRIPTION = "Invoice tracker history"
COLUMNS = {
    "bu": "BU ID", "number": "Invoice Number", "company": "Company Name", "invoice_date": "Invoice Date",
    "from": "Inv From", "to": "Inv To", "rate": "Rate", "days": "Days/Hrs", "net": "Net Invoice Amount", "vat": "VAT",
    "gross": "Gross Invoice Amount", "paid": "Paid Amount", "paid_date": "Paid Date", "comments": "Comments", "po": "PO Number",
}
REQUIRED = ["bu", "number", "company", "net"]
MAX_BYTES = 10 * 1024 * 1024


class TrackerImportError(ValueError):
    """The file as a whole cannot be read; the message is shown to the user."""


class RowError(ValueError):
    pass


def _norm(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def read_tracker(raw: bytes) -> list[tuple[int, dict, set]]:
    """(row number, {key: cached value}, {keys whose cell is a formula}) for each non-blank row of the first sheet."""
    from openpyxl import load_workbook
    try:
        values = load_workbook(io.BytesIO(raw), data_only=True).worksheets[0]
        formulas = load_workbook(io.BytesIO(raw), data_only=False).worksheets[0]
    except Exception:
        raise TrackerImportError("Could not read the Excel file. Save it as .xlsx and try again.") from None
    grid = [list(r) for r in values.iter_rows(values_only=True)]
    fgrid = [list(r) for r in formulas.iter_rows(values_only=True)]
    header_at = next((i for i, r in enumerate(grid) if any(v not in (None, "") for v in r)), None)
    if header_at is None:
        raise TrackerImportError("The file is empty.")
    wanted = {_norm(v): k for k, v in COLUMNS.items()}
    index = {}
    for j, h in enumerate(grid[header_at]):
        k = wanted.get(_norm(h))
        if k and k not in index:
            index[k] = j
    missing = [COLUMNS[k] for k in REQUIRED if k not in index]
    if missing:
        raise TrackerImportError(f"Not the invoice tracker layout: missing column(s) {', '.join(missing)}.")
    out = []
    for i in range(header_at + 1, len(grid)):
        r, fr = grid[i], fgrid[i] if i < len(fgrid) else []
        if all(v is None or str(v).strip() == "" for v in r) and all(v is None for v in fr):
            continue
        cells = {k: (r[j] if j < len(r) else None) for k, j in index.items()}
        cells = {k: (v.strip() if isinstance(v, str) else v) for k, v in cells.items()}
        cells = {k: (None if v == "" else v) for k, v in cells.items()}
        f = {k for k, j in index.items() if j < len(fr) and isinstance(fr[j], str) and fr[j].startswith("=")}
        out.append((i + 1, cells, f))
    return out


def _text(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip() or None


def _amount(cells: dict, formulas: set, key: str, blank=0.0) -> float | None:
    v = cells.get(key)
    if v is None:
        if key in formulas and key != "gross":  # gross falls back to Net + VAT
            raise RowError(f"{COLUMNS[key]} is a formula with no saved value: open the file in Excel, save it and upload again")
        return blank
    if isinstance(v, bool):
        raise RowError(f"{COLUMNS[key]} is not a number")
    if isinstance(v, (int, float)):
        return r2(v)
    try:
        return r2(float(str(v).replace(",", "").replace("£", "").replace("$", "")))
    except ValueError:
        raise RowError(f"{COLUMNS[key]} is not a number: {v}") from None


def _date(cells: dict, key: str) -> date | None:
    v = cells.get(key)
    if isinstance(v, datetime):
        return v.date()
    try:
        return parse_date(v)
    except ValueError:
        raise RowError(f"{COLUMNS[key]} is not a date: {v}") from None


def _resolve(db: Session, bu: str | None, company: str | None) -> tuple[Account, BillToCompany | None]:
    if not company:
        raise RowError("No company name")
    cname = company.strip().lower()
    if bu:
        acc = next((a for a in db.query(Account).filter(Account.bu_id.isnot(None)) if a.bu_id.strip().lower() == bu.lower()), None)
        if not acc:
            raise RowError(f"Unknown BU ID {bu}: set it on the account's billing settings")
        bt = next((b for b in db.query(BillToCompany).filter(BillToCompany.account_id == acc.id) if b.name.strip().lower() == cname), None)
        if bt or acc.name.strip().lower() == cname:
            return acc, bt
        raise RowError(f"Unknown company {company} for {bu}: add it as a bill-to company of {acc.name}")
    bts = [b for b in db.query(BillToCompany) if b.name.strip().lower() == cname]
    accs = [a for a in db.query(Account) if a.name.strip().lower() == cname]
    found = {b.account_id for b in bts} | {a.id for a in accs}
    if len(found) == 1:
        acc = db.get(Account, found.pop())
        return acc, (bts[0] if bts else None)
    if found:
        raise RowError(f"No BU ID and company {company} matches more than one account")
    raise RowError(f"No BU ID and unknown company {company}")


def _sow_for(db: Session, acc: Account, bt: BillToCompany | None, po_text: str | None) -> tuple[Sow, PurchaseOrder | None]:
    """The SOW to file the invoice under. The file has no currency, so a guessed SOW must bill in the account's
    entity and its currency (e.g. UK / GBP); when more than one qualifies the row needs a PO number we hold."""
    project_ids = [p.id for p in db.query(Project).filter(Project.account_id == acc.id)]
    if not project_ids:
        raise RowError(f"No project or SOW for {acc.name} in Project 360 to file the invoice under")
    if po_text:
        for po in db.query(PurchaseOrder).filter(PurchaseOrder.po_number == po_text).order_by(PurchaseOrder.id.desc()):
            sow = db.get(Sow, po.sow_id)
            if sow and sow.project_id in project_ids:
                return sow, po
    entity = db.query(Entity).filter(Entity.code == acc.entity_code).first()
    currency = entity.currency if entity else None
    fits = [s for s in db.query(Sow).filter(Sow.project_id.in_(project_ids), Sow.status != "Cancelled").order_by(Sow.id)
            if s.entity_code == acc.entity_code and s.currency == currency]
    same_bt = [s for s in fits if bt and s.bill_to_id == bt.id]
    pick = same_bt if same_bt else fits
    if len(pick) == 1:
        return pick[0], None
    if not pick:
        raise RowError(f"No {acc.entity_code} / {currency} SOW for {acc.name} in Project 360 to file the invoice under")
    raise RowError(f"{len(pick)} SOWs of {acc.name} could hold this invoice: put a PO number Project 360 holds in the PO Number column")


def import_tracker(db: Session, rows: list[tuple[int, dict, set]]) -> dict:
    from .client_outputs import tax_for
    created = updated = 0
    skipped, seen, totals, done = [], {}, {}, []
    for n, cells, formulas in rows:
        try:
            number = _text(cells.get("number"))
            if not number:
                raise RowError("No invoice number")
            if number in seen:
                raise RowError(f"Invoice number {number} repeats row {seen[number]}")
            inv = db.query(Invoice).filter(Invoice.number == number).first()
            if inv and inv.kind != HISTORY:
                raise RowError(f"Invoice {number} was raised in Project 360; the import does not change it")
            net = _amount(cells, formulas, "net")
            vat = _amount(cells, formulas, "vat")
            gross = _amount(cells, formulas, "gross", blank=None)
            gross = r2(net + vat) if gross is None else gross  # formula with no cached value: Net + VAT
            if abs(gross - (net + vat)) > 0.01:  # the register writes Gross as =Net+VAT, so it must hold
                raise RowError(f"Gross {gross:,.2f} is not Net + VAT ({r2(net + vat):,.2f})")
            paid = _amount(cells, formulas, "paid", blank=None)
            rate = _amount(cells, formulas, "rate", blank=None)
            days = _amount(cells, formulas, "days", blank=None)
            issued, p_from, p_to, paid_on = (_date(cells, k) for k in ("invoice_date", "from", "to", "paid_date"))
            acc, bt = _resolve(db, _text(cells.get("bu")), _text(cells.get("company")))
            po_text = _text(cells.get("po"))
            sow, po = _sow_for(db, acc, bt, po_text)
        except RowError as e:
            skipped.append({"row": n, "reason": str(e)})
            continue
        seen[number] = n
        entity = db.query(Entity).filter(Entity.code == sow.entity_code).first()
        tax_name, _ = tax_for(bt, entity)
        balance = r2(gross - (paid or 0))
        fully_paid = balance <= 0.005 and ((paid or 0) > 0 or paid_on is not None)
        terms = entity.payment_terms_days if entity and entity.payment_terms_days is not None else 30
        line = {"description": LINE_DESCRIPTION, "amount": net}
        if rate is not None or days is not None:
            line.update(quantity=days, unit="days", rate=rate)
        else:
            line.update(quantity=1, unit="invoice", rate=net)
        if po_text and not po:
            line["po_number"] = po_text  # PO not in Project 360: kept so the register shows it as in the file
        fields = dict(
            sow_id=sow.id, project_id=sow.project_id, po_id=po.id if po else None, kind=HISTORY,
            period=p_from.strftime("%Y-%m") if p_from and p_to and p_from.strftime("%Y-%m") == p_to.strftime("%Y-%m") else None,
            currency=sow.currency, entity_code=sow.entity_code, subtotal=net, tax_name=tax_name,
            tax_rate=r2(vat * 100 / net) if net else 0.0, tax=vat, total=gross, lines=[line],
            status="Paid" if fully_paid else "Submitted", issue_date=issued, paid_date=paid_on,
            due_date=issued + timedelta(days=terms) if issued else None,
            amount_paid=paid, balance_due=0.0 if fully_paid else balance,
            period_from=p_from, period_to=p_to, bill_to_id=bt.id if bt else None, bill_to_name=_text(cells.get("company")),
            client_reference=_text(cells.get("comments")),
        )
        if inv and inv.status == "Paid" and not fully_paid:  # a payment already recorded is not undone by an older file
            for k in ("status", "paid_date", "amount_paid", "balance_due"):
                fields.pop(k)
        if inv:
            for k, v in fields.items():
                setattr(inv, k, v)
            updated += 1
            done.append({"row": n, "number": number, "action": "updated", "sow_number": sow.number})
        else:
            db.add(Invoice(number=number, **fields))  # no events: history is not a new invoice for webhooks or posting
            created += 1
            done.append({"row": n, "number": number, "action": "created", "sow_number": sow.number})
        t = totals.setdefault(sow.currency, {"net": 0.0, "vat": 0.0, "gross": 0.0, "paid": 0.0})
        t["net"], t["vat"], t["gross"], t["paid"] = r2(t["net"] + net), r2(t["vat"] + vat), r2(t["gross"] + gross), r2(t["paid"] + (paid or 0))
    db.flush()
    return {"rows": len(rows), "created": created, "updated": updated, "skipped": skipped, "imported": done, "totals": totals}
