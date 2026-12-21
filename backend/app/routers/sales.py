"""Sales productivity API: 1-click dialer (Exotel), call recording, WhatsApp (Meta Cloud API), follow-ups, leaderboard."""
import json
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse, Response
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..integrations import comms
from ..models import Account, Activity, Communication, Contact, Deal, FollowUp, FollowUpRule, User, WhatsAppTemplate
from ..security import audit, current_user, require
from ..services import events, sales_service
from ..services.common import get_or_404, parse_date
from .crud import crud_router


def conversations_on():
    """WhatsApp and calls are switched off for every role unless CONVERSATIONS=on."""
    if not settings.conversations_enabled:
        raise HTTPException(404, "Conversations (WhatsApp and calls) are switched off.")


router = APIRouter(tags=["sales"])
comms_router = APIRouter(tags=["sales"], dependencies=[Depends(conversations_on)])  # calls, WhatsApp, call log
hooks = APIRouter(prefix="/webhooks", tags=["provider webhooks"], dependencies=[Depends(conversations_on)])  # no login: providers call these
CALLERS = ("sales", "pmo", "finance")

templates_router = crud_router(WhatsAppTemplate, "/whatsapp/templates", ["name", "language", "body", "params", "active"],
                               ("sales",), ("name", "body"))
rules_router = crud_router(FollowUpRule, "/follow-up-rules", ["stage", "days_after", "channel", "title", "repeat_every_days", "active"],
                           ("sales", "pmo"), ("stage", "title"))


def follow_ups_on():
    """Follow-ups are parked while Zoho CRM is the CRM: tasks are kept in Zoho, never in two places."""
    if not settings.follow_ups_enabled:
        raise HTTPException(404, "Follow-ups are switched off while Zoho CRM is the CRM. Use Zoho CRM tasks.")


def _names(db):
    return {u.id: u.name for u in db.query(User)}


def comm_dict(db: Session, c: Communication, names=None) -> dict:
    names = names or _names(db)
    d = c.to_dict()
    d.pop("recording_url", None)  # never expose provider URLs; play through /calls/{id}/recording
    contact = db.get(Contact, c.contact_id) if c.contact_id else None
    deal = db.get(Deal, c.deal_id) if c.deal_id else None
    d.update(user=names.get(c.user_id), contact=contact.name if contact else None, deal=deal.name if deal else None,
             has_recording=bool(c.recording_url), account=db.get(Account, c.account_id).name if c.account_id else None)
    return d


def _fmt_dur(sec):
    return f"{(sec or 0) // 60}m {(sec or 0) % 60:02d}s"


def _default_deal(db: Session, contact: Contact | None) -> Deal | None:
    if not contact:
        return None
    q = db.query(Deal).filter(Deal.account_id == contact.account_id)
    return q.filter(Deal.stage.notin_(["Closed-Won", "Closed-Lost"])).order_by(Deal.id.desc()).first() or q.order_by(Deal.id.desc()).first()


def _log_call_activity(db: Session, c: Communication):
    if not c.deal_id or c.meta.get("activity_logged"):
        return
    contact = db.get(Contact, c.contact_id) if c.contact_id else None
    text = f"Call to {contact.name if contact else c.to_number} · {c.status}"
    if c.status == "completed":
        text += f" · {_fmt_dur(c.duration_sec)}" + (" · recorded" if c.recording_url else "")
    db.add(Activity(deal_id=c.deal_id, kind="Call", note=text, user_id=c.user_id))
    c.meta = {**(c.meta or {}), "activity_logged": True}


def _apply_call_result(db: Session, c: Communication, res: dict):
    c.status = res.get("status") or c.status
    if res.get("duration") is not None:
        c.duration_sec = res["duration"]
    if res.get("recording_url"):
        c.recording_url = res["recording_url"]
    if c.status in ("completed", "no-answer", "busy", "failed", "canceled"):
        _log_call_activity(db, c)


# ================================================================ 1-click dialer
@comms_router.post("/calls")
def start_call(data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*CALLERS))):
    contact = get_or_404(db, Contact, int(data["contact_id"])) if data.get("contact_id") else None
    number = (contact.phone if contact else None) or data.get("phone")
    if not number:
        raise HTTPException(422, "This contact has no phone number. Add one on the account page.")
    if comms.exotel_live() and not user.phone:
        raise HTTPException(422, "Add your own phone number (Admin → Users) so Exotel can ring you first.")
    deal = get_or_404(db, Deal, int(data["deal_id"])) if data.get("deal_id") else _default_deal(db, contact)
    record = settings.call_recording and not (contact and contact.do_not_record)
    c = Communication(channel="call", direction="outbound", user_id=user.id, contact_id=contact.id if contact else None,
                      account_id=contact.account_id if contact else (deal.account_id if deal else None), deal_id=deal.id if deal else None,
                      from_number=user.phone, to_number=number, status="queued", recorded=record, meta={})
    db.add(c)
    db.flush()
    cb = f"{settings.public_base_url}/api/webhooks/exotel?token={settings.exotel_webhook_token}" if settings.public_base_url else None
    try:
        res = comms.exotel_connect(user.phone or "agent", number, record, cb)
    except comms.CommsError as e:
        c.status, c.meta = "failed", {"error": str(e)}
        db.commit()
        raise HTTPException(502, str(e)) from e
    c.external_id, c.provider, c.status = res["sid"], res["provider"], res["status"]
    if res["provider"] == "mock":  # simulate the provider's completion callback
        _apply_call_result(db, c, comms.mock_call_result(record))
    events.emit(db, "call.started", {"communication_id": c.id, "deal_id": c.deal_id, "user_id": user.id})
    db.commit()
    return comm_dict(db, c)


@comms_router.post("/calls/{cid}/refresh")
def refresh_call(cid: int, db: Session = Depends(get_db), user=Depends(require(*CALLERS))):
    """Poll Exotel for the final status (useful when the callback URL isn't publicly reachable, e.g. a private Codespace)."""
    c = get_or_404(db, Communication, cid)
    if c.provider == "exotel" and c.external_id and c.status not in ("completed", "no-answer", "busy", "failed"):
        call = comms.exotel_call_details(c.external_id)
        _apply_call_result(db, c, comms.parse_exotel_callback({**call, "Sid": call.get("Sid")}))
        db.commit()
    return comm_dict(db, c)


@comms_router.post("/calls/{cid}/outcome")
def call_outcome(cid: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*CALLERS))):
    c = get_or_404(db, Communication, cid)
    c.outcome, c.notes = data.get("outcome"), data.get("notes")
    if c.deal_id and (c.outcome or c.notes):
        db.add(Activity(deal_id=c.deal_id, kind="Call", user_id=user.id,
                        note=f"Call outcome: {c.outcome or ''}{' · ' + c.notes if c.notes else ''}"))
    nxt = data.get("follow_up")
    fu = None
    if nxt and nxt.get("due_at") and settings.follow_ups_enabled:
        deal = db.get(Deal, c.deal_id) if c.deal_id else None
        fu = sales_service.create_follow_up(db, title=nxt.get("title") or f"Follow up: {c.outcome or 'call'}", owner_id=user.id,
                                            due_at=sales_service._dt(nxt["due_at"]), channel=nxt.get("channel") or "Call", deal=deal,
                                            account_id=c.account_id, contact_id=c.contact_id, source="call-outcome")
    db.commit()
    return {**comm_dict(db, c), "follow_up_id": fu.id if fu else None}


@comms_router.get("/calls/{cid}/recording")
def recording(cid: int, db: Session = Depends(get_db), user=Depends(current_user)):
    c = get_or_404(db, Communication, cid)
    if user.role not in ("admin", "management") and c.user_id != user.id:
        raise HTTPException(403, "Only the person who made the call, management or admin can play this recording")
    if not c.recording_url:
        raise HTTPException(404, "No recording for this call")
    try:
        content, ctype = comms.fetch_recording(c.recording_url)
    except comms.CommsError as e:
        raise HTTPException(502, str(e)) from e
    audit(db, user, "play_recording", "Communication", c.id)
    db.commit()
    return Response(content, media_type=ctype, headers={"Cache-Control": "private, no-store"})


@comms_router.get("/communications")
def communications(channel: str | None = None, deal_id: int | None = None, contact_id: int | None = None, mine: bool = False,
                   limit: int = 100, db: Session = Depends(get_db), user=Depends(current_user)):
    q = db.query(Communication)
    if channel:
        q = q.filter(Communication.channel == channel)
    if deal_id:
        q = q.filter(Communication.deal_id == deal_id)
    if contact_id:
        q = q.filter(Communication.contact_id == contact_id)
    if mine:
        q = q.filter(Communication.user_id == user.id)
    names = _names(db)
    return [comm_dict(db, c, names) for c in q.order_by(Communication.id.desc()).limit(min(limit, 500))]


# ================================================================ WhatsApp
def _window_open(db: Session, contact: Contact) -> bool:
    last_in = (db.query(Communication).filter(Communication.channel == "whatsapp", Communication.direction == "inbound",
                                              Communication.contact_id == contact.id).order_by(Communication.id.desc()).first())
    return bool(last_in and last_in.created_at > datetime.utcnow() - timedelta(hours=24))


@comms_router.get("/whatsapp/threads")
def wa_threads(db: Session = Depends(get_db), user=Depends(current_user)):
    latest: dict = {}
    for c in db.query(Communication).filter(Communication.channel == "whatsapp").order_by(Communication.id.desc()).limit(2000):
        key = c.contact_id or f"num:{comms.digits(c.from_number if c.direction == 'inbound' else c.to_number)[-10:]}"
        t = latest.setdefault(key, {"key": str(key), "contact_id": c.contact_id, "last": c, "unanswered": 0, "count": 0})
        t["count"] += 1
        if c.direction == "inbound" and t["last"] is c:
            t["unanswered"] = 1
    out = []
    for t in latest.values():
        c = t["last"]
        contact = db.get(Contact, c.contact_id) if c.contact_id else None
        out.append({"key": t["key"], "contact_id": c.contact_id, "contact": contact.name if contact else (c.meta or {}).get("profile_name") or c.from_number,
                    "account": db.get(Account, contact.account_id).name if contact else "Unknown number",
                    "phone": contact.phone if contact else c.from_number, "last_text": c.body, "last_at": c.created_at.isoformat(),
                    "last_direction": c.direction, "awaiting_reply": bool(t["unanswered"]), "messages": t["count"]})
    return out


@comms_router.get("/whatsapp/thread/{contact_id}")
def wa_thread(contact_id: int, db: Session = Depends(get_db), user=Depends(current_user)):
    contact = get_or_404(db, Contact, contact_id)
    names = _names(db)
    msgs = db.query(Communication).filter(Communication.channel == "whatsapp", Communication.contact_id == contact.id).order_by(Communication.id).all()
    return {"contact": {**contact.to_dict(), "account": db.get(Account, contact.account_id).name}, "window_open": _window_open(db, contact),
            "mode": settings.whatsapp_mode, "messages": [comm_dict(db, m, names) for m in msgs]}


@comms_router.post("/whatsapp/send")
def wa_send(data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*CALLERS))):
    contact = get_or_404(db, Contact, int(data.get("contact_id") or 0))
    if not contact.phone:
        raise HTTPException(422, "This contact has no phone number")
    tpl = get_or_404(db, WhatsAppTemplate, int(data["template_id"])) if data.get("template_id") else None
    text = (data.get("text") or "").strip()
    if not tpl and not text:
        raise HTTPException(422, "Type a message or choose a template")
    window = _window_open(db, contact)
    if not tpl and not window:
        raise HTTPException(400, "WhatsApp only allows free-text replies within 24 hours of the client's last message. Start the conversation with an approved template.")
    if tpl and not window and not contact.whatsapp_opt_in:
        raise HTTPException(400, f"{contact.name} hasn't opted in to WhatsApp. Record their consent on the contact before messaging them first.")
    params = [str(p) for p in (data.get("params") or [])]
    body = text
    if tpl:
        body = tpl.body
        for i, p in enumerate(params, start=1):
            body = body.replace(f"{{{{{i}}}}}", p)
    deal = get_or_404(db, Deal, int(data["deal_id"])) if data.get("deal_id") else _default_deal(db, contact)
    c = Communication(channel="whatsapp", direction="outbound", user_id=user.id, contact_id=contact.id, account_id=contact.account_id,
                      deal_id=deal.id if deal else None, to_number=contact.phone, body=body, template=tpl.name if tpl else None,
                      status="sending", meta={})
    db.add(c)
    db.flush()
    try:
        res = comms.whatsapp_send(contact.phone, text=None if tpl else text, template=tpl.name if tpl else None,
                                  language=tpl.language if tpl else "en", params=params)
    except comms.CommsError as e:
        c.status, c.meta = "failed", {"error": str(e)}
        db.commit()
        raise HTTPException(502, str(e)) from e
    c.external_id, c.provider, c.status = res["id"], res["provider"], "sent"
    if deal:
        db.add(Activity(deal_id=deal.id, kind="WhatsApp", user_id=user.id, note=f"WhatsApp to {contact.name}: {body[:200]}"))
    events.emit(db, "whatsapp.sent", {"communication_id": c.id, "contact_id": contact.id})
    db.commit()
    return comm_dict(db, c)


def _ingest_inbound(db: Session, msg: dict) -> Communication:
    if msg.get("id") and db.query(Communication).filter(Communication.external_id == msg["id"]).first():
        return None  # Meta retries webhooks; keep it idempotent
    contact = next((ct for ct in db.query(Contact).filter(Contact.phone.isnot(None)) if comms.same_number(ct.phone, msg["from"])), None)
    deal = _default_deal(db, contact)
    c = Communication(channel="whatsapp", direction="inbound", contact_id=contact.id if contact else None,
                      account_id=contact.account_id if contact else None, deal_id=deal.id if deal else None, from_number=msg["from"],
                      body=msg.get("text"), status="received", external_id=msg.get("id"),
                      provider="meta" if comms.whatsapp_live() else "mock", meta={"profile_name": msg.get("name"), "type": msg.get("type")})
    db.add(c)
    if contact:
        contact.whatsapp_opt_in = True  # the client messaged us first
    if deal:
        db.add(Activity(deal_id=deal.id, kind="WhatsApp", note=f"WhatsApp from {contact.name}: {(msg.get('text') or '')[:200]}"))
    db.flush()
    events.emit(db, "whatsapp.received", {"communication_id": c.id, "contact_id": c.contact_id, "matched": bool(contact)})
    return c


@comms_router.post("/whatsapp/simulate-inbound")
def wa_simulate(data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*CALLERS))):
    """Mock mode only: pretend the client replied, to try the 24-hour window and inbox."""
    if comms.whatsapp_live():
        raise HTTPException(400, "Not available in live mode")
    contact = get_or_404(db, Contact, int(data.get("contact_id") or 0))
    c = _ingest_inbound(db, {"id": f"wamid.mock.in.{datetime.utcnow().timestamp()}", "from": contact.phone or "0",
                             "text": data.get("text") or "Thanks, received. Let's talk tomorrow.", "type": "text", "name": contact.name})
    db.commit()
    return comm_dict(db, c)


@hooks.get("/whatsapp")
def wa_verify(request: Request):
    q = request.query_params
    if q.get("hub.mode") == "subscribe" and settings.whatsapp_verify_token and q.get("hub.verify_token") == settings.whatsapp_verify_token:
        return PlainTextResponse(q.get("hub.challenge", ""))
    raise HTTPException(403, "Verification failed")


@hooks.post("/whatsapp")
async def wa_webhook(request: Request, db: Session = Depends(get_db)):
    raw = await request.body()
    if not comms.verify_meta_signature(raw, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(401, "Bad signature")
    msgs, statuses = comms.parse_whatsapp_webhook(json.loads(raw or b"{}"))
    for m in msgs:
        _ingest_inbound(db, m)
    for s in statuses:
        c = db.query(Communication).filter(Communication.external_id == s["id"]).first()
        if c and s["status"]:
            c.status = s["status"]
            if s.get("error"):
                c.meta = {**(c.meta or {}), "error": s["error"]}
    db.commit()
    return {"ok": True, "messages": len(msgs), "statuses": len(statuses)}


@hooks.post("/exotel")
async def exotel_webhook(request: Request, token: str = "", db: Session = Depends(get_db)):
    if (settings.exotel_webhook_token or comms.exotel_live()) and token != settings.exotel_webhook_token:
        raise HTTPException(401, "Bad token")
    ctype = request.headers.get("content-type", "")
    payload = await request.json() if "json" in ctype else dict(await request.form())
    res = comms.parse_exotel_callback(payload)
    c = db.query(Communication).filter(Communication.external_id == res["sid"]).first() if res["sid"] else None
    if not c:
        return {"ok": True, "matched": False}
    _apply_call_result(db, c, res)
    events.emit(db, "call.completed", {"communication_id": c.id, "status": c.status, "duration": c.duration_sec})
    db.commit()
    return {"ok": True, "matched": True}


# ================================================================ follow-ups
def fu_dict(db: Session, f: FollowUp, names) -> dict:
    d = f.to_dict()
    now = datetime.utcnow()
    deal = db.get(Deal, f.deal_id) if f.deal_id else None
    contact = db.get(Contact, f.contact_id) if f.contact_id else None
    acc = db.get(Account, f.account_id) if f.account_id else None
    bucket = None
    if f.status == "Open":
        bucket = "Overdue" if f.due_at < now and f.due_at.date() < now.date() else "Today" if f.due_at.date() == now.date() else "Upcoming"
    d.update(owner=names.get(f.owner_id), deal=deal.name if deal else None, deal_stage=deal.stage if deal else None,
             contact=contact.name if contact else None, contact_phone=contact.phone if contact else None, account=acc.name if acc else None,
             bucket=bucket)
    return d


@router.get("/follow-ups", dependencies=[Depends(follow_ups_on)])
def follow_ups(scope: str = "mine", status: str = "Open", deal_id: int | None = None, db: Session = Depends(get_db), user=Depends(current_user)):
    q = db.query(FollowUp)
    if status != "all":
        q = q.filter(FollowUp.status == status)
    if deal_id:
        q = q.filter(FollowUp.deal_id == deal_id)
    elif scope == "mine" or user.role == "sales" and scope != "team":
        q = q.filter(FollowUp.owner_id == user.id)
    names = _names(db)
    return [fu_dict(db, f, names) for f in q.order_by(FollowUp.due_at).limit(500)]


@router.post("/follow-ups", dependencies=[Depends(follow_ups_on)])
def create_fu(data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*CALLERS))):
    if not data.get("title") or not data.get("due_at"):
        raise HTTPException(422, "title and due_at are required")
    deal = get_or_404(db, Deal, int(data["deal_id"])) if data.get("deal_id") else None
    f = sales_service.create_follow_up(db, title=data["title"], owner_id=int(data.get("owner_id") or user.id), due_at=sales_service._dt(data["due_at"]),
                                       channel=data.get("channel") or "Call", deal=deal, account_id=data.get("account_id"),
                                       contact_id=data.get("contact_id") or None, repeat_every_days=data.get("repeat_every_days") or None,
                                       repeat_until=parse_date(data.get("repeat_until")) if data.get("repeat_until") else None, notes=data.get("notes"))
    db.commit()
    return fu_dict(db, f, _names(db))


@router.put("/follow-ups/{fid}", dependencies=[Depends(follow_ups_on)])
def update_fu(fid: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*CALLERS))):
    f = get_or_404(db, FollowUp, fid)
    for k in ("title", "channel", "notes", "contact_id", "repeat_every_days"):
        if k in data:
            setattr(f, k, data[k] or None if k in ("contact_id", "repeat_every_days") else data[k])
    if data.get("due_at"):
        f.due_at = sales_service._dt(data["due_at"])
    if "repeat_until" in data:
        f.repeat_until = parse_date(data["repeat_until"]) if data["repeat_until"] else None
    if data.get("snooze_days"):
        f.due_at = max(f.due_at, datetime.utcnow()) + timedelta(days=int(data["snooze_days"]))
    db.commit()
    return fu_dict(db, f, _names(db))


@router.post("/follow-ups/{fid}/complete", dependencies=[Depends(follow_ups_on)])
def complete_fu(fid: int, data: dict = Body(default={}), db: Session = Depends(get_db), user=Depends(require(*CALLERS))):
    out = sales_service.complete(db, get_or_404(db, FollowUp, fid), user, data.get("outcome"), data.get("next"))
    db.commit()
    return out


@router.post("/follow-ups/{fid}/skip", dependencies=[Depends(follow_ups_on)])
def skip_fu(fid: int, data: dict = Body(default={}), db: Session = Depends(get_db), user=Depends(require(*CALLERS))):
    f = get_or_404(db, FollowUp, fid)
    f.status, f.outcome, f.done_at = "Skipped", data.get("reason"), datetime.utcnow()
    db.commit()
    return {"ok": True}


# ================================================================ leaderboard + my day
@router.get("/leaderboard")
def board(period: str = "month", db: Session = Depends(get_db), user=Depends(current_user)):
    if period not in ("week", "month", "quarter", "year"):
        raise HTTPException(422, "period must be week, month, quarter or year")
    return sales_service.leaderboard(db, period)


@router.get("/my-day")
def my_day(db: Session = Depends(get_db), user=Depends(current_user)):
    names = _names(db)
    today_end = datetime.combine(date.today(), datetime.max.time())
    fus = [] if not settings.follow_ups_enabled else db.query(FollowUp).filter(FollowUp.owner_id == user.id, FollowUp.status == "Open", FollowUp.due_at <= today_end + timedelta(days=7)).order_by(FollowUp.due_at).all()
    lb = sales_service.leaderboard(db, "month")
    me = next((r for r in lb["activity"] if r["user_id"] == user.id), None)
    recent = [] if not settings.conversations_enabled else db.query(Communication).filter(Communication.user_id == user.id).order_by(Communication.id.desc()).limit(8).all()
    return {"follow_ups": [fu_dict(db, f, names) for f in fus], "me": me, "team_size": len(lb["activity"]),
            "recent": [comm_dict(db, c, names) for c in recent],
            "modes": {"telephony": settings.telephony_mode, "whatsapp": settings.whatsapp_mode, "recording": settings.call_recording},
            "my_phone": user.phone}
