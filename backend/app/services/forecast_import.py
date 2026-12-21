"""Upload the rate card, and a SOW's forecast workbook priced from it (story E06-S04).

Rate card (Excel or CSV): Class, Role, Location, Currency, Day Rate, Valid From, Valid To. A row is identified by class,
role and location (ignoring spaces at the ends and case), currency and Valid From, so uploading again updates the day
rate and Valid To in place; a new Valid From adds the next rate period. The file has no day cost: a new row gets cost 0
and is reported as 'cost not set' (Finance adds it in Admin > Rate card); an existing row keeps its cost.

Forecast workbook (the forecast template): the SOW sheet holds working days per month and location, then a table with
Class, Role, Location, FTE, one column per month and Mandays, then a 'Total' row, and a milestone table (Milestone Name,
% of payment, Milestone Date). Cell values are the ones Excel saved with the formulas. Where Excel saved none (a workbook
written by a script), a line cell is worked out only when its formula is the template's ROUNDUP(FTE x days used, 0)
with an optional +/- adjustment and the days used is a number; otherwise the line is skipped and the user is asked to
save the workbook in Excel first. Each line's day rate comes from the rate card valid in each month; a line whose months
have two rates becomes one forecast line per rate. Uploading replaces the SOW's forecast; milestones are created or
updated by name with amount = % x total forecast value.
"""
import io
import math
import re
from datetime import date, datetime

from openpyxl.utils import get_column_letter
from sqlalchemy.orm import Session

from ..models import Approval, ForecastLine, Milestone, RateCard, Sow, User
from . import controls
from .common import parse_date, r2
from .reference_upload import UploadError, _cell, _columns

MAX_BYTES = 10 * 1024 * 1024
MAX_LINES = 1000  # rows read below the header (and searched for the milestone table)
SAVE_FIRST = "save the workbook in Excel first so its formulas have values"
norm = controls.norm

# ------------------------------------------------------------------ rate card
CARD_COLUMNS = {
    "grade": ["class", "grade", "band"],
    "role": ["role", "roletitle"],
    "location": ["location"],
    "currency": ["currency", "ccy"],
    "rate": ["dayrate", "billrate", "billrateday", "rate"],
    "valid_from": ["validfrom", "from", "startdate"],
    "valid_to": ["validto", "to", "enddate"],
}
CARD_LABELS = {"grade": "Class", "role": "Role", "location": "Location", "currency": "Currency", "rate": "Day Rate"}
LIMITS = {"grade": 40, "role": 100, "location": 20}


def _number(v):
    if isinstance(v, bool):
        raise ValueError
    n = float(str(v).replace(",", "").strip()) if isinstance(v, str) else float(v)
    if not math.isfinite(n):
        raise ValueError
    return n


def _as_date(v, label) -> date | None:
    if v in (None, ""):
        return None
    if isinstance(v, datetime):
        return v.date()
    try:
        return parse_date(v)
    except ValueError:
        raise ValueError(f"{label} is not a date") from None


def _text(v) -> str:
    return f"{v:g}" if isinstance(v, float) else str(v or "").strip()


def card_key(grade, role, location, currency, valid_from) -> tuple:
    return norm(grade), norm(role), norm(location), (currency or "").upper(), valid_from


def upload_rate_card(db: Session, rows: list[tuple[int, dict]]) -> dict:
    if not rows:
        raise UploadError("The file has no rate rows.")
    cols = _columns(rows, CARD_COLUMNS)
    missing = [label for k, label in CARD_LABELS.items() if k not in cols]
    if missing:
        raise UploadError(f"The rate card needs the columns Class, Role, Location, Currency and Day Rate (Valid From and "
                          f"Valid To are optional). Missing: {', '.join(missing)}.")
    index = {card_key(c.grade, c.role, c.location, c.currency, c.valid_from): c for c in db.query(RateCard)}
    out = {"rows": len(rows), "created": 0, "updated": 0, "unchanged": 0, "skipped": [], "cost_not_set": 0}
    seen: dict[tuple, int] = {}
    for n, row in rows:
        try:
            vals = {}
            for k in ("grade", "role", "location"):
                vals[k] = _text(_cell(row, cols, k))
                if not vals[k]:
                    raise ValueError(f"{CARD_LABELS[k]} is empty")
                if len(vals[k]) > LIMITS[k]:
                    raise ValueError(f"{CARD_LABELS[k]} is longer than {LIMITS[k]} characters")
            currency = _text(_cell(row, cols, "currency")).upper()
            if not re.fullmatch(r"[A-Z]{3}", currency):
                raise ValueError("Currency must be a 3-letter code such as GBP")
            try:
                rate = _number(_cell(row, cols, "rate"))
            except (TypeError, ValueError):
                raise ValueError("Day Rate must be a number above 0") from None
            if rate <= 0:
                raise ValueError("Day Rate must be a number above 0")
            vf = _as_date(_cell(row, cols, "valid_from"), "Valid From")
            vt = _as_date(_cell(row, cols, "valid_to"), "Valid To")
            if vf and vt and vt < vf:
                raise ValueError("Valid To is before Valid From")
        except ValueError as e:
            out["skipped"].append({"row": n, "reason": str(e)})
            continue
        key = card_key(vals["grade"], vals["role"], vals["location"], currency, vf)
        if key in seen:
            out["skipped"].append({"row": n, "reason": f"Same class, role, location, currency and Valid From as row {seen[key]}"})
            continue
        seen[key] = n
        card = index.get(key)
        if card is None:
            card = RateCard(grade=vals["grade"], role=vals["role"], location=vals["location"], currency=currency,
                            bill_rate_day=r2(rate), cost_rate_day=0, valid_from=vf, valid_to=vt)
            db.add(card)
            index[key] = card
            out["created"] += 1
        elif abs(card.bill_rate_day - r2(rate)) > 0.004 or card.valid_to != vt:
            card.bill_rate_day, card.valid_to = r2(rate), vt
            out["updated"] += 1
        else:
            out["unchanged"] += 1
        if not card.cost_rate_day:
            out["cost_not_set"] += 1
    db.flush()
    return out


# ------------------------------------------------------------------ forecast workbook
MONTH_NAMES = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
FULL_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
               "november", "december"]
REF = r"\$?([A-Z]{1,3})\$?(\d+)"
ROUNDUP = re.compile(rf"^=\s*ROUNDUP\(\s*{REF}\s*\*\s*{REF}\s*,\s*0\s*\)\s*(?:([+-])\s*(\d+(?:\.\d+)?))?\s*$", re.I)


def _h(v) -> str:
    return re.sub(r"[^a-z0-9%]", "", str(v or "").lower())


def month_key(v) -> str | None:
    """'Apr'26', 'Apr-2026', 'April 2026', '2026-04' or a date -> '2026-04'."""
    if isinstance(v, (datetime, date)):
        return f"{v.year:04d}-{v.month:02d}"
    s = str(v or "").strip()
    m = re.fullmatch(r"(\d{4})-(\d{1,2})", s)
    if m and 1 <= int(m[2]) <= 12:
        return f"{int(m[1]):04d}-{int(m[2]):02d}"
    m = re.fullmatch(r"([A-Za-z]{3,9})\.?[\s'’`\-/]*(\d{2}|\d{4})", s)
    if not m:
        return None
    name = m[1].lower()
    idx = next((i for i, full in enumerate(FULL_MONTHS) if full.startswith(name) and name[:3] == MONTH_NAMES[i]), None)
    if idx is None:
        return None
    year = int(m[2]) + (2000 if len(m[2]) == 2 else 0)
    return f"{year:04d}-{idx + 1:02d}"


def _num_or_none(v):
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    try:
        return _number(v)
    except (TypeError, ValueError):
        return "nan"


def find_table(ws) -> dict | None:
    """The forecast table's header row: Class, Role, Location and at least one month column."""
    for r in range(1, min(ws.max_row, 60) + 1):
        heads = {c: ws.cell(r, c).value for c in range(1, min(ws.max_column, 80) + 1)}
        by = {}
        for c, v in heads.items():
            by.setdefault(_h(v), c)
        if not {"class", "role", "location"} <= by.keys():
            continue
        months = {c: month_key(v) for c, v in heads.items() if month_key(v)}
        if not months:
            continue
        return {"row": r, "grade": by["class"], "role": by["role"], "location": by["location"], "fte": by.get("fte"),
                "months": months, "labels": {c: str(heads[c]).strip() if not isinstance(heads[c], (date, datetime)) else
                                             heads[c].strftime("%b'%y") for c in months},
                "mandays": by.get("mandays") or by.get("totalmandays"), "rate": by.get("applicabledayrate") or by.get("dayrate")}
    return None


def pick_sheet(vals_wb, sow: Sow, sheet: str | None):
    tables = {ws.title: (ws, t) for ws in vals_wb.worksheets if (t := find_table(ws))}
    if not tables:
        raise UploadError("No sheet has the forecast table (a header row with Class, Role, Location, FTE and the months).")
    if sheet:
        if sheet.strip() not in tables:
            raise UploadError(f"Sheet '{sheet.strip()}' has no forecast table. Sheets with one: {', '.join(tables)}.")
        return tables[sheet.strip()]
    refs = {_h(x) for x in [sow.number, sow.fieldglass_sow_id, *(sow.client_ref or "").splitlines()] if _h(x)}
    named = [t for name, t in tables.items() if _h(name) in refs]
    if len(named) == 1:
        return named[0]
    if len(tables) == 1:
        return next(iter(tables.values()))
    raise UploadError(f"The workbook has several forecast sheets ({', '.join(tables)}). Enter the sheet name and upload again.")


def _period(ws) -> tuple[date | None, date | None]:
    found = {}
    for r in range(1, min(ws.max_row, 9) + 1):
        for c in range(1, min(ws.max_column, 40)):
            h = _h(ws.cell(r, c).value)
            if h in ("startdate", "enddate"):
                try:
                    found[h] = _as_date(ws.cell(r, c + 1).value, h)
                except ValueError:
                    pass
    return found.get("startdate"), found.get("enddate")


def work_out(formula: str, r: int, col: int, fte_col: int | None, vals_ws) -> float | None:
    """A line cell Excel saved without a value: only the template's =ROUNDUP(FTE x days used, 0) [+/- n] is worked out,
    and only when the FTE and the days used are numbers. Anything else returns None (the line is skipped)."""
    m = ROUNDUP.match(formula or "")
    if not m or fte_col is None:
        return None
    a, b = (m[1].upper(), int(m[2])), (m[3].upper(), int(m[4]))
    fte_ref = (get_column_letter(fte_col), r)
    if a == fte_ref:
        other = b
    elif b == fte_ref:
        other = a
    else:
        return None
    if other[0] != get_column_letter(col):
        return None
    fte, used = _num_or_none(vals_ws.cell(r, fte_col).value), _num_or_none(vals_ws[f"{other[0]}{other[1]}"].value)
    if not isinstance(fte, float) or not isinstance(used, float) or fte < 0 or used < 0:
        return None
    days = math.ceil(round(fte * used, 9))
    if m[5]:
        days += float(m[6]) if m[5] == "+" else -float(m[6])
    return days


def _clean(n: float):
    return int(n) if float(n).is_integer() else r2(n)


def read_lines(vals_ws, form_ws, t: dict, currency: str, cards: list[RateCard], out: dict) -> list[dict]:
    lines = []
    first_month_col = min(t["months"])
    for r in range(t["row"] + 1, min(vals_ws.max_row, t["row"] + MAX_LINES) + 1):
        if any(_h(vals_ws.cell(r, c).value) == "total" for c in range(1, first_month_col)):
            break
        grade, role, loc = (_text(vals_ws.cell(r, t[k]).value) for k in ("grade", "role", "location"))
        raw_days = [vals_ws.cell(r, c).value for c in t["months"]]
        if not (grade or role or loc) and all(v in (None, "") for v in raw_days):
            continue
        out["lines_read"] += 1

        def skip(reason, r=r):
            out["skipped"].append({"row": r, "reason": reason})

        empty = next((label for k, label in CARD_LABELS.items() if k in ("grade", "role", "location")
                      and not {"grade": grade, "role": role, "location": loc}[k]), None)
        if empty:
            skip(f"{empty} is empty")
            continue
        too_long = next((k for k, v in (("grade", grade), ("role", role), ("location", loc)) if len(v) > LIMITS[k]), None)
        if too_long:
            skip(f"{CARD_LABELS[too_long]} is longer than {LIMITS[too_long]} characters")
            continue
        fte = _num_or_none(vals_ws.cell(r, t["fte"]).value) if t["fte"] else None
        if fte == "nan" or (isinstance(fte, float) and fte < 0):
            skip("FTE is not a number of 0 or more")
            continue
        days, reason = {}, None
        for c, month in t["months"].items():
            v = vals_ws.cell(r, c).value
            if v is None or (isinstance(v, str) and not v.strip()):
                f = form_ws.cell(r, c).value
                if isinstance(f, str) and f.startswith("="):
                    v = work_out(f, r, c, t["fte"], vals_ws)
                    if v is None:
                        reason = f"{t['labels'][c]}: {SAVE_FIRST}"
                        break
                else:
                    continue
            n = _num_or_none(v)
            if n == "nan" or n < 0:
                reason = f"{t['labels'][c]} must be a number of days of 0 or more"
                break
            if n:
                days[month] = days.get(month, 0) + n
        if reason:
            skip(reason)
            continue
        if not days:
            skip("No forecast days")
            continue
        groups: dict[int, tuple[RateCard, dict]] = {}
        for month in sorted(days):
            card = controls.find_rate(None, role, loc, currency, grade, date(int(month[:4]), int(month[5:]), 1), cards)
            if card is None:
                reason = f"No rate on the rate card for {grade} / {role} / {loc} in {currency} valid in {month}"
                break
            groups.setdefault(id(card), (card, {}))[1][month] = _clean(days[month])
        if reason:
            skip(reason)
            continue
        total = sum(days.values())
        if t["mandays"]:
            given = _num_or_none(vals_ws.cell(r, t["mandays"]).value)
            if isinstance(given, float) and abs(given - total) > 0.005:
                out["warnings"].append({"row": r, "message": f"Row {r}: Mandays {given:g} differs from the months' total {total:g}; the months are used"})
        if t["rate"]:
            given = _num_or_none(vals_ws.cell(r, t["rate"]).value)
            used = sorted({c.bill_rate_day for c, _ in groups.values()})
            if isinstance(given, float) and any(abs(given - u) > 0.005 for u in used):
                out["warnings"].append({"row": r, "message": f"Row {r}: the workbook's day rate {given:g} is not used; "
                                                             f"the rate card gives {', '.join(f'{u:g}' for u in used)}"})
        lines.append({"row": r, "grade": grade, "role": role, "location": loc, "fte": fte,
                      "parts": list(groups.values())})
    return lines


def read_milestones(vals_ws, out: dict) -> list[dict] | None:
    at = next(((r, c) for r in range(1, min(vals_ws.max_row, MAX_LINES) + 1) for c in range(1, min(vals_ws.max_column, 60) + 1)
               if _h(vals_ws.cell(r, c).value) in ("milestonename", "milestone")), None)
    if not at:
        return None
    r0, name_col = at
    heads = {c: _h(vals_ws.cell(r0, c).value) for c in range(name_col + 1, min(vals_ws.max_column, name_col + 10) + 1)}
    pct_col = next((c for c, h in heads.items() if "payment" in h or h.startswith("%") or h.startswith("percent")), None)
    date_col = next((c for c, h in heads.items() if "date" in h), None)
    rows = []
    for r in range(r0 + 1, min(vals_ws.max_row, r0 + 200) + 1):
        name = _text(vals_ws.cell(r, name_col).value)
        if not name or _h(name) == "total":
            break
        # an Excel % cell holds a fraction (30% = 0.3); only text ending in '%' is divided by 100
        raw = vals_ws.cell(r, pct_col).value if pct_col else None
        if isinstance(raw, str) and raw.strip().endswith("%"):
            p = _num_or_none(raw.strip()[:-1])
            pct = p / 100 if isinstance(p, float) else None
        else:
            p = _num_or_none(raw)
            pct = p if isinstance(p, float) else None
        if pct is None or pct < 0:
            out["milestones"]["skipped"].append({"row": r, "reason": f"{name}: % of payment is not a number"})
            continue
        if pct > 1.000001:
            out["milestones"]["skipped"].append({"row": r, "reason": f"{name}: % of payment {raw} is above 100%; "
                                                                     f"enter it as a percentage (e.g. 30%)"})
            continue
        if len(name) > 200:
            out["milestones"]["skipped"].append({"row": r, "reason": "Milestone name is longer than 200 characters"})
            continue
        due = None
        if date_col:
            try:
                due = _as_date(vals_ws.cell(r, date_col).value, "Milestone Date")
            except ValueError:
                out["warnings"].append({"row": r, "message": f"Row {r}: {name}: Milestone Date is not a date; left empty"})
        rows.append({"row": r, "name": name, "pct": pct, "due": due})
    return rows


def import_forecast(db: Session, sow: Sow, raw: bytes, user: User, sheet: str | None = None) -> dict:
    from openpyxl import load_workbook
    try:
        vals_wb = load_workbook(io.BytesIO(raw), data_only=True)
        form_wb = load_workbook(io.BytesIO(raw), data_only=False)
    except Exception:
        raise UploadError("Could not read the Excel file. Save it as .xlsx and try again.") from None
    vals_ws, t = pick_sheet(vals_wb, sow, sheet)
    form_ws = form_wb[vals_ws.title]
    cards = db.query(RateCard).all()
    out = {"sheet": vals_ws.title, "lines_read": 0, "lines_created": 0, "forecast_lines": 0, "skipped": [], "warnings": [],
           "currency": sow.currency, "total_mandays": 0, "total_value": 0, "replaced_lines": 0, "applied": False,
           "milestones": {"created": 0, "updated": 0, "skipped": [], "percent_total": None}}
    lines = read_lines(vals_ws, form_ws, t, sow.currency, cards, out)
    milestones = read_milestones(vals_ws, out)
    if not lines:
        out["message"] = "Nothing was changed: no forecast line could be imported."
        return out

    # replace the SOW's forecast; people and teams already on a line of the same class, role and location are kept
    old = db.query(ForecastLine).filter(ForecastLine.sow_id == sow.id).order_by(ForecastLine.id).all()
    keep: dict[tuple, list] = {}
    for fl in old:
        if fl.employee_id or fl.team:
            keep.setdefault((norm(fl.grade), norm(fl.role), norm(fl.location)), []).append((fl.employee_id, fl.team))
    old_ids = [fl.id for fl in old] or [-1]
    for a in db.query(Approval).filter(Approval.kind == "rate_exception", Approval.entity_id.in_(old_ids), Approval.status == "Pending"):
        a.status, a.comment = "Rejected", "Withdrawn: the forecast was replaced by an upload"
    for fl in old:
        db.delete(fl)
    db.flush()
    out["replaced_lines"] = len(old)

    mandays, value, new = 0.0, 0.0, []
    for ln in lines:
        kept = keep.get((norm(ln["grade"]), norm(ln["role"]), norm(ln["location"])))
        emp, team = kept.pop(0) if kept else (None, None)
        for card, md in ln["parts"]:
            fl = ForecastLine(sow_id=sow.id, grade=ln["grade"], role=ln["role"], location=ln["location"],
                              fte=ln["fte"] if isinstance(ln["fte"], float) else None, employee_id=emp, team=team,
                              bill_rate_day=card.bill_rate_day, cost_rate_day=card.cost_rate_day or 0, mandays=md)
            db.add(fl)
            new.append(fl)
            d = sum(md.values())
            mandays += d
            value += d * card.bill_rate_day
            if not card.cost_rate_day:
                out["warnings"].append({"row": ln["row"], "message": f"Row {ln['row']}: cost not set on the rate card for "
                                                                     f"{card.grade} / {card.role} / {card.location}; cost counted as 0"})
    db.flush()
    for fl in new:
        controls.check_rate(db, fl, user, cards)
    out.update(lines_created=len(lines), forecast_lines=len(new), total_mandays=_clean(r2(mandays)), total_value=r2(value),
               applied=True)
    if abs(r2(value) - (sow.value or 0)) > 0.005:
        out["warnings"].append({"row": None, "message": f"Forecast {sow.currency} {r2(value):,.2f} differs from the SOW value "
                                                        f"{sow.currency} {sow.value or 0:,.2f}; the SOW value is not changed"})

    start, end = _period(vals_ws)
    if (start or end) and (start, end) != (sow.start_date, sow.end_date):
        out["warnings"].append({"row": None, "message": f"The workbook's period {start or '?'} to {end or '?'} differs from "
                                                        f"the SOW term {sow.start_date or '?'} to {sow.end_date or '?'}"})
    if not (start and end):
        start, end = sow.start_date, sow.end_date
    if milestones is not None:
        res = apply_milestones(db, sow, milestones, r2(value), start, end, out["warnings"])
        res["skipped"] = out["milestones"]["skipped"] + res["skipped"]
        out["milestones"].update(res)
    return out


def apply_milestones(db: Session, sow: Sow, rows: list[dict], total: float, start, end, warnings: list) -> dict:
    res = {"created": 0, "updated": 0, "percent_total": r2(sum(m["pct"] for m in rows) * 100)}
    skipped = []
    if rows and abs(res["percent_total"] - 100) > 0.001:
        warnings.append({"row": None, "message": f"Milestone percentages add up to {res['percent_total']:g}%, not 100%"})
    amounts = [r2(m["pct"] * total) for m in rows]
    if rows and abs(res["percent_total"] - 100) <= 0.001:
        amounts[-1] = r2(total - sum(amounts[:-1]))  # the rounding difference goes on the last milestone
    existing = {norm(m.name): m for m in db.query(Milestone).filter(Milestone.sow_id == sow.id).order_by(Milestone.id)}
    named = set()
    for m, amount in zip(rows, amounts, strict=True):
        named.add(norm(m["name"]))
        if m["due"] and start and end and not (start <= m["due"] <= end):
            warnings.append({"row": m["row"], "message": f"Milestone '{m['name']}' date {m['due'].isoformat()} is outside "
                                                         f"the SOW period {start.isoformat()} to {end.isoformat()}"})
        ms = existing.get(norm(m["name"]))
        if ms is None:
            db.add(Milestone(sow_id=sow.id, name=m["name"], amount=amount, due_date=m["due"]))
            res["created"] += 1
        elif ms.status != "Planned":
            skipped.append({"row": m["row"], "reason": f"{m['name']} is already {ms.status}; left as it is"})
        else:
            ms.amount, ms.due_date = amount, m["due"] or ms.due_date
            res["updated"] += 1
    for key, ms in existing.items():
        if key not in named:
            warnings.append({"row": None, "message": f"Milestone '{ms.name}' is on the SOW but not in the workbook; left as it is"})
    res["skipped"] = skipped
    return res
