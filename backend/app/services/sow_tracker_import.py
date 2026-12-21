"""Import the client SOW tracker (story E12-S04): the inverse of client_outputs.sow_tracker_xlsx.

* A row matches an existing SOW by its Sandhata Ref (the SOW number). The SOW column is the client division, not a key.
* A row with an unknown ref creates a SOW on the chosen project, else on the account's latest open project.
* Each cell is compared with what the tracker export shows today; only cells that differ are written, so uploading
  the same file again changes nothing, and the export after an import shows the uploaded values.
* Empty cells and "N/A" never clear a field.
* Contract fields (description, type, value, currency, dates) change only on Draft SOWs; on other SOWs a difference
  is reported as a note (BR-03: signed SOWs are locked, use an extension).
* Client PO and intermediary (e.g. RICOH) PO numbers create or complete received POs on the SOW.
"""
import io
import re
from datetime import date, datetime

from sqlalchemy.orm import Session

from ..models import Account, FxRate, Project, PurchaseOrder, Sow, User
from . import client_outputs as co
from .common import parse_date, r2


class TrackerError(ValueError):
    """The file as a whole cannot be read; the message is shown to the user."""


MAX_BLANK_ROWS = 200  # client trackers are formatted far below the last row: stop after this many empty rows
LOCKED_FIELDS = {"title": "description", "billing_model": "type", "value": "value", "currency": "currency",
                 "start_date": "start date", "end_date": "end date"}
NA = {"", "n/a", "na", "-", "—"}
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
NOTE_LINE = re.compile(r"^\s*(\d{1,2})(?:st|nd|rd|th)?[\s\-/]+([A-Za-z]{3})[A-Za-z]*\.?(?:[\s\-/]+(\d{4}))?\s*[-–:]\s*(.+)$")


def _norm(h) -> str:
    return re.sub(r"\s+", " ", str(h or "")).strip().lower()


def _columns(headers: list, acc: Account) -> dict[str, int]:
    """Row key (as in sow_tracker_rows) -> column index, from the tracker's own header names."""
    full = (acc.name.split()[0] if acc.name else "client").lower()
    short = co.client_short(acc).lower()
    fixed = {"sow": "SOW", "fy": "FY", "sandhata ref": "Sandhata Ref", "sow description": "SOW Description", "type": "Type",
             "sandhata spoc": "Sandhata SPOC", "sow value (gbp)": "SOW Value (GBP)", "start date": "Start Date",
             "end date": "End Date", "ff raised date": "Portal Raised", "ff review date": "Portal Review",
             "ff accept date": "Portal Accept", "ff approval date": "Portal Approval", "sow status": "SOW status",
             "status update": "Status Update"}
    cols: dict[str, int] = {}
    pos = []
    for i, raw in enumerate(headers):
        h = _norm(raw)
        if not h:
            continue
        key = fixed.get(h)
        if not key:
            if h.startswith("ff number") or h.startswith("client ref"):
                key = "Client Ref"
            elif h.startswith("sow value (") or h.startswith("sow value("):
                key = "SOW Value (Other)"
            elif h.endswith(" manager"):
                key = "Client Manager"
            elif h.endswith("po spoc"):
                key = "Client PO SPOC"
            elif h.startswith("sent to"):
                key = "Sent to Client"
            elif h.endswith(" po"):
                pos.append((i, raw))
                continue
        if key and key not in cols:
            cols[key] = i
    # PO columns: the client's own ("Vodafone PO" / "VF PO") and an intermediary's ("RICOH PO")
    issuers: dict[str, str] = {}
    for i, raw in pos:
        name = re.sub(r"\s+", " ", str(raw)).strip()[:-3].strip()
        if name.lower() in (full, short, "client") and "Client PO" not in cols:
            cols["Client PO"], issuers["Client PO"] = i, acc.name.split()[0] if acc.name else name
        elif "Intermediary PO" not in cols:
            cols["Intermediary PO"], issuers["Intermediary PO"] = i, name
    cols["_issuers"] = issuers  # type: ignore[assignment]
    return cols


def read_tracker(raw: bytes, acc: Account) -> tuple[dict, list[tuple[int, list]]]:
    """The sheet whose header row has 'Sandhata Ref' (searched in the first 30 rows), as (row number, cells)."""
    from openpyxl import load_workbook
    try:
        wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    except Exception:
        raise TrackerError("Could not read the Excel file. Save it as .xlsx and try again.") from None
    for ws in wb.worksheets:
        rows, header_at, blank = [], None, 0
        for n, r in enumerate(ws.iter_rows(values_only=True), start=1):
            r = list(r)
            if header_at is None:
                if any(_norm(v) == "sandhata ref" for v in r):
                    header_at, headers = n, r
                elif n >= 30:
                    break
                continue
            if all(v is None or str(v).strip() == "" for v in r):
                blank += 1
                if blank >= MAX_BLANK_ROWS:
                    break
                continue
            blank = 0
            rows.append((n, r))
        if header_at is not None:
            cols = _columns(headers, acc)
            return cols, rows
    raise TrackerError("No SOW tracker found: expected a header row with 'Sandhata Ref', 'SOW Description' and the other tracker columns.")


# ---------------------------------------------------------------- cell values
def _blank(v) -> bool:
    return v is None or (isinstance(v, str) and v.strip().lower() in NA)


def _text(v) -> str | None:
    if _blank(v):
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if isinstance(v, (datetime, date)):
        return (v.date() if isinstance(v, datetime) else v).isoformat()
    return str(v).strip()


def _date(v) -> date | None:
    if _blank(v):
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return parse_date(str(v).strip())


def _money(v) -> float | None:
    if _blank(v):
        return None
    if isinstance(v, (int, float)):
        return r2(v)
    return r2(float(str(v).replace(",", "").replace("£", "").replace("€", "").replace("₹", "").strip()))


def _same(a, b) -> bool:
    """Cell value vs what the export shows today."""
    if isinstance(a, datetime):
        a = a.date()
    if isinstance(b, datetime):
        b = b.date()
    if isinstance(b, str) and isinstance(a, date):
        try:
            b = date.fromisoformat(b[:10])
        except ValueError:
            pass
    if _blank(a) and _blank(b):
        return True
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return r2(a) == r2(b)
    return _text(a) == _text(b)


def _note_lines(text) -> list[str]:
    return [ln.strip() for ln in str(text or "").splitlines() if ln.strip()]


def _note(line: str, today: date) -> dict:
    """'05th Dec - Received PO' -> {on: <the latest 5 Dec not after today>, text}. Lines without a date keep no date."""
    m = NOTE_LINE.match(line)
    if m and m.group(2).lower() in MONTHS:
        day, mon = int(m.group(1)), MONTHS[m.group(2).lower()]
        year = int(m.group(3)) if m.group(3) else today.year
        try:
            on = date(year, mon, day)
            if not m.group(3) and on > today:
                on = date(year - 1, mon, day)
            return {"on": on.isoformat(), "text": m.group(4).strip()}
        except ValueError:
            pass
    return {"on": None, "text": line}


def _note_key(n: dict) -> tuple:
    return ((n["on"] or "")[5:10], re.sub(r"\s+", " ", n["text"]).strip().lower())


# ---------------------------------------------------------------- import
def _users(db: Session) -> list[User]:
    return db.query(User).filter(User.active.is_(True)).all()


def _match_user(users: list[User], name: str) -> User | None:
    n = name.strip().lower()
    exact = [u for u in users if (u.name or "").strip().lower() == n]
    if len(exact) == 1:
        return exact[0]
    first = [u for u in users if (u.name or "").lower().split()[:1] == [n]]
    return first[0] if len(first) == 1 else None


def _currency_for(db: Session, sow: Sow | None, project: Project, gbp: float | None, other: float) -> str | None:
    """Currency of the 'SOW Value (Euro / INR)' column. The guess from FX rates assumes GBP is the reporting currency
    (FxRate.rate_to_reporting converts to GBP), as the tracker's 'SOW Value (GBP)' column does."""
    if sow and sow.currency != "GBP":
        return sow.currency
    if project.currency != "GBP":
        return project.currency
    if gbp:
        best, gap = None, None
        for fx in db.query(FxRate).filter(FxRate.currency != "GBP"):
            g = abs(other * fx.rate_to_reporting - gbp) / gbp
            if gap is None or g < gap:
                best, gap = fx.currency, g
        if best and gap is not None and gap < 0.1:
            return best
    return None


def import_tracker(db: Session, raw: bytes, acc: Account, project: Project | None, user: User, today: date | None = None) -> dict:
    today = today or date.today()
    cols, rows = read_tracker(raw, acc)
    if "Sandhata Ref" not in cols or "SOW Description" not in cols:
        raise TrackerError("Expected the SOW tracker columns, at least 'Sandhata Ref' and 'SOW Description'.")
    issuers = cols.pop("_issuers")
    users = _users(db)
    report = {"rows": len(rows), "created": 0, "updated": 0, "unchanged": 0, "skipped": [], "notes": [], "sows": []}
    seen: dict[str, int] = {}
    shown = {r["sow_id"]: r for r in co.sow_tracker_rows(db, acc.id)}  # what the export shows before this upload
    open_project = project or (db.query(Project).filter(Project.account_id == acc.id, Project.status != "Closed")
                               .order_by(Project.id.desc()).first())

    for n, cells in rows:
        def cell(k, cells=cells):
            return cells[cols[k]] if k in cols and cols[k] < len(cells) else None

        ref = _text(cell("Sandhata Ref"))
        notes: list[str] = []

        def skip(reason, n=n, ref=ref):
            report["skipped"].append({"row": n, "ref": ref, "reason": reason})

        if not ref:
            skip("No Sandhata Ref: the SOW number is needed to match or create the SOW")
            continue
        if ref in seen:
            skip(f"Sandhata Ref {ref} is repeated: already read on row {seen[ref]}")
            continue
        seen[ref] = n
        s = db.query(Sow).filter(Sow.number == ref).first()
        created = False
        if s:
            p = db.get(Project, s.project_id)
            if p.account_id != acc.id:
                skip(f"SOW {ref} belongs to {db.get(Account, p.account_id).name}, not {acc.name}")
                continue
            current = shown.get(s.id, {})
        elif not open_project:
            skip(f"No open project on {acc.name}: choose the project for new SOWs")
            continue
        # each row in its own savepoint: a row that fails half way leaves nothing behind
        sp = db.begin_nested()
        if not s:
            p = open_project
            title = _text(cell("SOW Description")) or ref
            s = Sow(number=ref, project_id=p.id, title=title[:300], billing_model="Time & Material", currency=p.currency,
                    entity_code=p.entity_code, value=0, status="Draft", sections=[{"title": "Scope", "body": ""}], status_notes=[],
                    history=[{"at": datetime.utcnow().isoformat(), "by": user.name, "from": None, "to": "Draft",
                              "comment": "Imported from the SOW tracker"}])
            db.add(s)
            db.flush()
            created, current = True, {}
        try:
            changed = _apply_row(db, s, p, acc, cell, current, users, issuers, notes, today,
                                 editable=created or s.status == "Draft", by=user.name)
            if created:
                _initial_status(db, s, p, cell, user, notes)
            db.flush()
        except ValueError as e:
            sp.rollback()
            skip(str(e))
            continue
        sp.commit()
        if created:
            report["created"] += 1
            result = "created"
        elif changed:
            report["updated"] += 1
            result = "updated"
        else:
            report["unchanged"] += 1
            result = "unchanged"
        report["sows"].append({"row": n, "ref": ref, "sow_id": s.id, "result": result, "changed": sorted(changed)})
        report["notes"] += [{"row": n, "ref": ref, "note": x} for x in notes]
        db.flush()
    return report


def _apply_row(db, s: Sow, p: Project, acc: Account, cell, current: dict, users, issuers, notes, today, editable: bool,
               by: str = "SOW tracker import") -> set:
    changed: set[str] = set()

    def put(field, value):
        if getattr(s, field) != value:
            setattr(s, field, value)
            changed.add(field)

    def differs(key):
        v = cell(key)
        return not _blank(v) and not _same(v, current.get(key))

    def contract(field, value):
        if getattr(s, field) == value:
            return
        if editable:
            put(field, value)
        else:
            notes.append(f"SOW is {s.status}: {LOCKED_FIELDS[field]} not changed (use an extension SOW)")

    # parse every date first, so a bad date skips the row before anything is written
    dates = {}
    for key in ("Start Date", "End Date", "Sent to Client", "Portal Raised", "Portal Review", "Portal Accept", "Portal Approval"):
        try:
            dates[key] = _date(cell(key))
        except ValueError:
            raise ValueError(f"{key}: '{cell(key)}' is not a date") from None
    try:
        gbp, other = _money(cell("SOW Value (GBP)")), _money(cell("SOW Value (Other)"))
    except ValueError:
        raise ValueError("SOW Value is not a number") from None
    if editable:
        start = dates["Start Date"] if differs("Start Date") else s.start_date
        end = dates["End Date"] if differs("End Date") else s.end_date
        if start and end and end < start:
            raise ValueError("End Date is before Start Date")

    # paperwork fields: always editable
    if differs("SOW"):
        put("client_division", _text(cell("SOW"))[:60])
    if differs("Client Ref"):
        put("client_ref", _text(cell("Client Ref"))[:200])
    if differs("Client Manager"):
        put("client_manager", _text(cell("Client Manager"))[:100])
    if differs("Client PO SPOC"):
        put("client_po_contact", _text(cell("Client PO SPOC"))[:100])
    if differs("Sandhata SPOC"):
        name = _text(cell("Sandhata SPOC"))
        u = _match_user(users, name)
        if u:
            put("spoc_id", u.id)
        else:
            notes.append(f"Sandhata SPOC '{name}' is not a Project 360 user: SPOC not set")
    if differs("Sent to Client"):
        put("sent_on", dates["Sent to Client"])
    for key, field in (("Portal Raised", "portal_raised_on"), ("Portal Review", "portal_reviewed_on"),
                       ("Portal Accept", "portal_accepted_on"), ("Portal Approval", "portal_approved_on")):
        if differs(key):
            put(field, dates[key])

    # contract fields: Draft (or new) SOWs only
    if differs("SOW Description"):
        contract("title", _text(cell("SOW Description"))[:300])
    if differs("Type"):
        t = _text(cell("Type")).lower()
        if t.startswith("fixed"):
            contract("billing_model", s.billing_model if s.billing_model in ("Fixed Price", "Milestone") else "Fixed Price")
        elif t in ("t&m", "t & m", "time & material", "time and material", "tm"):
            contract("billing_model", "Time & Material" if s.billing_model in ("Fixed Price", "Milestone") else s.billing_model)
        else:
            notes.append(f"Type '{cell('Type')}' is not Fixed or T&M: type not changed")
    cur = _currency_for(db, s, p, gbp, other) if other is not None else None
    if other is not None and not cur and s.currency == "GBP" and gbp is not None and r2(s.value or 0) == gbp:
        pass  # unknown currency already resolved to the GBP value on an earlier upload: nothing to change or report
    elif other is not None and differs("SOW Value (Other)"):
        if cur:
            contract("currency", cur)
            contract("value", other)
        elif gbp is not None and editable:
            contract("currency", "GBP")
            contract("value", gbp)
            notes.append("Currency of SOW Value (Euro / INR) is unknown: the GBP value is used; check the SOW value and currency")
        else:
            notes.append("SOW Value (Euro / INR) given but its currency is unknown: value not changed")
    elif other is None and gbp is not None and differs("SOW Value (GBP)"):
        contract("currency", "GBP")
        contract("value", gbp)
    if differs("Start Date"):
        contract("start_date", dates["Start Date"])
    if differs("End Date"):
        contract("end_date", dates["End Date"])

    # procurement route, when not set yet
    if not s.procurement_route:
        if any(dates[k] for k in ("Portal Raised", "Portal Review", "Portal Accept", "Portal Approval")):
            put("procurement_route", "Fieldglass")
        elif _text(cell("Intermediary PO")):
            put("procurement_route", "Intermediary")

    db.flush()
    # purchase orders
    for key in ("Client PO", "Intermediary PO"):
        number = _text(cell(key))
        if number:
            _po(db, s, number[:60], issuers.get(key) or key.split()[0], changed, notes)

    # FY: keep an override only when it differs from the one worked out from the dates
    if differs("FY"):
        fy, before = _text(cell("FY"))[:30], s.fy_label
        s.fy_label = None
        s.fy_label = None if co.fy_label(s) == fy else fy
        if s.fy_label != before:
            changed.add("fy_label")
    # SOW status: keep an override only when it differs from the PO-derived one
    st = _text(cell("SOW status"))
    if st:
        st = st.capitalize()
        if st not in ("Open", "Closed"):
            notes.append(f"SOW status '{cell('SOW status')}' is not Open or Closed: not changed")
        else:
            received = db.query(PurchaseOrder).filter(PurchaseOrder.sow_id == s.id, PurchaseOrder.status.in_(("Received", "Closed")),
                                                      PurchaseOrder.po_number.isnot(None)).count()
            put("tracker_status", None if st == ("Closed" if received else "Open") else st)
    # status update: add the lines the export does not show yet (never removes notes)
    # compared as (day and month, text): the export writes '05th Dec - x', the file may say '5th Dec - x' or '5 Dec - x'
    shown = {_note_key(_note(ln, today)) for ln in _note_lines(current.get("Status Update"))}
    new = []
    for ln in _note_lines(cell("Status Update")):
        nt = _note(ln, today)
        if _note_key(nt) not in shown:
            shown.add(_note_key(nt))
            new.append({**nt, "by": by})
    if new:
        s.status_notes = list(s.status_notes or []) + new
        changed.add("status_notes")
    return changed


def _po(db: Session, s: Sow, number: str, issuer: str, changed: set, notes: list):
    pos = db.query(PurchaseOrder).filter(PurchaseOrder.sow_id == s.id).order_by(PurchaseOrder.id).all()
    po = next((x for x in pos if x.po_number == number), None)
    if po is None:
        other = db.query(PurchaseOrder).filter(PurchaseOrder.po_number == number, PurchaseOrder.sow_id != s.id).first()
        if other:
            notes.append(f"PO {number} is already on SOW {db.get(Sow, other.sow_id).number}: not added")
            return
        po = next((x for x in pos if not x.po_number and x.status in ("Requested", "Awaiting Client Approval")), None)
        if po is None:
            po = PurchaseOrder(sow_id=s.id, amount=r2(s.value or 0), currency=s.currency, requested_on=None,
                               notes="Imported from the SOW tracker")
            db.add(po)
            notes.append(f"PO {number}: amount assumed = SOW value ({r2(s.value or 0):,.2f} {s.currency}); check it on Purchase orders")
            notes.append(f"PO {number}: validity not set")
        po.po_number = number
        changed.add("purchase_orders")
    if po.status not in ("Received", "Closed"):
        po.status, po.next_follow_up = "Received", None
        changed.add("purchase_orders")
    if not po.issued_by:
        po.issued_by = issuer
        changed.add("purchase_orders")
    db.flush()


def _initial_status(db: Session, s: Sow, p: Project, cell, user: User, notes: list):
    """A SOW on the tracker is paperwork already under way: Signed once a PO or a Fieldglass approval is recorded,
    Sent to Client once it has been sent, else Draft. Set directly, without the sow.signed event; a Signed SOW with no PO gets a PO request here, as
    raise_po_request does on signature, and the project dates are set if empty."""
    has_po = any(_text(cell(k)) for k in ("Client PO", "Intermediary PO"))
    if has_po or s.portal_approved_on or (_text(cell("SOW status")) or "").lower() == "closed":
        to = "Signed"
    elif s.sent_on:
        to = "Sent to Client"
    else:
        return
    s.status = to
    s.history = list(s.history or []) + [{"at": datetime.utcnow().isoformat(), "by": user.name, "from": "Draft", "to": to,
                                          "comment": "Status from the SOW tracker import"}]
    if to != "Signed":
        return
    # what the sow.signed event does (raise_po_request), which the import does not emit
    if not db.query(PurchaseOrder).filter(PurchaseOrder.sow_id == s.id).first():
        db.add(PurchaseOrder(sow_id=s.id, status="Requested", amount=r2(s.value or 0), currency=s.currency,
                             requested_on=s.portal_approved_on or s.sent_on or date.today(), next_follow_up=date.today(),
                             notes="Raised by the SOW tracker import: signed SOW with no PO number on the tracker."))
        notes.append("Signed with no PO number: a PO request was raised")
    if not p.start_date:
        p.start_date, p.end_date = s.start_date, s.end_date
