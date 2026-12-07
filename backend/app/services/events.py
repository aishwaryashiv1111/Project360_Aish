"""In-process event bus + outbound HMAC-signed webhooks. Every module talks through here."""
import hashlib
import hmac
import json
import logging
from collections import defaultdict
from typing import Callable

import httpx
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Event, Webhook

log = logging.getLogger("p360.events")
_handlers: dict[str, list[Callable]] = defaultdict(list)

EVENT_TYPES = [
    "deal.stage_changed", "deal.closed_won", "intake.accepted", "sow.status_changed", "sow.signed",
    "po.requested", "po.chased", "po.received", "milestone.completed", "recon.approved",
    "invoice.created", "invoice.status_changed", "timesheets.synced", "analytics.pushed",
    "call.started", "call.completed", "whatsapp.sent", "whatsapp.received",
]


def on(event_type: str):
    def deco(fn):
        _handlers[event_type].append(fn)
        return fn
    return deco


def sign(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def emit(db: Session, event_type: str, payload: dict) -> Event:
    ev = Event(type=event_type, payload=payload, delivered=[])
    db.add(ev)
    db.flush()
    for fn in _handlers.get(event_type, []):
        fn(db, payload)
    hooks = db.query(Webhook).filter(Webhook.active.is_(True)).all()
    results = []
    for h in hooks:
        if "*" not in h.events and event_type not in h.events:
            continue
        body = json.dumps({"id": ev.id, "type": event_type, "payload": payload}, default=str).encode()
        try:
            r = httpx.post(h.url, content=body, timeout=settings.webhook_timeout, headers={
                "Content-Type": "application/json", "X-P360-Event": event_type, "X-P360-Signature": sign(h.secret, body)})
            results.append({"webhook": h.id, "status": r.status_code})
        except Exception as exc:  # never let a subscriber break the business transaction
            log.warning("webhook %s failed: %s", h.url, exc)
            results.append({"webhook": h.id, "error": str(exc)[:200]})
    ev.delivered = results
    return ev
