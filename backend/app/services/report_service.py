"""Management reporting: revenue, cost, P&L, pipeline, receivables. All in the reporting currency."""
from collections import defaultdict
from datetime import date

from sqlalchemy.orm import Session

from ..config import settings
from ..models import (Account, Deal, Employee, ForecastLine, Invoice, PmoIntake, Project, PurchaseOrder, Sow, Timesheet, User)
from .common import fx, month_of, r2

BILLED = ("Milestone Submitted", "GRN Approved", "Submitted", "Paid")


def _months(year: int) -> list[str]:
    return [f"{year}-{m:02d}" for m in range(1, 13)]


def _inv_month(i: Invoice) -> str | None:
    return i.period or month_of(i.issue_date) or month_of(i.created_at.date())


def _actual_cost_rows(db: Session):
    """Yield (project_id, month, cost_in_reporting_ccy, days) from timesheets."""
    sows = {s.id: s for s in db.query(Sow).all()}
    emps = {e.id: e for e in db.query(Employee).all()}
    for t in db.query(Timesheet).filter(Timesheet.sow_id.isnot(None)):
        sow = sows.get(t.sow_id)
        emp = emps.get(t.employee_id)
        if not sow or not emp:
            continue
        days = t.hours / settings.hours_per_day
        yield sow.project_id, month_of(t.work_date), fx(db, days * emp.cost_rate_day, emp.cost_currency), days


def _forecast_rows(db: Session):
    """Yield (project_id, month, revenue, cost) in reporting currency from forecasts of live SOWs."""
    sows = {s.id: s for s in db.query(Sow).filter(Sow.status.in_(["Approved", "Sent to Client", "Signed"]))}
    for fl in db.query(ForecastLine).filter(ForecastLine.sow_id.in_(list(sows) or [-1])):
        sow = sows[fl.sow_id]
        for m, d in (fl.mandays or {}).items():
            d = float(d or 0)
            yield sow.project_id, m, fx(db, d * fl.bill_rate_day, sow.currency), fx(db, d * fl.cost_rate_day, sow.currency)


def _wip_rows(db: Session):
    """Yield (project_id, month, value) for reconciled work not yet invoiced (accrued / unbilled revenue)."""
    from ..models import Reconciliation
    invoiced = {(i.sow_id, i.period) for i in db.query(Invoice).filter(Invoice.kind == "Monthly", Invoice.status != "Cancelled")}
    sows = {s.id: s for s in db.query(Sow)}
    for rec in db.query(Reconciliation):
        for row in (rec.snapshot or {}).get("sow_summary", []):
            s = sows.get(row["sow_id"])
            if not s or s.billing_model not in ("Time & Material", "Retainer") or (s.id, rec.month) in invoiced:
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
    for _, m, rev, c in _forecast_rows(db):
        if m in rows:
            rows[m]["revenue_forecast"] += rev
            rows[m]["cost_forecast"] += c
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
                agg[i.project_id]["receivable"] += fx(db, i.total, i.currency)
    for pid, m, c, d in _actual_cost_rows(db):
        if keep(m):
            agg[pid]["cost"] += c
            agg[pid]["days"] += d
    for pid, m, rev, c in _forecast_rows(db):
        if keep(m):
            agg[pid]["revenue_forecast"] += rev
            agg[pid]["cost_forecast"] += c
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
        projects.append({
            "project_id": pid, "project_code": p.code, "project": p.name, "account": accounts[p.account_id].name,
            "entity": p.entity_code, "status": p.status, "contract_value": r2(a["contract_value"]),
            "revenue": r2(rev), "cost": r2(cost), "gross_margin": r2(rev - cost), "margin_pct": r2((rev - cost) / rev * 100) if rev else 0,
            "revenue_forecast": r2(frev), "cost_forecast": r2(fcost), "margin_forecast": r2(frev - fcost),
            "margin_pct_forecast": r2((frev - fcost) / frev * 100) if frev else 0,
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
                                                          "revenue_forecast", "cost_forecast", "margin_forecast", "receivable")}
    tot["margin_pct_incl_unbilled"] = r2(tot["margin_incl_unbilled"] / (tot["revenue"] + tot["unbilled"]) * 100) if tot["revenue"] + tot["unbilled"] else 0
    tot["margin_pct"] = r2(tot["gross_margin"] / tot["revenue"] * 100) if tot["revenue"] else 0
    tot["margin_pct_forecast"] = r2(tot["margin_forecast"] / tot["revenue_forecast"] * 100) if tot["revenue_forecast"] else 0
    return {"currency": settings.reporting_currency, "year": year, "totals": tot, "projects": projects,
            "by_account": roll("account"), "by_entity": roll("entity")}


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
        amt = fx(db, i.total, i.currency)
        days = (today - i.due_date).days if i.due_date else 0
        b = "Not due" if days <= 0 else "1-30" if days <= 30 else "31-60" if days <= 60 else "61-90" if days <= 90 else "90+"
        buckets[b] += amt
        items.append({"invoice_id": i.id, "number": i.number, "total": i.total, "currency": i.currency, "due_date": i.due_date.isoformat() if i.due_date else None,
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
    return {"currency": settings.reporting_currency, "aging": [{"bucket": k, "amount": r2(v)} for k, v in buckets.items()],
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
            "receivables": r2(sum(a["amount"] for a in rec["aging"])),
            "pos_pending": len(rec["pending_pos"]), "po_follow_ups_overdue": sum(1 for x in rec["pending_pos"] if x["overdue_follow_up"]),
            "new_intakes": db.query(PmoIntake).filter(PmoIntake.status == "New").count(),
            "active_projects": db.query(Project).filter(Project.status == "Active").count(),
            "sows_in_review": db.query(Sow).filter(Sow.status.in_(["In Review", "Approved", "Sent to Client"])).count(),
        },
        "monthly": monthly(db, year), "pipeline": pipe["stages"], "top_projects": p["projects"][:8], "aging": rec["aging"],
    }
