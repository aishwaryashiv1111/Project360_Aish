"""Exotel (click-to-call + recording) and Meta WhatsApp Cloud API connectors.

TELEPHONY_MODE / WHATSAPP_MODE = mock  -> simulated, so the dialer and WhatsApp screens work without accounts.
                               = live  -> real provider calls using the secrets in config.
"""
import hashlib
import hmac
import io
import math
import random
import re
import struct
import uuid
import wave

import httpx

from ..config import settings


class CommsError(RuntimeError):
    pass


def digits(number: str | None) -> str:
    return re.sub(r"\D", "", number or "")


def same_number(a: str | None, b: str | None) -> bool:
    """Match numbers written differently (+91 98..., 098..., 9198...) on their last 10 digits."""
    da, db = digits(a), digits(b)
    return bool(da and db) and da[-10:] == db[-10:]


def e164(number: str) -> str:
    d = digits(number)
    return d  # Meta expects digits incl. country code, no '+'


# ------------------------------------------------------------------ Exotel
def exotel_live() -> bool:
    return settings.telephony_mode == "live"


def exotel_connect(agent_number: str, customer_number: str, record: bool, callback_url: str | None) -> dict:
    """Exotel 'Connect Two Numbers': rings the agent first, then bridges the customer."""
    if not exotel_live():
        return {"sid": f"mock-{uuid.uuid4().hex[:16]}", "status": "queued", "provider": "mock"}
    if not (settings.exotel_api_key and settings.exotel_api_token and settings.exotel_sid and settings.exotel_caller_id):
        raise CommsError("Exotel is not configured (EXOTEL_API_KEY, EXOTEL_API_TOKEN, EXOTEL_SID, EXOTEL_CALLER_ID)")
    data = {"From": agent_number, "To": customer_number, "CallerId": settings.exotel_caller_id,
            "Record": "true" if record else "false", "TimeLimit": "3600"}
    if callback_url:
        data.update({"StatusCallback": callback_url, "StatusCallbackContentType": "application/json",
                     "StatusCallbackEvents[0]": "terminal"})
    url = f"https://{settings.exotel_subdomain}/v1/Accounts/{settings.exotel_sid}/Calls/connect.json"
    r = httpx.post(url, data=data, auth=(settings.exotel_api_key, settings.exotel_api_token), timeout=20)
    if r.status_code >= 400:
        raise CommsError(f"Exotel refused the call ({r.status_code}): {r.text[:300]}")
    call = (r.json() or {}).get("Call", {})
    return {"sid": call.get("Sid"), "status": (call.get("Status") or "queued").lower(), "provider": "exotel"}


def exotel_call_details(sid: str) -> dict:
    url = f"https://{settings.exotel_subdomain}/v1/Accounts/{settings.exotel_sid}/Calls/{sid}.json"
    r = httpx.get(url, auth=(settings.exotel_api_key, settings.exotel_api_token), timeout=20)
    if r.status_code >= 400:
        raise CommsError(f"Exotel call lookup failed ({r.status_code})")
    return (r.json() or {}).get("Call", {})


def parse_exotel_callback(payload: dict) -> dict:
    """Normalise Exotel's status callback (JSON or form) into sid/status/duration/recording."""
    p = {k.lower(): v for k, v in (payload or {}).items()}
    status = (p.get("status") or p.get("callstatus") or "").lower().replace("_", "-")
    dur = p.get("conversationduration") or p.get("duration") or p.get("dialcallduration")
    try:
        dur = int(float(dur)) if dur not in (None, "") else None
    except ValueError:
        dur = None
    return {"sid": p.get("callsid") or p.get("sid"), "status": status or "completed", "duration": dur,
            "recording_url": p.get("recordingurl") or None}


def fetch_recording(url: str) -> tuple[bytes, str]:
    if url.startswith("mock://"):
        return mock_recording(), "audio/wav"
    auth = (settings.exotel_api_key, settings.exotel_api_token) if "exotel" in url else None
    r = httpx.get(url, auth=auth, timeout=60, follow_redirects=True)
    if r.status_code >= 400:
        raise CommsError(f"Recording not available ({r.status_code})")
    return r.content, r.headers.get("content-type", "audio/mpeg")


def mock_recording(seconds: float = 3.0) -> bytes:
    """A short two-tone clip so the recording player works in mock mode."""
    rate = 8000
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = b"".join(struct.pack("<h", int(6000 * math.sin(2 * math.pi * (440 if (i // rate) % 2 == 0 else 660) * i / rate)))
                          for i in range(int(rate * seconds)))
        w.writeframes(frames)
    return buf.getvalue()


def mock_call_result(do_record: bool) -> dict:
    # mock mode only: simulated call outcomes, nothing security-related
    status = random.choices(["completed", "no-answer", "busy"], weights=[7, 2, 1])[0]  # noqa: S311
    dur = random.randint(45, 600) if status == "completed" else 0  # noqa: S311
    return {"status": status, "duration": dur, "recording_url": "mock://recording" if (status == "completed" and do_record) else None}


# ------------------------------------------------------------------ WhatsApp Cloud API
def whatsapp_live() -> bool:
    return settings.whatsapp_mode == "live"


def _wa_url() -> str:
    return f"https://graph.facebook.com/{settings.whatsapp_graph_version}/{settings.whatsapp_phone_number_id}/messages"


def whatsapp_send(to_number: str, text: str | None = None, template: str | None = None, language: str = "en",
                  params: list[str] | None = None) -> dict:
    if not whatsapp_live():
        return {"id": f"wamid.mock.{uuid.uuid4().hex[:20]}", "provider": "mock"}
    if not (settings.whatsapp_token and settings.whatsapp_phone_number_id):
        raise CommsError("WhatsApp is not configured (WHATSAPP_TOKEN, WHATSAPP_PHONE_NUMBER_ID)")
    body = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": e164(to_number)}
    if template:
        tpl = {"name": template, "language": {"code": language}}
        if params:
            tpl["components"] = [{"type": "body", "parameters": [{"type": "text", "text": p} for p in params]}]
        body.update(type="template", template=tpl)
    else:
        body.update(type="text", text={"preview_url": False, "body": text or ""})
    r = httpx.post(_wa_url(), json=body, timeout=20, headers={"Authorization": f"Bearer {settings.whatsapp_token}"})
    data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if r.status_code >= 400:
        err = (data.get("error") or {})
        raise CommsError(f"WhatsApp refused the message: {err.get('message') or r.text[:300]}")
    return {"id": (data.get("messages") or [{}])[0].get("id"), "provider": "meta"}


def verify_meta_signature(raw: bytes, header: str | None) -> bool:
    if not settings.whatsapp_app_secret:
        return not whatsapp_live()  # live mode must have the app secret set
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(settings.whatsapp_app_secret.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.split("=", 1)[1])


def parse_whatsapp_webhook(payload: dict) -> tuple[list[dict], list[dict]]:
    """Returns (incoming messages, status updates) from a Cloud API webhook body."""
    msgs, statuses = [], []
    for entry in payload.get("entry", []) or []:
        for ch in entry.get("changes", []) or []:
            v = ch.get("value", {}) or {}
            names = {c.get("wa_id"): (c.get("profile") or {}).get("name") for c in v.get("contacts", []) or []}
            for m in v.get("messages", []) or []:
                t = m.get("type")
                text = (m.get("text") or {}).get("body") if t == "text" else \
                    (m.get("button") or {}).get("text") or ((m.get("interactive") or {}).get("button_reply") or {}).get("title") or f"[{t}]"
                msgs.append({"id": m.get("id"), "from": m.get("from"), "name": names.get(m.get("from")), "text": text,
                             "timestamp": m.get("timestamp"), "type": t})
            for s in v.get("statuses", []) or []:
                statuses.append({"id": s.get("id"), "status": s.get("status"), "recipient": s.get("recipient_id"),
                                 "error": ((s.get("errors") or [{}])[0]).get("title")})
    return msgs, statuses
