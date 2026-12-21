"""Custom follow-ups (manual, recurring, stage cadence rules, call outcomes) and the sales leaderboard."""
from datetime import date, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Activity, Communication, Deal, FollowUp, FollowUpRule, User
from . import events
from .common import fx, r2

ACTIVITY_POINTS = {"calls": 2, "whatsapp": 1, "meetings": 3, "follow_ups_done": 1}


def deal_owner(deal: Deal) -> int | None:
    return deal.account_head_id or deal.owner_id


def points() -> dict:
    """Activity points; follow-ups score only while follow-ups are on, calls and WhatsApp only while conversations are on."""
    off = set() if settings.follow_ups_enabled else {"follow_ups_done"}
    if not settings.conversations_enabled:
        off |= {"calls", "whatsapp"}
    return {k: v for k, v in ACTIVITY_POINTS.items() if k not in off}


def create_follow_up(db: Session, *, title: str, owner_id: int, due_at: datetime, channel: str = "Call",
                     deal: Deal | None = None, account_id: int | None = None, contact_id: int | None = None,
                     repeat_every_days: int | None = None, repeat_until: date | None = None, source: str = "manual",
                     notes: str | None = None) -> FollowUp:
    fu = FollowUp(title=title, owner_id=owner_id, due_at=due_at, channel=channel, deal_id=deal.id if deal else None,
                  account_id=account_id or (deal.account_id if deal else None), contact_id=contact_id,
                  repeat_every_days=repeat_every_days or None, repeat_until=repeat_until, source=source, notes=notes)
    db.add(fu)
    db.flush()
    return fu


def complete(db: Session, fu: FollowUp, user: User, outcome: str | None, next_fu: dict | None) -> dict:
    if fu.status != "Open":
        raise HTTPException(400, f"Follow-up is already {fu.status}")
    fu.status, fu.done_at, fu.outcome = "Done", datetime.utcnow(), outcome
    if fu.deal_id:
        db.add(Activity(deal_id=fu.deal_id, kind="Follow-up", user_id=user.id,
                        note=f"Follow-up done ({fu.channel}): {fu.title}" + (f" · {outcome}" if outcome else "")))
    created = []
    deal = db.get(Deal, fu.deal_id) if fu.deal_id else None
    deal_open = not deal or deal.stage not in ("Closed-Won", "Closed-Lost")
    if fu.repeat_every_days and deal_open:  # custom cadence: schedule the next one automatically
        nxt = fu.due_at + timedelta(days=fu.repeat_every_days)
        while nxt < datetime.utcnow():
            nxt += timedelta(days=fu.repeat_every_days)
        if not fu.repeat_until or nxt.date() <= fu.repeat_until:
            created.append(create_follow_up(db, title=fu.title, owner_id=fu.owner_id, due_at=nxt, channel=fu.channel, deal=deal,
                                            account_id=fu.account_id, contact_id=fu.contact_id, repeat_every_days=fu.repeat_every_days,
                                            repeat_until=fu.repeat_until, source="recurring"))
    if next_fu and next_fu.get("due_at"):
        created.append(create_follow_up(db, title=next_fu.get("title") or fu.title, owner_id=fu.owner_id,
                                        due_at=_dt(next_fu["due_at"]), channel=next_fu.get("channel") or fu.channel, deal=deal,
                                        account_id=fu.account_id, contact_id=fu.contact_id, source="manual"))
    return {"done": fu.id, "created": [c.id for c in created]}


def _dt(v) -> datetime:
    if isinstance(v, datetime):
        return v
    s = str(v).replace("Z", "")
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        raise HTTPException(422, f"Invalid date/time: {v}") from None


@events.on("deal.stage_changed")
def apply_stage_rules(db: Session, payload: dict):
    deal = db.get(Deal, payload["deal_id"])
    if not deal:
        return
    to = payload["to"]
    if to in ("Closed-Won", "Closed-Lost"):  # stop chasing a closed deal
        for fu in db.query(FollowUp).filter(FollowUp.deal_id == deal.id, FollowUp.status == "Open"):
            fu.status, fu.outcome = "Skipped", f"Auto-closed: deal {to}"
    owner = deal_owner(deal)
    if not owner or not settings.follow_ups_enabled:
        return
    for rule in db.query(FollowUpRule).filter(FollowUpRule.stage == to, FollowUpRule.active.is_(True)):
        due = datetime.combine(date.today() + timedelta(days=rule.days_after), datetime.min.time()).replace(hour=10)
        create_follow_up(db, title=rule.title.replace("{deal}", deal.name), owner_id=owner, due_at=due, channel=rule.channel,
                         deal=deal, repeat_every_days=rule.repeat_every_days, source="rule",
                         notes=f"Created by rule: on entering {to}, after {rule.days_after} day(s)")


def period_start(period: str) -> datetime:
    today = date.today()
    if period == "week":
        d = today - timedelta(days=today.weekday())
    elif period == "quarter":
        d = date(today.year, 3 * ((today.month - 1) // 3) + 1, 1)
    elif period == "year":
        d = date(today.year, 1, 1)
    else:
        d = today.replace(day=1)
    return datetime.combine(d, datetime.min.time())


def leaderboard(db: Session, period: str = "month") -> dict:
    start = period_start(period)
    people = db.query(User).filter(User.role == "sales", User.active.is_(True)).all()
    rows = {u.id: {"user_id": u.id, "name": u.name, "title": u.title, "revenue_won": 0.0, "deals_won": 0, "calls": 0,
                   "call_minutes": 0.0, "whatsapp": 0, "meetings": 0, "follow_ups_done": 0, "overdue": 0} for u in people}
    for d in db.query(Deal).filter(Deal.stage == "Closed-Won", Deal.closed_at >= start):
        uid = deal_owner(d)
        if uid in rows:
            rows[uid]["revenue_won"] += fx(db, d.amount, d.currency)
            rows[uid]["deals_won"] += 1
    for c in db.query(Communication).filter(Communication.created_at >= start, Communication.direction == "outbound"):
        if c.user_id not in rows:
            continue
        if c.channel == "call" and c.status == "completed":
            rows[c.user_id]["calls"] += 1
            rows[c.user_id]["call_minutes"] += (c.duration_sec or 0) / 60
        elif c.channel == "whatsapp" and c.status != "failed":
            rows[c.user_id]["whatsapp"] += 1
    for a in db.query(Activity).filter(Activity.created_at >= start, Activity.kind == "Meeting"):
        if a.user_id in rows:
            rows[a.user_id]["meetings"] += 1
    now = datetime.utcnow()
    fu_rows = db.query(FollowUp).filter(FollowUp.owner_id.in_(list(rows) or [-1])) if settings.follow_ups_enabled else []
    for f in fu_rows:
        if f.status == "Done" and f.done_at and f.done_at >= start:
            rows[f.owner_id]["follow_ups_done"] += 1
        if f.status == "Open" and f.due_at < now:
            rows[f.owner_id]["overdue"] += 1
    out = []
    for r in rows.values():
        r["activity_points"] = sum(r[k] * w for k, w in points().items())
        r["revenue_won"], r["call_minutes"] = r2(r["revenue_won"]), r2(r["call_minutes"])
        out.append(r)
    by_rev = sorted(out, key=lambda x: (-x["revenue_won"], -x["activity_points"]))
    by_act = sorted(out, key=lambda x: (-x["activity_points"], -x["revenue_won"]))
    return {"period": period, "from": start.date().isoformat(), "updated_at": now.isoformat(), "points": points(),
            "revenue": [{**r, "rank": i + 1} for i, r in enumerate(by_rev)],
            "activity": [{**r, "rank": i + 1} for i, r in enumerate(by_act)]}
