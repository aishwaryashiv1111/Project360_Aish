"""C-suite financials: company P&L to EBITDA, forecast and run-rate, cash and people.

Sources, all automatic:
- GL balances per entity and month from Zoho Books / Xero (nightly), or a Finance CSV upload where an entity has no sync.
- Staff cost to company (CTC) per employee per month (payroll upload or Zoho People); a figure carries forward until replaced.
- Project 360's own invoices, reconciled work, timesheets, SOW forecasts and pipeline.

Closed months use the ledger. The current month, and any month the ledger has not reached yet, is an estimate:
revenue from Project 360, staff from CTC, overheads at the average of the last three closed months."""
import calendar
import csv
import io
import re
from collections import defaultdict
from datetime import date, datetime

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..config import settings
from ..models import (
    Budget,
    Deal,
    Employee,
    Entity,
    ForecastLine,
    GlMap,
    Invoice,
    LedgerLine,
    PayrollCost,
    Project,
    RosterEntry,
    Sow,
    Timesheet,
)
from .common import fx, month_of, r2

# ------------------------------------------------------------------ categories
CATEGORIES = {  # GL mapping targets
    "revenue": "Revenue", "other_income": "Other income", "staff": "Staff costs (salaries and employer costs)",
    "contractors": "Contractors & subcontractors", "other_direct": "Other direct costs", "premises": "Premises & facilities",
    "technology": "Technology & software", "travel": "Travel", "sales_marketing": "Sales & marketing",
    "professional_fees": "Professional fees", "admin_other": "Admin & other overheads", "depreciation": "Depreciation & amortisation",
    "finance_costs": "Finance costs", "tax": "Tax", "exclude": "Exclude from P&L",
}
LINES = [  # (key, label, section) of the management P&L
    ("revenue", "Revenue", "revenue"),
    ("delivery_staff", "Delivery staff (billable time)", "direct"), ("bench", "Bench (unbilled staff time)", "direct"),
    ("contractors", "Contractors & subcontractors", "direct"), ("other_direct", "Other direct costs", "direct"),
    ("support_staff", "Support & management staff", "overhead"), ("premises", "Premises & facilities", "overhead"),
    ("technology", "Technology & software", "overhead"), ("travel", "Travel", "overhead"),
    ("sales_marketing", "Sales & marketing", "overhead"), ("professional_fees", "Professional fees", "overhead"),
    ("admin_other", "Admin & other overheads", "overhead"),
    ("other_income", "Other income", "below"), ("depreciation", "Depreciation & amortisation", "below"),
    ("finance_costs", "Finance costs", "below"), ("tax", "Tax", "below"),
]
DIRECT = [k for k, _, s in LINES if s == "direct"]
OVERHEAD = [k for k, _, s in LINES if s == "overhead"]
RUN_RATE = ["other_direct", "premises", "technology", "travel", "sales_marketing", "professional_fees", "admin_other",
            "other_income", "depreciation", "finance_costs", "tax"]  # estimated from the last closed months
RULES = [  # first match wins; checked against the account name
    ("depreciation", r"depreciat|amorti[sz]"),
    ("tax", r"income tax|corporation tax|deferred tax|tax expense|current tax"),
    ("finance_costs", r"interest|bank charge|finance cost|exchange (loss|difference)|forex|loan"),
    ("contractors", r"contractor|sub-?contract|freelanc|outsourc"),
    ("staff", r"salar|wage|payroll|bonus|pension|gratuity|provident|\bpf\b|\besi\b|national insurance|employer|staff|incentive|medical|leave encash"),
    ("premises", r"rent|lease|office|utilit|electric|maintenance|facilit|cowork|water|housekeeping"),
    ("technology", r"software|licen[cs]e|subscription|cloud|\baws\b|azure|hosting|internet|telephone|broadband|computer|saas|\bit\b"),
    ("travel", r"travel|hotel|flight|air ?fare|conveyance|accommodation|mileage|taxi|visa"),
    ("sales_marketing", r"marketing|advert|sponsor|event|business development|entertain|commission|promotion|website"),
    ("professional_fees", r"legal|audit|accountan|professional|consult|recruit"),
]
LOCATION_ENTITY = {"india": "IN", "uk": "UK", "united kingdom": "UK", "usa": "US", "us": "US", "united states": "US", "uae": "AE", "dubai": "AE"}
FIN_ROLES = ("management", "finance")  # plus admin, via require()


def entity_of(e: Employee) -> str:
    return LOCATION_ENTITY.get((e.location or "").strip().lower(), "IN")


def categorise(name: str, typ: str | None, maps: dict | None = None, code: str | None = None) -> tuple[str, bool]:
    """(category, guessed). An explicit GL mapping wins; otherwise the account type, then keywords in the name."""
    if maps is not None:
        hit = maps.get((code or "", name)) or maps.get(("", name))
        if hit:
            return hit, False
    t, n = (typ or "").lower(), (name or "").lower()
    if "other income" in t or ("income" in t and re.search(r"interest received|other income|gain", n)):
        return "other_income", False
    if "income" in t or "revenue" in t or "sales" in t.split() or t in ("operating income", "trading income"):
        return "revenue", False
    for cat, rx in RULES:
        if re.search(rx, n):
            return cat, False
    if "cost of" in t or "direct" in t:
        return "other_direct", True
    if "depreciat" in t:
        return "depreciation", False
    return "admin_other", True


def _maps(db: Session) -> dict:
    return {(m.account_code or "", m.account_name): m.category for m in db.query(GlMap)}


# ------------------------------------------------------------------ calendar helpers
def months_of(year: int, through: str | None = None) -> list[str]:
    out = [f"{year}-{m:02d}" for m in range(1, 13)]
    return [m for m in out if not through or m <= through]


def add_months(month: str, n: int) -> str:
    y, m = (int(x) for x in month.split("-"))
    m += n
    y += (m - 1) // 12
    m = (m - 1) % 12 + 1
    return f"{y}-{m:02d}"


def working_days(month: str, upto: date | None = None) -> int:
    y, m = (int(x) for x in month.split("-"))
    last = calendar.monthrange(y, m)[1]
    days = [date(y, m, d) for d in range(1, last + 1)]
    if upto:
        days = [d for d in days if d <= upto]
    return sum(1 for d in days if d.weekday() < 5) or 1


def nth_working_day(month: str, n: int) -> date:
    y, m = (int(x) for x in month.split("-"))
    count = 0
    for d in range(1, calendar.monthrange(y, m)[1] + 1):
        day = date(y, m, d)
        if day.weekday() < 5:
            count += 1
            if count == n:
                return day
    return date(y, m, calendar.monthrange(y, m)[1])


def this_month() -> str:
    return date.today().strftime("%Y-%m")


# ------------------------------------------------------------------ staff cost (CTC)
def monthly_ctc(db: Session, e: Employee, month: str, _cache: dict | None = None) -> tuple[float, str] | None:
    """The employee's cost to company for the month: that month's figure, else the latest earlier one (active staff only)."""
    rows = _cache.get(e.id) if _cache is not None else [(p.month, p.ctc, p.currency) for p in
                                                       db.query(PayrollCost).filter(PayrollCost.employee_id == e.id).order_by(PayrollCost.month)]
    best = None
    for m, ctc, cur in rows or []:
        if m == month:
            return ctc, cur
        if m < month:
            best = (ctc, cur)
    return best if (best and e.active) else None


class Ctx:
    """Everything the reports need, loaded once per request."""

    def __init__(self, db: Session):
        self.db = db
        self.today = date.today()
        self.current = this_month()
        self.emps = db.query(Employee).all()
        self.payroll = defaultdict(list)
        for p in db.query(PayrollCost).order_by(PayrollCost.month):
            self.payroll[p.employee_id].append((p.month, p.ctc, p.currency))
        self.sows = {s.id: s for s in db.query(Sow)}
        self.projects = {p.id: p for p in db.query(Project)}
        self.billable = defaultdict(float)  # (emp, month) -> billable days
        self.contractor_cost = defaultdict(float)  # (entity, month) -> reporting ccy
        rostered = {r.employee_id for r in db.query(RosterEntry)}
        ever_billed = set()
        emp_by_id = {e.id: e for e in self.emps}
        for t in db.query(Timesheet).filter(Timesheet.sow_id.isnot(None)):
            if not t.employee_id:
                continue
            m, d = month_of(t.work_date), t.hours / settings.hours_per_day
            self.billable[(t.employee_id, m)] += d
            ever_billed.add(t.employee_id)
            e = emp_by_id.get(t.employee_id)
            if e and (e.employment_type or "Employee") == "Contractor":
                self.contractor_cost[(entity_of(e), m)] += fx(db, d * e.cost_rate_day, e.cost_currency)
        self.delivery_ids = rostered | ever_billed
        self.maps = _maps(db)
        self._ledger = None

    def category_of(self, e: Employee) -> str:
        if e.staff_category in ("Delivery", "Support"):
            return e.staff_category
        return "Delivery" if e.id in self.delivery_ids else "Support"

    def ctc(self, e: Employee, month: str) -> float:
        c = monthly_ctc(self.db, e, month, self.payroll)
        return fx(self.db, c[0], c[1]) if c else 0.0

    def staff_split(self, entity: str, month: str) -> dict:
        """CTC for the entity and month split into billable delivery time, bench time and support staff (reporting ccy)."""
        out = {"delivery_staff": 0.0, "bench": 0.0, "support_staff": 0.0, "people": 0}
        upto = self.today if month == self.current else None
        wd = working_days(month, upto)
        for e in self.emps:
            if (e.employment_type or "Employee") == "Contractor" or entity_of(e) != entity:
                continue
            c = self.ctc(e, month)
            if not c:
                continue
            out["people"] += 1
            if self.category_of(e) == "Support":
                out["support_staff"] += c
                continue
            share = min(1.0, self.billable.get((e.id, month), 0) / wd)
            out["delivery_staff"] += c * share
            out["bench"] += c * (1 - share)
        return out

    def day_cost(self, e: Employee, month: str) -> float:
        """Reporting-currency cost of one day of this person: CTC / working days, else the rate-card cost rate."""
        if (e.employment_type or "Employee") != "Contractor":
            c = self.ctc(e, month)
            if c:
                return c / working_days(month)
        return fx(self.db, e.cost_rate_day, e.cost_currency)

    # ---- ledger
    def ledger(self) -> dict:
        """(entity, month) -> list of LedgerLine; synced rows win over uploaded ones."""
        if self._ledger is None:
            by = defaultdict(lambda: defaultdict(list))
            for ln in self.db.query(LedgerLine):
                by[(ln.entity_code, ln.month)][ln.source].append(ln)
            self._ledger = {}
            for k, srcs in by.items():
                synced = [x for s, rows in srcs.items() if s != "upload" for x in rows]
                self._ledger[k] = synced or srcs.get("upload", [])
        return self._ledger

    def ledger_cats(self, entity: str, month: str) -> dict | None:
        key = (entity, month)
        if not hasattr(self, "_cats"):
            self._cats = {}
        if key not in self._cats:
            self._cats[key] = self._ledger_cats(entity, month)
        return self._cats[key]

    def _ledger_cats(self, entity: str, month: str) -> dict | None:
        rows = self.ledger().get((entity, month))
        if not rows:
            return None
        out = defaultdict(float)
        for ln in rows:
            cat, _ = categorise(ln.account_name, ln.account_type, self.maps, ln.account_code)
            if cat != "exclude":
                out[cat] += fx(self.db, ln.amount, ln.currency)
        return out

    def forecast_revenue(self) -> dict:
        """(entity, month) -> revenue on the forecast lines of signed SOWs, reporting ccy."""
        if not hasattr(self, "_frev"):
            out = defaultdict(float)
            signed = {i: s for i, s in self.sows.items() if s.status == "Signed"}
            for fl in self.db.query(ForecastLine).filter(ForecastLine.sow_id.in_(list(signed) or [-1])):
                s = signed[fl.sow_id]
                p = self.projects.get(s.project_id)
                for m, d in (fl.mandays or {}).items():
                    out[(p.entity_code if p else "UK", m)] += fx(self.db, float(d or 0) * fl.bill_rate_day, s.currency)
            self._frev = out
        return self._frev

    # ---- Project 360 revenue
    def p360_revenue(self) -> dict:
        """(entity, month) -> invoiced (incl. draft) + reconciled-but-unbilled revenue, reporting ccy."""
        if not hasattr(self, "_rev"):
            from .report_service import _inv_month, _wip_rows
            rev = defaultdict(float)
            for i in self.db.query(Invoice).filter(Invoice.status != "Cancelled"):
                rev[(i.entity_code, _inv_month(i))] += fx(self.db, i.subtotal, i.currency)
            for pid, m, v in _wip_rows(self.db):
                p = self.projects.get(pid)
                if p:
                    rev[(p.entity_code, m)] += v
            self._rev = rev
        return self._rev


# ------------------------------------------------------------------ company P&L
def _entity_month(ctx: Ctx, ent: str, month: str, run_rate: dict) -> tuple[dict, str]:
    vals = {k: 0.0 for k, _, _ in LINES}
    cats = ctx.ledger_cats(ent, month) if month < ctx.current else None
    split = ctx.staff_split(ent, month)
    if cats is not None:
        for k in ("revenue", "other_income", "contractors", "other_direct", "premises", "technology", "travel", "sales_marketing",
                  "professional_fees", "admin_other", "depreciation", "finance_costs", "tax"):
            vals[k] = cats.get(k, 0.0)
        staff = cats.get("staff", 0.0)
        tot = split["delivery_staff"] + split["bench"] + split["support_staff"]
        if tot:
            for k in ("delivery_staff", "bench", "support_staff"):
                vals[k] = staff * split[k] / tot
        else:
            vals["delivery_staff"] = staff  # no CTC data: all staff cost shown as delivery
        return vals, "actual"
    vals["revenue"] = max(ctx.p360_revenue().get((ent, month), 0.0), ctx.forecast_revenue().get((ent, month), 0.0))
    for k in ("delivery_staff", "bench", "support_staff"):
        vals[k] = split[k]
    vals["contractors"] = ctx.contractor_cost.get((ent, month), 0.0)
    for k in RUN_RATE:
        vals[k] = run_rate.get(k, 0.0)
    has = vals["revenue"] or split["people"] or vals["contractors"]
    return vals, ("estimate" if has else "none")


def _run_rate(ctx: Ctx, ent: str, before: str, n: int = 3) -> dict:
    """Average of the last n closed ledger months before `before`, per run-rate category."""
    closed = sorted(m for (e, m) in ctx.ledger() if e == ent and m < before and m < ctx.current)[-n:]
    if not closed:
        return {}
    agg = defaultdict(float)
    for m in closed:
        for k, v in (ctx.ledger_cats(ent, m) or {}).items():
            agg[k] += v
    return {k: agg.get(k, 0.0) / len(closed) for k in RUN_RATE}


def _totals(v: dict) -> dict:
    direct = sum(v[k] for k in DIRECT)
    over = sum(v[k] for k in OVERHEAD)
    gm = v["revenue"] - direct
    ebitda = gm - over
    net = ebitda + v["other_income"] - v["depreciation"] - v["finance_costs"] - v["tax"]
    rv = v["revenue"]
    return {"direct_costs": direct, "gross_margin": gm, "gross_margin_pct": gm / rv * 100 if rv else 0, "overheads": over,
            "ebitda": ebitda, "ebitda_pct": ebitda / rv * 100 if rv else 0, "net_profit": net, "net_pct": net / rv * 100 if rv else 0}


def entities(db: Session) -> list[str]:
    return [e.code for e in db.query(Entity).order_by(Entity.id)]


def company_pnl(db: Session, year: int, entity: str | None = None, through: str | None = None, ctx: Ctx | None = None) -> dict:
    ctx = ctx or Ctx(db)
    through = through or (ctx.current if year == ctx.today.year else f"{year}-12")
    months = months_of(year, through)
    ents = [entity] if entity else entities(db)
    grid = {m: {k: 0.0 for k, _, _ in LINES} for m in months}
    status = {m: set() for m in months}
    by_entity = {}
    for ent in ents:
        ev = {k: 0.0 for k, _, _ in LINES}
        for m in months:
            v, st = _entity_month(ctx, ent, m, _run_rate(ctx, ent, m))
            if st != "none":
                status[m].add(st)
            for k in v:
                grid[m][k] += v[k]
                ev[k] += v[k]
        by_entity[ent] = ev
    month_rows = []
    for m in months:
        s = status[m]
        label = "Actual" if s == {"actual"} else "Estimate" if s == {"estimate"} else "Part actual" if s else "No data"
        month_rows.append({"month": m, "status": label, **{k: r2(v) for k, v in grid[m].items()},
                           **{k: r2(v) for k, v in _totals(grid[m]).items()}})
    ytd = {k: sum(grid[m][k] for m in months) for k, _, _ in LINES}
    ytd_t = _totals(ytd)
    out = {"currency": settings.reporting_currency, "year": year, "through": through, "entity": entity,
           "lines": [{"key": k, "label": ln, "section": s} for k, ln, s in LINES], "months": month_rows,
           "ytd": {**{k: r2(v) for k, v in ytd.items()}, **{k: r2(v) for k, v in ytd_t.items()}},
           "by_entity": [{"entity": e, **{k: r2(v) for k, v in ev.items()}, **{k: r2(v) for k, v in _totals(ev).items()}}
                         for e, ev in by_entity.items() if any(ev.values())]}
    if year == ctx.today.year and not entity:
        fc = forecast(db, months_ahead=12, ctx=ctx)
        rest = [r for r in fc["months"] if r["month"] > through and r["month"].startswith(str(year))]
        out["outlook"] = {k: r2(ytd.get(k, ytd_t.get(k, 0)) + sum(r[k] for r in rest)) for k in ("revenue",)}
        out["outlook"]["ebitda"] = r2(ytd_t["ebitda"] + sum(r["ebitda"] for r in rest))
        out["outlook"]["gross_margin"] = r2(ytd_t["gross_margin"] + sum(r["revenue"] - r["delivery_cost"] - r["bench"] for r in rest))
        out["outlook"]["budget_revenue"] = r2(sum(b.revenue for b in db.query(Budget).filter(Budget.year == year)))
    out["checks"] = checks(db, ctx, months)
    return out


# ------------------------------------------------------------------ forecast and run-rate
def forecast(db: Session, months_ahead: int = 12, ctx: Ctx | None = None) -> dict:
    ctx = ctx or Ctx(db)
    start = ctx.current
    months = [add_months(start, i) for i in range(months_ahead)]
    rows = {m: defaultdict(float) for m in months}
    live = {s.id: s for s in db.query(Sow).filter(Sow.status.in_(["Approved", "Sent to Client", "Signed"]))}
    uncosted = defaultdict(set)  # month -> forecast lines with days but no day cost (their cost 0 is not real)
    rev_c = cost_c = 0.0  # costed lines only, for the pipeline margin
    for fl in db.query(ForecastLine).filter(ForecastLine.sow_id.in_(list(live) or [-1])):
        sow = live[fl.sow_id]
        kind = "contracted" if sow.status == "Signed" else "likely"
        for m, d in (fl.mandays or {}).items():
            if m in rows:
                d = float(d or 0)
                rev = fx(db, d * fl.bill_rate_day, sow.currency)
                cost = fx(db, d * (fl.cost_rate_day or 0), sow.currency)
                rows[m][f"revenue_{kind}"] += rev
                rows[m]["delivery_cost"] += cost
                if d and not fl.cost_rate_day:
                    uncosted[m].add(fl.id)
                else:
                    rev_c, cost_c = rev_c + rev, cost_c + cost
    margin = (rev_c - cost_c) / rev_c if rev_c else 0.35
    open_deals = db.query(Deal).filter(Deal.stage.notin_(["Closed-Won", "Closed-Lost"])).all()
    spread = max(1, settings.pipeline_spread_months)
    for d in open_deals:
        first = max(month_of(d.expected_close) or start, start)
        per = fx(db, d.amount, d.currency) * (d.probability or 0) / 100 / spread
        for i in range(spread):
            m = add_months(first, i)
            if m in rows:
                rows[m]["revenue_pipeline"] += per
                rows[m]["delivery_cost"] += per * (1 - margin)
    # run-rate of what is not tied to delivery: last three closed months, company-wide
    closed = sorted({m for (_, m) in ctx.ledger() if m < start})[-3:]
    over, bench, other = 0.0, 0.0, 0.0
    hist = []
    for m in closed:
        tot = {k: 0.0 for k, _, _ in LINES}
        for ent in entities(db):
            v, st = _entity_month(ctx, ent, m, {})
            if st == "actual":
                for k in v:
                    tot[k] += v[k]
        over += sum(tot[k] for k in OVERHEAD)
        bench += tot["bench"]
        other += tot["other_direct"]
        hist.append({"month": m, **{k: r2(v) for k, v in tot.items()}, **{k: r2(v) for k, v in _totals(tot).items()}})
    n = len(closed) or 1
    over, bench, other = over / n, bench / n, other / n
    budget = defaultdict(lambda: {"revenue": 0.0, "cost": 0.0})
    for b in db.query(Budget):
        budget[f"{b.year}-{b.month:02d}"]["revenue"] += b.revenue
        budget[f"{b.year}-{b.month:02d}"]["cost"] += b.cost
    out = []
    for m in months:
        r = rows[m]
        revenue = r["revenue_contracted"] + r["revenue_likely"] + r["revenue_pipeline"]
        dc = r["delivery_cost"] + other
        ebitda = revenue - dc - bench - over
        out.append({"month": m, "revenue_contracted": r2(r["revenue_contracted"]), "revenue_likely": r2(r["revenue_likely"]),
                    "revenue_pipeline": r2(r["revenue_pipeline"]), "revenue": r2(revenue), "delivery_cost": r2(dc), "bench": r2(bench),
                    "overheads": r2(over), "ebitda": r2(ebitda), "ebitda_pct": r2(ebitda / revenue * 100) if revenue else 0,
                    "budget_revenue": r2(budget[m]["revenue"]), "revenue_vs_budget": r2(revenue - budget[m]["revenue"]),
                    "cost_not_set": len(uncosted[m])})
    last = hist[-3:]
    rr_rev = sum(h["revenue"] for h in last) / (len(last) or 1)
    rr_ebitda = sum(h["ebitda"] for h in last) / (len(last) or 1)
    return {"currency": settings.reporting_currency, "from": start, "months": out, "history": hist,
            "cost_not_set": len(set().union(*uncosted.values())) if uncosted else 0,
            "assumptions": {"pipeline_spread_months": spread, "pipeline_margin_pct": r2(margin * 100),
                            "overheads_per_month": r2(over), "bench_per_month": r2(bench), "based_on_months": closed},
            "run_rate": {"revenue_month": r2(rr_rev), "ebitda_month": r2(rr_ebitda), "revenue_annualised": r2(rr_rev * 12),
                         "ebitda_annualised": r2(rr_ebitda * 12), "ebitda_pct": r2(rr_ebitda / rr_rev * 100) if rr_rev else 0},
            "totals": {k: r2(sum(r[k] for r in out)) for k in ("revenue_contracted", "revenue_likely", "revenue_pipeline", "revenue",
                                                               "delivery_cost", "bench", "overheads", "ebitda", "budget_revenue")}}


# ------------------------------------------------------------------ cash and people
def cash_people(db: Session, ctx: Ctx | None = None) -> dict:
    from .report_service import receivables, utilisation
    ctx = ctx or Ctx(db)
    rec = receivables(db)
    months = [add_months(ctx.current, -i) for i in range(11, -1, -1)]
    billed, collected = defaultdict(float), defaultdict(float)
    for i in db.query(Invoice).filter(Invoice.status != "Cancelled"):
        if i.issue_date and month_of(i.issue_date) in months and i.status in ("Milestone Submitted", "GRN Approved", "Submitted", "Paid"):
            billed[month_of(i.issue_date)] += fx(db, i.total, i.currency)
        if i.paid_date and month_of(i.paid_date) in months:
            collected[month_of(i.paid_date)] += fx(db, i.amount_paid or i.total, i.currency)
    heads = defaultdict(lambda: {"delivery": 0, "support": 0, "contractors": 0})
    for e in db.query(Employee).filter(Employee.active.is_(True)):
        h = heads[entity_of(e)]
        if (e.employment_type or "Employee") == "Contractor":
            h["contractors"] += 1
        else:
            h["delivery" if ctx.category_of(e) == "Delivery" else "support"] += 1
    prev = add_months(ctx.current, -1)
    split = {"delivery_staff": 0.0, "bench": 0.0, "support_staff": 0.0}
    for ent in entities(db):
        s = ctx.staff_split(ent, prev)
        for k in split:
            split[k] += s[k]
    delivery_heads = sum(h["delivery"] + h["contractors"] for h in heads.values())
    rev3 = sum(v for (e, m), v in ctx.p360_revenue().items() if m in [add_months(ctx.current, -i) for i in (1, 2, 3)]) / 3
    pos_value = sum(fx(db, p["amount"] or 0, p["currency"]) for p in rec["pending_pos"])
    return {"currency": settings.reporting_currency,
            "receivables": {"total": r2(sum(a["amount"] for a in rec["aging"])), "dso_days": rec["dso_days"], "aging": rec["aging"],
                            "overdue": r2(sum(a["amount"] for a in rec["aging"] if a["bucket"] != "Not due")),
                            "pending_pos": len(rec["pending_pos"]), "pending_po_value": r2(pos_value),
                            "unbilled_milestones": len(rec["unbilled_milestones"])},
            "cash": [{"month": m, "billed": r2(billed[m]), "collected": r2(collected[m])} for m in months],
            "headcount": [{"entity": k, **v, "total": sum(v.values())} for k, v in sorted(heads.items())],
            "headcount_total": {k: sum(h[k] for h in heads.values()) for k in ("delivery", "support", "contractors")},
            "utilisation": {"this_month": utilisation(db, ctx.current)["team_pct"], "last_month": utilisation(db, prev)["team_pct"]},
            "staff_cost_last_month": {"month": prev, **{k: r2(v) for k, v in split.items()},
                                      "bench_pct": r2(split["bench"] / (split["delivery_staff"] + split["bench"]) * 100)
                                      if split["delivery_staff"] + split["bench"] else 0},
            "revenue_per_delivery_head": r2(rev3 * 12 / delivery_heads) if delivery_heads else 0}


# ------------------------------------------------------------------ revenue and margin
def revenue_margin(db: Session, year: int) -> dict:
    from .report_service import pnl
    p = pnl(db, year)
    tot = sum(a["revenue"] + a.get("unbilled", 0) for a in p["by_account"]) or 0
    ranked = sorted(p["by_account"], key=lambda a: -(a["revenue"] + a.get("unbilled", 0)))

    def share(n):
        return r2(sum(a["revenue"] + a.get("unbilled", 0) for a in ranked[:n]) / tot * 100) if tot else 0

    return {**p, "concentration": {"top_client": ranked[0]["account"] if ranked else None, "top1_pct": share(1), "top5_pct": share(5),
                                   "clients": len(ranked)}}


# ------------------------------------------------------------------ data checks
def checks(db: Session, ctx: Ctx, months: list[str]) -> list[dict]:
    out = []
    prev = add_months(ctx.current, -1)
    for e in db.query(Entity):
        if e.accounting_system in ("zoho_books", "xero") and prev in months and (e.code, prev) not in ctx.ledger():
            active = ctx.p360_revenue().get((e.code, prev)) or ctx.staff_split(e.code, prev)["people"]
            if active:
                out.append({"severity": "high", "title": f"{e.code}: no ledger for {prev} yet",
                            "detail": "Overheads use the run-rate until the nightly sync finds the month (or Finance uploads it)."})
    for (ent, m), _rows in ctx.ledger().items():
        if m not in months or m >= ctx.current:
            continue
        cats = ctx.ledger_cats(ent, m) or {}
        p = ctx.p360_revenue().get((ent, m), 0.0)
        g = cats.get("revenue", 0.0)
        if max(p, g) > 0 and abs(g - p) / max(p, g) > 0.05:
            out.append({"severity": "medium", "title": f"{ent} {m}: ledger revenue differs from Project 360 by {abs(g - p) / max(p, g) * 100:.0f}%",
                        "detail": f"Ledger {r2(g):,.0f} vs Project 360 invoiced + unbilled {r2(p):,.0f} ({settings.reporting_currency})."})
        split = ctx.staff_split(ent, m)
        ctc = split["delivery_staff"] + split["bench"] + split["support_staff"]
        staff = cats.get("staff", 0.0)
        if ctc and staff and abs(staff - ctc) / max(staff, ctc) > 0.10:
            out.append({"severity": "low", "title": f"{ent} {m}: staff cost in the ledger differs from payroll CTC by {abs(staff - ctc) / max(staff, ctc) * 100:.0f}%",
                        "detail": "The ledger total is used; CTC only splits it into billable, bench and support."})
    missing = [e.name for e in ctx.emps if e.active and (e.employment_type or "Employee") != "Contractor" and not ctx.payroll.get(e.id)]
    if missing:
        out.append({"severity": "medium", "title": f"{len(missing)} employees have no CTC",
                    "detail": "Their cost uses the rate-card cost rate and is left out of the bench / support split: " + ", ".join(missing[:8])})
    guessed = {(ln.account_code, ln.account_name) for rows in ctx.ledger().values() for ln in rows
               if categorise(ln.account_name, ln.account_type, ctx.maps, ln.account_code)[1]}
    if guessed:
        out.append({"severity": "low", "title": f"{len(guessed)} GL accounts mapped by guess",
                    "detail": "Confirm their category once under Reports → Finance data → GL mapping."})
    return out


# ------------------------------------------------------------------ ledger sync and uploads
def sync_ledger(db: Session, months: list[str] | None = None) -> dict:
    from ..integrations import ledger
    from ..models import IntegrationRun
    months = months or ledger.months_to_sync()
    done, failed = 0, []
    for ent in db.query(Entity):
        if ent.accounting_system not in ("zoho_books", "xero"):
            continue
        for m in months:
            try:
                source, rows = ledger.fetch(db, ent, m)
            except Exception as e:  # one entity failing must not stop the others
                failed.append({"entity": ent.code, "month": m, "error": str(e)[:200]})
                continue
            db.query(LedgerLine).filter(LedgerLine.entity_code == ent.code, LedgerLine.month == m, LedgerLine.source != "upload").delete()
            now = datetime.utcnow()
            for r in rows:
                if not r["amount"]:
                    continue
                db.add(LedgerLine(entity_code=ent.code, month=m, source=source, account_code=r["account_code"][:80],
                                  account_name=r["account_name"][:200], account_type=(r.get("account_type") or "")[:60],
                                  amount=r["amount"], currency=ent.currency, synced_at=now))
            done += 1 if rows else 0
    db.add(IntegrationRun(integration="ledger_sync", mode=settings.accounting_mode, status="success" if not failed else "partial",
                          detail={"entity_months": done, "failed": failed[:20]}))
    db.flush()
    return {"mode": settings.accounting_mode, "entity_months": done, "failed": failed}


def _read_csv(raw: bytes) -> list[dict]:
    text = raw.decode("utf-8-sig", errors="replace")
    return [{(k or "").strip().lower().replace(" ", "_"): (v or "").strip() for k, v in row.items()} for row in csv.DictReader(io.StringIO(text))]


def _month(v: str) -> str:
    v = (v or "").strip()
    if re.fullmatch(r"\d{4}-\d{2}", v):
        return v
    from .common import parse_date
    try:
        return parse_date(v if len(v) > 7 else f"01 {v}").strftime("%Y-%m")
    except ValueError:
        raise HTTPException(422, f"Unrecognised month: {v!r}. Use YYYY-MM.") from None


def _amount(v: str) -> float:
    v = (v or "0").replace(",", "").strip()
    neg = v.startswith("(") and v.endswith(")")
    try:
        x = float(v.strip("()") or 0)
    except ValueError:
        raise HTTPException(422, f"Unrecognised amount: {v!r}") from None
    return -x if neg else x


def upload_ledger(db: Session, raw: bytes) -> dict:
    """CSV: entity, month, account_code, account_name, [account_type], amount, [currency]. Replaces uploads for each entity-month."""
    rows = _read_csv(raw)
    if not rows:
        raise HTTPException(422, "The file is empty")
    need = {"entity", "month", "account_name", "amount"}
    if not need <= set(rows[0]):
        raise HTTPException(422, f"Columns needed: entity, month, account_code, account_name, account_type (optional), amount, currency (optional). Found: {', '.join(rows[0])}")
    ents = {e.code: e for e in db.query(Entity)}
    seen = set()
    for r in rows:
        ent = ents.get(r["entity"].upper())
        if not ent:
            raise HTTPException(422, f"Unknown entity {r['entity']!r}. Use one of {', '.join(ents)}")
        m = _month(r["month"])
        if (ent.code, m) not in seen:
            db.query(LedgerLine).filter(LedgerLine.entity_code == ent.code, LedgerLine.month == m, LedgerLine.source == "upload").delete()
            seen.add((ent.code, m))
        db.add(LedgerLine(entity_code=ent.code, month=m, source="upload", account_code=(r.get("account_code") or r["account_name"])[:80],
                          account_name=r["account_name"][:200], account_type=(r.get("account_type") or "")[:60],
                          amount=_amount(r["amount"]), currency=(r.get("currency") or ent.currency).upper()))
    db.flush()
    return {"lines": len(rows), "entity_months": sorted(f"{e} {m}" for e, m in seen)}


def upload_payroll(db: Session, raw: bytes) -> dict:
    """CSV: emp_code, month, ctc, [currency]. Monthly cost to company; carries forward until the next figure."""
    rows = _read_csv(raw)
    if not rows or not {"emp_code", "month", "ctc"} <= set(rows[0]):
        raise HTTPException(422, "Columns needed: emp_code, month (YYYY-MM), ctc (monthly cost to company), currency (optional)")
    emps = {e.emp_code.lower(): e for e in db.query(Employee)}
    unknown, saved = [], 0
    for r in rows:
        e = emps.get(r["emp_code"].lower())
        if not e:
            unknown.append(r["emp_code"])
            continue
        m = _month(r["month"])
        cur = (r.get("currency") or ("INR" if entity_of(e) == "IN" else e.cost_currency or "GBP")).upper()
        p = db.query(PayrollCost).filter(PayrollCost.employee_id == e.id, PayrollCost.month == m).first()
        if not p:
            p = PayrollCost(employee_id=e.id, month=m)
            db.add(p)
        p.ctc, p.currency, p.source = _amount(r["ctc"]), cur, "upload"
        saved += 1
    db.flush()
    return {"saved": saved, "unknown_employees": unknown}


def data_status(db: Session) -> dict:
    ctx = Ctx(db)
    months = [add_months(ctx.current, -i) for i in range(12, -1, -1)]
    grid = []
    for e in db.query(Entity):
        cells = {}
        for m in months:
            rows = ctx.ledger().get((e.code, m))
            cells[m] = {"source": rows[0].source, "lines": len(rows), "synced_at": max(ln.synced_at for ln in rows).isoformat()} if rows else None
        grid.append({"entity": e.code, "system": e.accounting_system or "none", "org_id_set": bool(e.accounting_org_id), "months": cells})
    payroll = defaultdict(int)
    for p in db.query(PayrollCost):
        payroll[p.month] += 1
    staff = [e for e in ctx.emps if e.active and (e.employment_type or "Employee") != "Contractor"]
    with_ctc = sum(1 for e in staff if ctx.payroll.get(e.id))
    return {"months": months, "ledger": grid, "payroll_months": dict(sorted(payroll.items())),
            "ctc_coverage": {"employees": len(staff), "with_ctc": with_ctc}, "mode": settings.accounting_mode}


def gl_accounts(db: Session) -> list[dict]:
    maps = _maps(db)
    seen = {}
    for ln in db.query(LedgerLine).order_by(LedgerLine.month.desc()):
        k = (ln.account_code, ln.account_name)
        if k in seen:
            seen[k]["entities"].add(ln.entity_code)
            continue
        cat, guessed = categorise(ln.account_name, ln.account_type, maps, ln.account_code)
        seen[k] = {"account_code": ln.account_code, "account_name": ln.account_name, "account_type": ln.account_type, "category": cat,
                   "guessed": guessed, "mapped": (ln.account_code, ln.account_name) in maps, "entities": {ln.entity_code}, "last_month": ln.month}
    return sorted(({**v, "entities": sorted(v["entities"])} for v in seen.values()), key=lambda x: (x["category"], x["account_name"]))


def set_gl_map(db: Session, account_code: str, account_name: str, category: str) -> dict:
    if category not in CATEGORIES:
        raise HTTPException(422, f"Category must be one of {', '.join(CATEGORIES)}")
    m = db.query(GlMap).filter(GlMap.account_code == account_code, GlMap.account_name == account_name).first()
    if not m:
        m = GlMap(account_code=account_code, account_name=account_name, category=category)
        db.add(m)
    m.category = category
    db.flush()
    return m.to_dict()
