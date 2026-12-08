"""In-process scheduler: Zoho CRM sync, accounting payment sync, the daily exceptions digest, the nightly ledger pull and
the monthly C-suite pack.
Runs one background thread per app process; set SCHEDULER=off when running several replicas and use one worker."""
import logging
import threading
import time
from datetime import date, datetime

from .config import settings
from .db import SessionLocal

log = logging.getLogger("p360.scheduler")
_state = {"crm": 0.0, "payments": 0.0, "digest": None, "ledger": None, "pack": None, "started": False}


def _job(name, fn):
    with SessionLocal() as db:
        try:
            out = fn(db)
            db.commit()
            log.info("%s: %s", name, {k: v for k, v in (out or {}).items() if not isinstance(v, list)})
        except Exception as e:  # keep the loop alive; the failure is visible in the log and integration runs
            db.rollback()
            log.warning("%s failed: %s", name, e)


def tick(now: float | None = None):
    now = now or time.time()
    if settings.crm_source == "zoho_crm" and now - _state["crm"] >= settings.crm_sync_minutes * 60:
        _state["crm"] = now
        from .integrations import zoho_crm
        _job("zoho_crm_sync", zoho_crm.sync)
    if now - _state["payments"] >= settings.payment_sync_minutes * 60:
        _state["payments"] = now
        from .services import invoice_service
        _job("payment_sync", invoice_service.sync_payments)
    if datetime.now().hour == settings.digest_hour and _state["digest"] != date.today():
        _state["digest"] = date.today()
        from .services import exceptions
        _job("exceptions_digest", exceptions.send_digest)
    if datetime.now().hour == settings.ledger_sync_hour and _state["ledger"] != date.today():
        _state["ledger"] = date.today()
        from .services import finance_service
        _job("ledger_sync", lambda db: finance_service.sync_ledger(db))
        if settings.zoho_mode == "live":  # employees and their monthly CTC from Zoho People
            from .routers import platform
            _job("zoho_people_employees", lambda db: platform.sync_employees(db=db, user=None))
    if datetime.now().hour >= settings.digest_hour and _state["pack"] != date.today():
        _state["pack"] = date.today()  # checked once a day; sends last month's pack on working day N (or the first day after)
        from .services import pack_service
        _job("csuite_pack", pack_service.due)


def start():
    if _state["started"] or not settings.scheduler:
        return
    _state["started"] = True
    _state["crm"] = _state["payments"] = time.time()  # first runs after one interval, not at boot

    def loop():
        while True:
            time.sleep(60)
            tick()

    threading.Thread(target=loop, name="p360-scheduler", daemon=True).start()
    log.info("scheduler started (CRM sync every %s min if CRM_SOURCE=zoho_crm, payments every %s min, digest at %s:00)",
             settings.crm_sync_minutes, settings.payment_sync_minutes, settings.digest_hour)
