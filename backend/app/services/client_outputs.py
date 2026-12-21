"""Client and finance outputs that used to be built by hand from Zoho Analytics exports:

* Invoice register  (Invoice_tracker_360.xlsx)  - one row per issued invoice
* SOW tracker       (SOW_Tracker_360.xlsx)      - one row per SOW, with the manual commercial columns
* Timesheet pack    (client layout, one per SOW-month) - Budget Summary / Summary / Detailed timesheet for one SOW-month

The row builders return plain dicts (also pushed to Zoho Analytics); the xlsx writers reproduce the templates'
column order, headers and formulas.
"""
import io
import re
from collections import defaultdict
from datetime import date

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from sqlalchemy.orm import Session

from ..config import settings
from ..models import (
    Account,
    BillToCompany,
    Employee,
    ForecastLine,
    FxRate,
    Invoice,
    JobCodeMap,
    Milestone,
    PoChase,
    Project,
    PurchaseOrder,
    Sow,
    Timesheet,
    User,
)
from .common import month_bounds, r2

TAX_ZERO = {"zero_rated": "VAT 0% (zero rated)", "reverse_charge": "VAT reverse charge", "exempt": "VAT exempt",
            "outside_scope": "Outside the scope of VAT"}


# ================================================================ invoice numbering and tax
def bill_to_for(db: Session, sow: Sow) -> BillToCompany | None:
    return db.get(BillToCompany, sow.bill_to_id) if sow.bill_to_id else None


def tax_for(bill_to: BillToCompany | None, entity) -> tuple[str | None, float]:
    """VAT/GST follows the bill-to company: Vodafone Ltd is charged UK VAT, Vodafone Procurement Company (Luxembourg) is not."""
    treatment = (bill_to.tax_treatment if bill_to else None) or "standard"
    if treatment != "standard":
        return TAX_ZERO.get(treatment, treatment), 0.0
    return (entity.tax_name if entity else None), (entity.tax_rate if entity else 0.0)


_TOKEN = re.compile(r"\{(prefix|yyyy|yy|mm|dd|seq|run)(?::(\d+))?\}")


def render_number(fmt: str, prefix: str, on: date, seq: int, run: int) -> str:
    """Tokens: {prefix} {yyyy} {yy} {mm} {dd} (the service-period end date), {seq:N} (Nth invoice with the same
    stem), {run:N} (running count for the prefix). VF{yyyy}{mm}{dd}{seq:2} -> VF2026113001."""
    def sub(m):
        t, w = m.group(1), int(m.group(2) or 0)
        val = {"prefix": prefix, "yyyy": f"{on:%Y}", "yy": f"{on:%y}", "mm": f"{on:%m}", "dd": f"{on:%d}"}.get(t)
        if val is not None:
            return val
        n = seq if t == "seq" else run
        return str(n).zfill(w or (2 if t == "seq" else 5))
    return _TOKEN.sub(sub, fmt)


def client_invoice_number(db: Session, inv: Invoice) -> str | None:
    """The client-facing invoice number, when the bill-to company or account has a numbering format."""
    acc = db.get(Account, db.get(Project, inv.project_id).account_id)
    bt = db.get(BillToCompany, inv.bill_to_id) if inv.bill_to_id else None
    fmt = (bt.invoice_number_format if bt and bt.invoice_number_format else None) or acc.invoice_number_format
    prefix = (bt.invoice_prefix if bt and bt.invoice_prefix else None) or acc.invoice_prefix
    if not fmt or not prefix:
        return None
    on = inv.period_to or inv.issue_date or date.today()
    taken = {n for (n,) in db.query(Invoice.number).filter(Invoice.number.isnot(None), Invoice.id != inv.id)}
    # running number: one more than the highest used with this prefix (set the first one by hand on a draft)
    run = 1 + max([int(n[len(prefix):]) for n in taken if n.startswith(prefix) and n[len(prefix):].isdigit()] or [0])
    seq = 1
    while True:
        n = render_number(fmt, prefix, on, seq, run)
        if n not in taken:
            return n
        seq, run = seq + 1, run + 1


# ================================================================ financial year
def fy_of(d: date) -> int:
    """Sandhata financial year runs April to March; FY 26/27 = Apr 2026 - Mar 2027 (returned as 2026)."""
    return d.year if d.month >= 4 else d.year - 1


def fy_label(sow: Sow) -> str | None:
    if sow.fy_label:
        return sow.fy_label
    if not sow.start_date:
        return None
    a = fy_of(sow.start_date)
    b = fy_of(sow.end_date) if sow.end_date else a
    if a == b:
        return f"FY {a % 100:02d}/{(a + 1) % 100:02d}"
    return f"FY{(a + 1) % 100:02d} to FY{(b + 1) % 100:02d}"


def _gbp(db: Session, amount: float, currency: str, on: date | None) -> float | None:
    if not amount:
        return amount
    if currency == "GBP":
        return amount
    rate = db.query(FxRate).filter(FxRate.currency == currency).first()  # reporting currency is GBP
    return r2(amount * rate.rate_to_reporting) if rate else None


def _ordinal_day(d: date) -> str:
    n = d.day
    suffix = "th" if 11 <= n <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n:02d}{suffix} {d:%b}"


# ================================================================ SOW tracker
def client_short(acc: Account) -> str:
    return acc.short_code or (acc.name.split()[0] if acc.name else "Client")


def sow_tracker_rows(db: Session, account_id: int | None = None) -> list[dict]:
    names = {u.id: u.name for u in db.query(User)}
    q = db.query(Sow).join(Project, Sow.project_id == Project.id)
    if account_id:
        q = q.filter(Project.account_id == account_id)
    rows = []
    for s in q.order_by(Sow.start_date, Sow.id):
        proj = db.get(Project, s.project_id)
        acc = db.get(Account, proj.account_id)
        pos = db.query(PurchaseOrder).filter(PurchaseOrder.sow_id == s.id).order_by(PurchaseOrder.id).all()
        received = [p for p in pos if p.status in ("Received", "Closed") and p.po_number]
        newest_first = received[::-1]  # the newest received PO per issuer (a replacement PO supersedes the first)
        route = (s.procurement_route or "").lower()
        via_intermediary = route == "intermediary"
        client_po = next((p.po_number for p in newest_first if not p.issued_by or p.issued_by.lower() == client_short(acc).lower()
                          or p.issued_by.lower() in acc.name.lower()), None)
        inter_po = next((p.po_number for p in newest_first if p.issued_by and p.po_number != client_po
                         and not (p.issued_by.lower() == client_short(acc).lower() or p.issued_by.lower() in acc.name.lower())), None)
        fieldglass = route == "fieldglass"
        na = "N/A"

        def portal(d, fieldglass=fieldglass, na=na):
            return d if d else (None if fieldglass else na)

        notes = []
        for n in s.status_notes or []:
            notes.append((n.get("on") or "", n.get("text") or ""))
        for p in pos:
            for c in db.query(PoChase).filter(PoChase.po_id == p.id):
                if c.notes:
                    notes.append(((c.created_at.date() if c.created_at else date.today()).isoformat(), c.notes))
            if p.received_on and p.po_number:
                notes.append((p.received_on.isoformat(), f"Received PO {p.po_number}"))
        notes.sort()
        status_update = "\n".join(f"{_ordinal_day(date.fromisoformat(on[:10]))} - {txt}" if on else txt for on, txt in notes) or None
        gbp = _gbp(db, s.value, s.currency, s.start_date)
        rows.append({
            "sow_id": s.id, "account": acc.name,
            "SOW": s.client_division or client_short(acc),
            "FY": fy_label(s),
            "Sandhata Ref": s.number,
            "Client Ref": s.client_ref or na,
            "SOW Description": s.title,
            "Type": "Fixed" if s.billing_model in ("Fixed Price", "Milestone") else "T&M",
            "Client Manager": s.client_manager,
            "Client PO SPOC": s.client_po_contact,
            "Sandhata SPOC": names.get(s.spoc_id) or names.get(proj.pm_id),
            "SOW Value (GBP)": gbp,
            "SOW Value (Other)": s.value if s.currency != "GBP" else None,
            "Currency": s.currency,
            "Start Date": s.start_date, "End Date": s.end_date,
            "Sent to Client": s.sent_on or _sent_from_history(s),
            "Portal Raised": portal(s.portal_raised_on), "Portal Review": portal(s.portal_reviewed_on),
            "Portal Accept": portal(s.portal_accepted_on), "Portal Approval": portal(s.portal_approved_on),
            "Client PO": client_po or (na if via_intermediary else None),
            "Intermediary PO": inter_po or (None if via_intermediary else na),
            "SOW status": s.tracker_status or ("Closed" if received else "Open"),
            "Status Update": status_update,
            "Workflow status": s.status,
        })
    return rows


def _sent_from_history(s: Sow) -> date | None:
    for h in s.history or []:
        if h.get("to") == "Sent to Client" and h.get("at"):
            return date.fromisoformat(h["at"][:10])
    return None


# ================================================================ client timesheet pack
def _rate_for(db: Session, sow: Sow, emp_id: int | None, item: JobCodeMap | None) -> float:
    if item and item.bill_rate_day:
        return item.bill_rate_day
    fl = db.query(ForecastLine).filter(ForecastLine.sow_id == sow.id, ForecastLine.employee_id == emp_id).first() if emp_id else None
    if fl and fl.bill_rate_day:
        return fl.bill_rate_day
    fl = db.query(ForecastLine).filter(ForecastLine.sow_id == sow.id).first()
    return fl.bill_rate_day if fl else 0.0


def _item_label(it: JobCodeMap | None, code: str) -> str:
    """Project Code column: the work item code; else the job and its project, so two generic items stay apart."""
    if not it:
        return code
    return it.client_code or " · ".join(x for x in (it.job_name, it.project_name, it.client_name) if x) or code


def milestone_for_month(db: Session, sow: Sow, month: str) -> Milestone | None:
    start, end = month_bounds(month)
    return (db.query(Milestone).filter(Milestone.sow_id == sow.id, Milestone.due_date >= start, Milestone.due_date <= end)
            .order_by(Milestone.due_date).first())


def timesheet_pack(db: Session, sow: Sow, month: str) -> dict:
    """Days per person per client work item for one SOW-month, valued at the work item's (or person's) day rate."""
    start, end = month_bounds(month)
    hpd = settings.hours_per_day
    maps = db.query(JobCodeMap).filter(JobCodeMap.sow_id == sow.id).all()
    by_id = {m.id: m for m in maps}
    items = {m.job_code: m for m in maps}
    emps = {e.id: e for e in db.query(Employee)}
    agg = defaultdict(float)
    for t in db.query(Timesheet).filter(Timesheet.sow_id == sow.id, Timesheet.work_date >= start, Timesheet.work_date <= end,
                                        Timesheet.approval_status == "Approved"):
        # the work item the line matched (a generic job maps by job + project + client, E07-S07), else its job code
        it = by_id.get(t.job_code_map_id) or items.get(t.job_code or "")
        agg[(t.employee_id, t.staff_name, it.job_code if it else (t.job_code or ""))] += t.hours
    po = (db.query(PurchaseOrder).filter(PurchaseOrder.sow_id == sow.id, PurchaseOrder.po_number.isnot(None))
          .order_by(PurchaseOrder.id.desc()).first())
    detail = []
    order = {code: i for i, code in enumerate(sorted(items, key=lambda k: items[k].id))}  # as the work items were set up
    for (emp_id, staff, code), hours in sorted(agg.items(), key=lambda kv: (order.get(kv[0][2], 999), kv[0][2], kv[0][1])):
        it = items.get(code)
        days = r2(hours / hpd)
        rate = _rate_for(db, sow, emp_id, it)
        detail.append({
            "Supplier": "Sandhata", "Name": emps[emp_id].name if emp_id in emps else staff,
            "Project Code": _item_label(it, code), "Budget Group": it.budget_group if it else None,
            "Description": (it.description if it and it.description else None), "Additional Comments": it.comments if it else None,
            "Effort in Days": days, "Rate": rate, "Value": r2(days * rate),
            "Project Manager / Lead": it.client_lead if it else None, "WBS": it.wbs if it else None,
            "CC": it.cost_centre if it else None, "AUC": it.auc if it else None, "Status": it.item_status if it else None,
            "PO": po.po_number if po else None,
        })
    summary = {}
    for d in detail:  # one row per work item and rate, without names
        k = (d["Project Code"], d["Rate"])
        if k not in summary:
            summary[k] = {kk: d[kk] for kk in ("Supplier", "Budget Group", "Project Code", "Description", "Additional Comments",
                                                "Rate", "Project Manager / Lead", "WBS", "CC", "AUC", "Status", "PO")}
            summary[k]["Effort in Days"] = 0.0
        summary[k]["Effort in Days"] = r2(summary[k]["Effort in Days"] + d["Effort in Days"])
    summary_rows = []
    for row in summary.values():
        row["Value"] = r2(row["Effort in Days"] * row["Rate"])
        summary_rows.append(row)
    groups = defaultdict(lambda: {"days": 0.0, "value": 0.0})
    for d in detail:
        g = groups[d["Budget Group"] or "(none)"]
        g["days"] += d["Effort in Days"]
        g["value"] += d["Value"]
    ms = milestone_for_month(db, sow, month)
    tm_value = r2(sum(d["Value"] for d in detail))
    cap = ms.amount if (ms and sow.cap_by_milestone) else None
    return {
        "sow_id": sow.id, "sow_number": sow.number, "month": month, "po_number": po.po_number if po else None,
        "detail": detail, "summary": summary_rows,
        "budget": [{"Budget Group": g, "Days": r2(v["days"]), "Sandhata Value": r2(v["value"])} for g, v in groups.items()],
        "total_days": r2(sum(d["Effort in Days"] for d in detail)), "timesheet_value": tm_value,
        "milestone_value": ms.amount if ms else None, "milestone_id": ms.id if ms else None,
        "invoice_value": r2(min(tm_value, cap)) if cap is not None else tm_value, "capped": cap is not None and tm_value > cap,
    }


# ================================================================ invoice register
def invoice_register_rows(db: Session, date_from: date | None = None, date_to: date | None = None,
                          entity: str | None = None, include_drafts: bool = False) -> list[dict]:
    q = db.query(Invoice).filter(Invoice.status != "Cancelled")
    if not include_drafts:
        q = q.filter(Invoice.status.in_(["Submitted", "Paid"]))
    if entity:
        q = q.filter(Invoice.entity_code == entity)
    rows = []
    for inv in q.order_by(Invoice.issue_date, Invoice.id):
        if date_from and (not inv.issue_date or inv.issue_date < date_from):
            continue
        if date_to and (not inv.issue_date or inv.issue_date > date_to):
            continue
        proj = db.get(Project, inv.project_id)
        acc = db.get(Account, proj.account_id)
        po = db.get(PurchaseOrder, inv.po_id) if inv.po_id else None
        qty_lines = [ln for ln in inv.lines or [] if ln.get("unit") in ("days", "hours")]
        breakdown = [b for ln in inv.lines or [] for b in ln.get("breakdown", [])]
        units = qty_lines or breakdown
        rates = {ln.get("rate") for ln in units}
        start, end = (month_bounds(inv.period) if inv.period else (None, None))
        tracker_po = next((ln["po_number"] for ln in inv.lines or [] if ln.get("po_number")), None)  # imported history (E12-S05)
        paid = inv.amount_paid if inv.amount_paid is not None else (inv.total if inv.status == "Paid" else None)
        rows.append({
            "invoice_id": inv.id, "BU ID": acc.bu_id, "Invoice Number": inv.number,
            "Company Name": inv.bill_to_name or acc.name, "Invoice Date": inv.issue_date,
            "Inv From": inv.period_from or start, "Inv To": inv.period_to or end,
            "Rate": rates.pop() if len(rates) == 1 else None,
            "Days/Hrs": r2(sum(ln.get("quantity") or 0 for ln in units)) if any(ln.get("quantity") is not None for ln in units) else None,
            "Net Invoice Amount": inv.subtotal, "VAT": inv.tax, "Gross Invoice Amount": inv.total,
            "Paid Amount": paid if paid else None, "Paid Date": inv.paid_date,
            "Comments": inv.client_reference or (po.po_number if po else None),
            "PO Number": (po.po_number if po and po.po_number else tracker_po or inv.client_reference),
            "Currency": inv.currency,
            "Portal": inv.portal_name or ("Ariba" if inv.ariba_ref else None), "Portal Ref": inv.portal_ref or inv.ariba_ref,
            "Status": inv.status, "Entity": inv.entity_code, "Account": acc.name,
        })
    return rows


# ================================================================ xlsx writers
HEAD_FILL = PatternFill("solid", fgColor="D9E1F2")
BOLD = Font(bold=True)
DATE_FMT = "dd-mmm-yy"
MONEY_FMT = "#,##0.00"


def _book() -> Workbook:
    wb = Workbook()
    return wb


def _header(ws, headers: list[str], row: int = 1, widths: dict | None = None):
    for i, h in enumerate(headers, 1):
        c = ws.cell(row=row, column=i, value=h)
        c.font, c.fill = BOLD, HEAD_FILL
        c.alignment = Alignment(wrap_text=True, vertical="center")
    for col, w in (widths or {}).items():
        ws.column_dimensions[col].width = w


def _save(wb: Workbook) -> bytes:
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


INVOICE_REGISTER_COLUMNS = ["BU ID", "Invoice Number", "Company Name", "Invoice Date", "Inv From", "Inv To", "Rate", "Days/Hrs",
                            "Net Invoice Amount", "VAT", "Gross Invoice Amount", "Paid Amount", "Paid Date", "Comments", "PO Number",
                            "Currency", "Portal", "Portal Ref"]  # Currency, Portal and Portal Ref are added after the template's columns


def invoice_register_xlsx(rows: list[dict]) -> bytes:
    wb = _book()
    ws = wb.active
    ws.title = "Sheet1"
    _header(ws, INVOICE_REGISTER_COLUMNS, widths={"A": 8, "B": 18, "C": 34, "D": 11, "E": 11, "F": 11, "G": 9, "H": 9, "I": 14, "J": 11,
                                                  "K": 14, "L": 12, "M": 11, "N": 20, "O": 16, "P": 9, "Q": 10, "R": 18})
    for i, r in enumerate(rows, 2):
        for j, col in enumerate(INVOICE_REGISTER_COLUMNS, 1):
            v = r.get(col)
            if col == "Gross Invoice Amount":
                v = f"=I{i}+J{i}"
            c = ws.cell(row=i, column=j, value=v)
            if col in ("Invoice Date", "Inv From", "Inv To", "Paid Date"):
                c.number_format = DATE_FMT
            elif col in ("Net Invoice Amount", "VAT", "Gross Invoice Amount", "Paid Amount", "Rate"):
                c.number_format = MONEY_FMT
    ws.freeze_panes = "C2"
    return _save(wb)


def sow_tracker_columns(acc: Account | None) -> list[tuple[str, str]]:
    """(header as in the client's tracker, row key). Vodafone's tracker names its own columns; other clients get the same shape."""
    short = client_short(acc) if acc else "Client"
    full = acc.name.split()[0] if acc else "Client"
    return [("SOW", "SOW"), ("FY", "FY"), ("Sandhata\nRef", "Sandhata Ref"), ("FF number / RICOH Ref / \nBid ID", "Client Ref"),
            ("SOW Description", "SOW Description"), ("Type", "Type"), (f"{full} Manager", "Client Manager"),
            (f"{short} PO\nSPOC", "Client PO SPOC"), ("Sandhata SPOC", "Sandhata SPOC"), ("SOW Value\n(GBP)", "SOW Value (GBP)"),
            ("SOW Value\n(Euro / INR)", "SOW Value (Other)"), ("Start \nDate", "Start Date"), ("End Date", "End Date"),
            (f"Sent to {full}", "Sent to Client"), ("FF\nRaised\nDate", "Portal Raised"), ("FF\nReview\nDate", "Portal Review"),
            ("FF\nAccept \nDate", "Portal Accept"), ("FF\nApproval \nDate", "Portal Approval"), (f"{full} PO", "Client PO"),
            ("RICOH PO", "Intermediary PO"), ("SOW status", "SOW status"), ("Status Update", "Status Update")]


def sow_tracker_xlsx(rows: list[dict], acc: Account | None) -> bytes:
    cols = sow_tracker_columns(acc)
    wb = _book()
    ws = wb.active
    ws.title = f"{client_short(acc)}-SOW Tracker"[:31] if acc else "SOW Tracker"
    _header(ws, [h for h, _ in cols])
    widths = [12, 11, 12, 18, 42, 7, 10, 8, 12, 12, 12, 11, 11, 11, 11, 11, 11, 11, 13, 13, 9, 50]
    for i, w in enumerate(widths):
        ws.column_dimensions[ws.cell(row=1, column=i + 1).column_letter].width = w
    ws.row_dimensions[1].height = 48
    for i, r in enumerate(rows, 2):
        for j, (_, key) in enumerate(cols, 1):
            c = ws.cell(row=i, column=j, value=r.get(key))
            c.alignment = Alignment(wrap_text=True, vertical="top")
            if isinstance(r.get(key), date):
                c.number_format = DATE_FMT
            elif key.startswith("SOW Value"):
                c.number_format = MONEY_FMT
    ws.freeze_panes = "D2"
    return _save(wb)


PACK_DETAIL = ["Supplier", "Name ", "Project Code / Defect ID / PBI ", "Budget Group", "Project /Defect /PBI Description",
               "Additional Comments ", "Effort in Days", "Rate", "Value", "Project Manager / Lead", "WBS", "CC", "AUC", "Status", "PO"]
PACK_DETAIL_KEYS = ["Supplier", "Name", "Project Code", "Budget Group", "Description", "Additional Comments", "Effort in Days", "Rate",
                    None, "Project Manager / Lead", "WBS", "CC", "AUC", "Status", "PO"]
PACK_SUMMARY = ["Supplier", "Budget Group", "Project Code / Defect ID / PBI ", "Project /Defect /PBI Description", "Additional Comments ",
                "Effort in Days", "Rate", "Value", "Project Manager / Lead", "WBS", "CC", "AUC", "Status", "PO"]
PACK_SUMMARY_KEYS = ["Supplier", "Budget Group", "Project Code", "Description", "Additional Comments", "Effort in Days", "Rate", None,
                     "Project Manager / Lead", "WBS", "CC", "AUC", "Status", "PO"]


def timesheet_pack_xlsx(pack: dict) -> bytes:
    """Same three sheets and formulas as the client's timesheet workbook; Invoice Value = MIN(timesheet value, milestone)."""
    wb = _book()
    bs = wb.active
    bs.title = "Budget Summary"
    sm = wb.create_sheet("Summary")
    dt = wb.create_sheet("Detailed timesheet")
    ms_val = pack["milestone_value"]

    # ---- Detailed timesheet
    _header(dt, PACK_DETAIL, widths={"A": 10, "B": 22, "C": 16, "D": 22, "E": 28, "F": 30, "G": 9, "H": 8, "I": 11, "J": 12, "O": 13})
    n = len(pack["detail"])
    for i, r in enumerate(pack["detail"], 2):
        for j, k in enumerate(PACK_DETAIL_KEYS, 1):
            dt.cell(row=i, column=j, value=f"=G{i}*H{i}" if k is None else r.get(k))
    tot = n + 2
    dt.cell(row=tot, column=7, value=f"=SUM(G2:G{tot - 1})" if n else 0).font = BOLD
    dt.cell(row=tot, column=9, value=f"=SUM(I2:I{tot - 1})" if n else 0).font = BOLD
    ms_row = tot + 1
    if ms_val is not None:
        dt.cell(row=ms_row, column=6, value="Milestone payable").font = BOLD
        dt.cell(row=ms_row, column=9, value=ms_val).font = BOLD

    # ---- Summary
    _header(sm, PACK_SUMMARY, widths={"A": 10, "B": 22, "C": 16, "D": 28, "E": 30, "F": 9, "G": 8, "H": 11, "I": 12, "N": 13})
    m = len(pack["summary"])
    for i, r in enumerate(pack["summary"], 2):
        for j, k in enumerate(PACK_SUMMARY_KEYS, 1):
            sm.cell(row=i, column=j, value=f"=F{i}*G{i}" if k is None else r.get(k))
    stot = m + 3  # the template leaves one blank row before the totals
    sm.cell(row=stot, column=6, value=f"=SUM(F2:F{stot - 1})").font = BOLD
    sm.cell(row=stot, column=8, value=f"=SUM(H2:H{stot - 1})").font = BOLD
    if ms_val is not None:
        sm.cell(row=stot + 1, column=5, value="Milestone payable").font = BOLD
        sm.cell(row=stot + 1, column=8, value=f"='Detailed timesheet'!I{ms_row}").font = BOLD

    # ---- Budget Summary (rows 1-2 left blank as in the template)
    _header(bs, ["Budget Group", "Days", "Sandhata Value"], row=3, widths={"A": 30, "B": 10, "C": 16})
    groups = [g["Budget Group"] for g in pack["budget"]] or []
    for i, g in enumerate(groups, 4):
        bs.cell(row=i, column=1, value=g)
        bs.cell(row=i, column=2, value=f"=SUMIF('Detailed timesheet'!$D:$D,'Budget Summary'!A{i},'Detailed timesheet'!$G:$G)")
        bs.cell(row=i, column=3, value=f"=SUMIF('Detailed timesheet'!$D:$D,'Budget Summary'!A{i},'Detailed timesheet'!$I:$I)")
    t = 4 + len(groups)
    bs.cell(row=t, column=1, value="Total (as per timesheets)").font = BOLD
    bs.cell(row=t, column=2, value=f"=SUM(B4:B{t - 1})" if groups else 0).font = BOLD
    bs.cell(row=t, column=3, value=f"=SUM(C4:C{t - 1})" if groups else 0).font = BOLD
    mv = t + 3
    bs.cell(row=mv, column=1, value="Milestone Value").font = BOLD
    if ms_val is not None:
        bs.cell(row=mv, column=3, value=f"='Detailed timesheet'!I{ms_row}")
    iv = mv + 2
    bs.cell(row=iv, column=1, value="Invoice Value").font = BOLD
    bs.cell(row=iv, column=2, value=f"=B{t}")
    bs.cell(row=iv, column=3, value=f"=MIN(C{t},C{mv})" if ms_val is not None else f"=C{t}").font = BOLD
    money = {bs: "C", sm: "GH", dt: "HI"}
    for ws, cols in money.items():
        for row in ws.iter_rows(min_row=2):
            for c in row:
                if c.column_letter in cols and c.value is not None:
                    c.number_format = MONEY_FMT
    return _save(wb)
