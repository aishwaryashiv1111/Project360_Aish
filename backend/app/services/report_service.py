"""Management reporting: revenue, cost, P&L, pipeline, receivables. All in the reporting currency."""
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy.orm import Session

from ..config import settings
from ..models import (
    Account,
    Deal,
    Employee,
    ForecastLine,
    Invoice,
    PmoIntake,
    Project,
    PurchaseOrder,
    RosterEntry,
    Sow,
    Timesheet,
    User,
)
from .common import fx, month_bounds, month_of, r2

BILLED = ("Milestone Submitted", "GRN Approved", "Submitted", "Paid")


def _months(year: int) -> list[str]:
    return [f"{year}-{m:02d}" for m in range(1, 13)]


def _inv_month(i: Invoice) -> str | None:
    return i.period or month_of(i.issue_date) or month_of(i.created_at.date())


def _actual_cost_rows(db: Session):
    """Yield (project_id, month, cost_in_reporting_ccy, days) from timesheets. A day costs the person's monthly CTC / working
    days where payroll cost is known, else the rate-card cost rate (contractors always use their day rate)."""
    from .finance_service import Ctx
    ctx = Ctx(db)
    sows = ctx.sows
    emps = {e.id: e for e in ctx.emps}
    rate = {}
    for t in db.query(Timesheet).filter(Timesheet.sow_id.isnot(None)):
        sow = sows.get(t.sow_id)
        emp = emps.get(t.employee_id)
        if not sow or not emp:
            continue
        m = month_of(t.work_date)
        if (emp.id, m) not in rate:
            rate[(emp.id, m)] = ctx.day_cost(emp, m)
        days = t.hours / settings.hours_per_day
        yield sow.project_id, m, days * rate[(emp.id, m)], days


def _forecast_rows(db: Session):
    """Yield (project_id, month, revenue, cost, uncosted) in reporting currency from forecasts of live SOWs. uncosted is
    the forecast line's id when it has days that month but no day cost (cost 0 is then not a real cost), else None."""
    sows = {s.id: s for s in db.query(Sow).filter(Sow.status.in_(["Approved", "Sent to Client", "Signed"]))}
    for fl in db.query(ForecastLine).filter(ForecastLine.sow_id.in_(list(sows) or [-1])):
        sow = sows[fl.sow_id]
        for m, d in (fl.mandays or {}).items():
            d = float(d or 0)
            yield (sow.project_id, m, fx(db, d * fl.bill_rate_day, sow.currency), fx(db, d * (fl.cost_rate_day or 0), sow.currency),
                   fl.id if d and not fl.cost_rate_day else None)


def _owed(i: Invoice) -> float:
    """What the client still owes: the balance from Books / Xero or the imported tracker, else the invoice total."""
    return i.balance_due if i.balance_due is not None else i.total


def _wip_rows(db: Session):
    """Yield (project_id, month, value) for reconciled work not yet invoiced (accrued / unbilled revenue)."""
    from ..models import Reconciliation
    invoiced = {(i.sow_id, i.period) for i in db.query(Invoice).filter(Invoice.kind == "Monthly", Invoice.status != "Cancelled")}
    sows = {s.id: s for s in db.query(Sow)}
    account_of = {p.id: p.account_id for p in db.query(Project)}
    # E12-S05: months billed in the imported invoice tracker are not unbilled WIP for any SOW of that account
    history = [(account_of.get(i.project_id), i.period_from or i.period_to, i.period_to or i.period_from)
               for i in db.query(Invoice).filter(Invoice.kind == "History", Invoice.status != "Cancelled")]
    for rec in db.query(Reconciliation):
        start, end = month_bounds(rec.month)
        for row in (rec.snapshot or {}).get("sow_summary", []):
            s = sows.get(row["sow_id"])
            if not s or s.billing_model not in ("Time & Material", "Retainer") or (s.id, rec.month) in invoiced:
                continue
            if any(a == rec.account_id and f and t and f <= end and t >= start for a, f, t in history):
                continue
            yield s.project_id, rec.month, fx(db, row["invoiceable_value"], s.currency)


def monthly(db: Session, year: int) -> list[dict]:
    rows = {m: {"month": m, "revenue_billed": 0.0, "revenue_draft": 0.0, "cost_actual": 0.0,
                "revenue_forecast": 0.0, "cost_forecast": 0.0, "revenue_unbilled": 0.0} for m in _months(year)}
    for _, m, v in _wip_rows(db):
        if m in rows:
            rows[m]["revenue_unbilled"] += v
    for i in db.query(Invoice).filter(Invoice.status != "Cancelled"):
        m = _inv_month(i)
        if m in rows:
            rows[m]["revenue_billed" if i.status in BILLED else "revenue_draft"] += fx(db, i.subtotal, i.currency)
    for _, m, c, _d in _actual_cost_rows(db):
        if m in rows:
            rows[m]["cost_actual"] += c
    uncosted = defaultdict(set)
    for _, m, rev, c, unc in _forecast_rows(db):
        if m in rows:
            rows[m]["revenue_forecast"] += rev
            rows[m]["cost_forecast"] += c
            if unc:
                uncosted[m].add(unc)
    for m, r in rows.items():
        r["cost_not_set"] = len(uncosted[m])  # forecast lines with days this month but no day cost
    out = []
    for m in _months(year):
        r = rows[m]
        rev = r["revenue_billed"] + r["revenue_draft"]
        r["revenue_actual"] = rev
        r["gross_margin"] = rev - r["cost_actual"]
        r["margin_pct"] = (r["gross_margin"] / rev * 100) if rev else 0
        out.append({k: (r2(v) if isinstance(v, float) else v) for k, v in r.items()})
    return out


def pnl(db: Session, year: int | None = None) -> dict:
    months = set(_months(year)) if year else None
    keep = (lambda m: m in months) if months else (lambda m: True)
    proj = {p.id: p for p in db.query(Project).all()}
    accounts = {a.id: a for a in db.query(Account).all()}
    agg = defaultdict(lambda: defaultdict(float))
    for i in db.query(Invoice).filter(Invoice.status != "Cancelled"):
        if keep(_inv_month(i)):
            agg[i.project_id]["revenue"] += fx(db, i.subtotal, i.currency)
            if i.status != "Paid" and i.status in BILLED:
                agg[i.project_id]["receivable"] += fx(db, _owed(i), i.currency)
    for pid, m, c, d in _actual_cost_rows(db):
        if keep(m):
            agg[pid]["cost"] += c
            agg[pid]["days"] += d
    uncosted = defaultdict(set)
    for pid, m, rev, c, unc in _forecast_rows(db):
        if keep(m):
            agg[pid]["revenue_forecast"] += rev
            agg[pid]["cost_forecast"] += c
            if unc:
                uncosted[pid].add(unc)
    for pid, m, v in _wip_rows(db):
        if keep(m):
            agg[pid]["unbilled"] += v
    for s in db.query(Sow).filter(Sow.status == "Signed"):
        agg[s.project_id]["contract_value"] += fx(db, s.value, s.currency)
    projects = []
    for pid, a in agg.items():
        p = proj.get(pid)
        if not p:
            continue
        rev, cost = a["revenue"], a["cost"]
        frev, fcost = a["revenue_forecast"], a["cost_forecast"]
        unc = len(uncosted[pid])  # forecast lines without a day cost: no forecast margin rather than a false one
        projects.append({
            "project_id": pid, "project_code": p.code, "project": p.name, "account": accounts[p.account_id].name,
            "entity": p.entity_code, "status": p.status, "service_line": p.service_line or "Unassigned", "contract_value": r2(a["contract_value"]),
            "revenue": r2(rev), "cost": r2(cost), "gross_margin": r2(rev - cost), "margin_pct": r2((rev - cost) / rev * 100) if rev else 0,
            "revenue_forecast": r2(frev), "cost_forecast": r2(fcost), "cost_not_set": unc,
            "margin_forecast": None if unc else r2(frev - fcost),
            "margin_pct_forecast": None if unc else (r2((frev - fcost) / frev * 100) if frev else 0),
            "billed_days": r2(a["days"]), "receivable": r2(a["receivable"]), "unbilled": r2(a["unbilled"]),
            "margin_incl_unbilled": r2(rev + a["unbilled"] - cost),
            "margin_pct_incl_unbilled": r2((rev + a["unbilled"] - cost) / (rev + a["unbilled"]) * 100) if rev + a["unbilled"] else 0,
        })
    projects.sort(key=lambda x: -x["revenue"])

    def roll(key):
        g = defaultdict(lambda: defaultdict(float))
        for p in projects:
            for k in ("revenue", "unbilled", "cost", "gross_margin", "margin_incl_unbilled", "revenue_forecast", "cost_forecast", "receivable"):
                g[p[key]][k] += p[k]
        return [{key: k, **{x: r2(y) for x, y in v.items()},
                 "margin_pct": r2(v["gross_margin"] / v["revenue"] * 100) if v["revenue"] else 0} for k, v in g.items()]

    tot = {k: r2(sum(p[k] for p in projects)) for k in ("contract_value", "revenue", "unbilled", "cost", "gross_margin", "margin_incl_unbilled",
                                                          "revenue_forecast", "cost_forecast", "receivable", "cost_not_set")}
    tot["cost_not_set"] = int(tot["cost_not_set"])  # a count of lines, not money
    tot["margin_forecast"] = None if tot["cost_not_set"] else r2(tot["revenue_forecast"] - tot["cost_forecast"])
    tot["margin_pct_incl_unbilled"] = r2(tot["margin_incl_unbilled"] / (tot["revenue"] + tot["unbilled"]) * 100) if tot["revenue"] + tot["unbilled"] else 0
    tot["margin_pct"] = r2(tot["gross_margin"] / tot["revenue"] * 100) if tot["revenue"] else 0
    tot["margin_pct_forecast"] = None if tot["cost_not_set"] else (
        r2(tot["margin_forecast"] / tot["revenue_forecast"] * 100) if tot["revenue_forecast"] else 0)
    return {"currency": settings.reporting_currency, "year": year, "totals": tot, "projects": projects,
            "by_account": roll("account"), "by_entity": roll("entity"), "by_service_line": roll("service_line"),
            "cost_by_location": cost_breakdown(db, months)}


def cost_breakdown(db: Session, months: set | None) -> list[dict]:
    """Delivery cost split by employee location (UK / India / ...) and employee vs contractor."""
    from .finance_service import Ctx
    ctx = Ctx(db)
    emps = {e.id: e for e in ctx.emps}
    agg = defaultdict(lambda: {"days": 0.0, "cost": 0.0})
    for t in db.query(Timesheet).filter(Timesheet.sow_id.isnot(None)):
        if months and month_of(t.work_date) not in months:
            continue
        e = emps.get(t.employee_id)
        if not e:
            continue
        days = t.hours / settings.hours_per_day
        k = (e.location or "Unknown", e.employment_type or "Employee")
        agg[k]["days"] += days
        agg[k]["cost"] += days * ctx.day_cost(e, month_of(t.work_date))
    return [{"location": k[0], "employment_type": k[1], "days": r2(v["days"]), "cost": r2(v["cost"])} for k, v in sorted(agg.items())]


def utilisation(db: Session, month: str) -> dict:
    """Billable days (timesheets mapped to a SOW) over available days (working days - holidays - leave)."""
    from ..models import Holiday, Leave
    from .common import month_bounds, month_days
    start, end = month_bounds(month)
    last = min(end, date.today()) if start <= date.today() else end
    hols = {(h.location, h.day) for h in db.query(Holiday).filter(Holiday.day >= start, Holiday.day <= end)}
    leave = defaultdict(float)
    for lv in db.query(Leave).filter(Leave.day >= start, Leave.day <= last):
        leave[lv.employee_id] += lv.days
    hours = defaultdict(lambda: {"billable": 0.0, "other": 0.0})
    for t in db.query(Timesheet).filter(Timesheet.work_date >= start, Timesheet.work_date <= last):
        hours[t.employee_id]["billable" if t.sow_id else "other"] += t.hours
    rows = []
    for e in db.query(Employee).filter(Employee.active.is_(True)):
        if e.id not in hours and not db.query(RosterEntry).filter(RosterEntry.employee_id == e.id).first():
            continue  # bench staff without any record this month are left out rather than shown as 0%
        avail = sum(1 for d in month_days(month) if d <= last and d.weekday() < 5 and (e.location, d) not in hols) - leave.get(e.id, 0)
        bill = hours[e.id]["billable"] / settings.hours_per_day
        rows.append({"employee_id": e.id, "name": e.name, "emp_code": e.emp_code, "location": e.location,
                     "employment_type": e.employment_type or "Employee", "available_days": r2(max(avail, 0)),
                     "billable_days": r2(bill), "non_billable_days": r2(hours[e.id]["other"] / settings.hours_per_day),
                     "utilisation_pct": r2(bill / avail * 100) if avail > 0 else 0})
    def avg(rs):
        a = sum(r["available_days"] for r in rs)
        return r2(sum(r["billable_days"] for r in rs) / a * 100) if a else 0
    groups = defaultdict(list)
    for r in rows:
        groups[(r["location"], r["employment_type"])].append(r)
    return {"month": month, "through": last.isoformat(), "team_pct": avg(rows),
            "by_group": [{"location": k[0], "employment_type": k[1], "people": len(v), "utilisation_pct": avg(v)} for k, v in sorted(groups.items())],
            "people": sorted(rows, key=lambda r: r["utilisation_pct"])}


def budget_vs_actual(db: Session, year: int) -> dict:
    from ..models import Budget
    months = _months(year)
    actual = {r["month"]: r for r in monthly(db, year)}
    budgets = defaultdict(lambda: {"revenue": 0.0, "cost": 0.0})
    by_line = defaultdict(lambda: {"revenue_budget": 0.0, "cost_budget": 0.0, "revenue_actual": 0.0, "cost_actual": 0.0})
    for b in db.query(Budget).filter(Budget.year == year):
        m = f"{year}-{b.month:02d}"
        budgets[m]["revenue"] += b.revenue
        budgets[m]["cost"] += b.cost
        by_line[b.service_line]["revenue_budget"] += b.revenue
        by_line[b.service_line]["cost_budget"] += b.cost
    p = pnl(db, year)
    for r in p["by_service_line"]:
        by_line[r["service_line"]]["revenue_actual"] += r.get("revenue", 0) + r.get("unbilled", 0)
        by_line[r["service_line"]]["cost_actual"] += r.get("cost", 0)
    rows = []
    for m in months:
        a = actual[m]
        ra = a["revenue_actual"] + a["revenue_unbilled"]
        rows.append({"month": m, "revenue_budget": r2(budgets[m]["revenue"]), "revenue_actual": r2(ra),
                     "revenue_variance": r2(ra - budgets[m]["revenue"]), "cost_budget": r2(budgets[m]["cost"]),
                     "cost_actual": r2(a["cost_actual"]), "cost_variance": r2(a["cost_actual"] - budgets[m]["cost"])})
    ytd = [r for r in rows if r["month"] <= date.today().strftime("%Y-%m")]
    return {"currency": settings.reporting_currency, "year": year, "months": rows,
            "ytd": {k: r2(sum(r[k] for r in ytd)) for k in ("revenue_budget", "revenue_actual", "cost_budget", "cost_actual")},
            "by_service_line": [{"service_line": k, **{x: r2(y) for x, y in v.items()}} for k, v in sorted(by_line.items())]}


def dso(db: Session, days: int = 90) -> float:
    """Days sales outstanding = receivables / invoiced revenue in the last N days x N."""
    since = date.today() - timedelta(days=days)
    billed = sum(fx(db, i.total, i.currency) for i in db.query(Invoice).filter(Invoice.status.in_(BILLED), Invoice.issue_date >= since))
    ar = sum(fx(db, i.total, i.currency) for i in db.query(Invoice).filter(Invoice.status == "Submitted"))
    return r2(ar / billed * days) if billed else 0.0


def pipeline(db: Session) -> dict:
    users = {u.id: u.name for u in db.query(User).all()}
    deals = db.query(Deal).all()
    stages = defaultdict(lambda: {"count": 0, "amount": 0.0, "weighted": 0.0})
    heads = defaultdict(lambda: {"open": 0.0, "won": 0.0, "count_won": 0, "count_lost": 0})
    for d in deals:
        amt = fx(db, d.amount, d.currency)
        s = stages[d.stage]
        s["count"] += 1
        s["amount"] += amt
        s["weighted"] += amt * d.probability / 100
        h = heads[users.get(d.account_head_id, "Unassigned")]
        if d.stage == "Closed-Won":
            h["won"] += amt
            h["count_won"] += 1
        elif d.stage == "Closed-Lost":
            h["count_lost"] += 1
        else:
            h["open"] += amt
    from ..models import DEAL_STAGES
    won = sum(1 for d in deals if d.stage == "Closed-Won")
    lost = sum(1 for d in deals if d.stage == "Closed-Lost")
    open_deals = [d for d in deals if d.stage not in ("Closed-Won", "Closed-Lost")]
    return {
        "currency": settings.reporting_currency,
        "stages": [{"stage": st, "count": stages[st]["count"], "amount": r2(stages[st]["amount"]), "weighted": r2(stages[st]["weighted"])} for st in DEAL_STAGES],
        "open_amount": r2(sum(fx(db, d.amount, d.currency) for d in open_deals)),
        "weighted_pipeline": r2(sum(fx(db, d.amount, d.currency) * d.probability / 100 for d in open_deals)),
        "win_rate": r2(won / (won + lost) * 100) if won + lost else 0,
        "by_account_head": [{"account_head": k, **{x: r2(y) if isinstance(y, float) else y for x, y in v.items()}} for k, v in heads.items()],
    }


def receivables(db: Session) -> dict:
    today = date.today()
    buckets = {"Not due": 0.0, "1-30": 0.0, "31-60": 0.0, "61-90": 0.0, "90+": 0.0}
    items = []
    for i in db.query(Invoice).filter(Invoice.status.in_(["Submitted"])):
        amt = fx(db, _owed(i), i.currency)
        days = (today - i.due_date).days if i.due_date else 0
        b = "Not due" if days <= 0 else "1-30" if days <= 30 else "31-60" if days <= 60 else "61-90" if days <= 90 else "90+"
        buckets[b] += amt
        items.append({"invoice_id": i.id, "number": i.number, "total": i.total, "balance_due": r2(_owed(i)), "currency": i.currency, "due_date": i.due_date.isoformat() if i.due_date else None,
                      "days_overdue": max(days, 0), "bucket": b})
    pos = []
    for po in db.query(PurchaseOrder).filter(PurchaseOrder.status.in_(["Requested", "Awaiting Client Approval"])):
        sow = db.get(Sow, po.sow_id)
        pos.append({"po_id": po.id, "sow_number": sow.number if sow else None, "amount": po.amount, "currency": po.currency,
                    "status": po.status, "days_waiting": (today - po.requested_on).days if po.requested_on else None,
                    "next_follow_up": po.next_follow_up.isoformat() if po.next_follow_up else None,
                    "overdue_follow_up": bool(po.next_follow_up and po.next_follow_up < today)})
    unbilled = []
    for ms_sow in db.query(Sow).filter(Sow.status == "Signed"):
        from ..models import Milestone
        for ms in db.query(Milestone).filter(Milestone.sow_id == ms_sow.id, Milestone.status == "Completed"):
            unbilled.append({"sow_number": ms_sow.number, "milestone": ms.name, "amount": ms.amount, "currency": ms_sow.currency})
    return {"currency": settings.reporting_currency, "dso_days": dso(db), "aging": [{"bucket": k, "amount": r2(v)} for k, v in buckets.items()],
            "invoices": items, "pending_pos": pos, "unbilled_milestones": unbilled}


def dashboard(db: Session, year: int) -> dict:
    p = pnl(db, year)
    pipe = pipeline(db)
    rec = receivables(db)
    return {
        "currency": settings.reporting_currency, "year": year,
        "kpis": {
            "open_pipeline": pipe["open_amount"], "weighted_pipeline": pipe["weighted_pipeline"], "win_rate": pipe["win_rate"],
            "revenue_ytd": p["totals"]["revenue"], "cost_ytd": p["totals"]["cost"], "gross_margin_ytd": p["totals"]["gross_margin"],
            "margin_pct_ytd": p["totals"]["margin_pct"], "unbilled_wip": p["totals"]["unbilled"],
            "margin_pct_incl_unbilled": p["totals"]["margin_pct_incl_unbilled"], "revenue_forecast": p["totals"]["revenue_forecast"],
            "receivables": r2(sum(a["amount"] for a in rec["aging"])), "dso_days": rec["dso_days"],
            "utilisation_pct": utilisation(db, date.today().strftime("%Y-%m"))["team_pct"],
            "pos_pending": len(rec["pending_pos"]), "po_follow_ups_overdue": sum(1 for x in rec["pending_pos"] if x["overdue_follow_up"]),
            "new_intakes": db.query(PmoIntake).filter(PmoIntake.status == "New").count(),
            "active_projects": db.query(Project).filter(Project.status == "Active").count(),
            "sows_in_review": db.query(Sow).filter(Sow.status.in_(["In Review", "Approved", "Sent to Client"])).count(),
        },
        "monthly": monthly(db, year), "pipeline": pipe["stages"], "top_projects": p["projects"][:8], "aging": rec["aging"],
    }
