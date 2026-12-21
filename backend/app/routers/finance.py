"""C-suite financials API: company P&L to EBITDA, revenue and margin, forecast, cash and people, monthly pack, finance data."""
from datetime import date

from fastapi import APIRouter, Body, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import ReportPack
from ..security import audit, require
from ..services import finance_service as fs
from ..services import pack_service
from ..services.common import get_or_404

router = APIRouter(prefix="/finance", tags=["C-suite financials"])
READ = ("management", "finance")  # admin always passes
WRITE = ("finance",)


@router.get("/categories")
def categories(user=Depends(require(*READ))):
    return {"categories": fs.CATEGORIES, "lines": [{"key": k, "label": ln, "section": s} for k, ln, s in fs.LINES]}


@router.get("/company-pnl")
def company_pnl(year: int | None = None, entity: str | None = None, db: Session = Depends(get_db), user=Depends(require(*READ))):
    return fs.company_pnl(db, year or date.today().year, entity or None)


@router.get("/revenue-margin")
def revenue_margin(year: int | None = None, db: Session = Depends(get_db), user=Depends(require(*READ))):
    return fs.revenue_margin(db, year or date.today().year)


@router.get("/forecast")
def forecast(months: int = 12, db: Session = Depends(get_db), user=Depends(require(*READ))):
    return fs.forecast(db, max(1, min(months, 24)))


@router.get("/cash-people")
def cash_people(db: Session = Depends(get_db), user=Depends(require(*READ))):
    return fs.cash_people(db)


# ------------------------------------------------------------ finance data
@router.get("/data-status")
def data_status(db: Session = Depends(get_db), user=Depends(require(*READ))):
    return fs.data_status(db)


@router.post("/ledger/sync")
def ledger_sync(data: dict = Body(default={}), db: Session = Depends(get_db), user=Depends(require(*WRITE))):
    out = fs.sync_ledger(db, data.get("months") or None)
    audit(db, user, "ledger_sync", "LedgerLine", None, {"entity_months": out["entity_months"]})
    db.commit()
    return out


@router.post("/ledger/upload")
async def ledger_upload(file: UploadFile = File(...), db: Session = Depends(get_db), user=Depends(require(*WRITE))):
    out = fs.upload_ledger(db, await file.read())
    audit(db, user, "ledger_upload", "LedgerLine", None, {"file": file.filename, **out})
    db.commit()
    return out


@router.post("/payroll/upload")
async def payroll_upload(file: UploadFile = File(...), db: Session = Depends(get_db), user=Depends(require(*WRITE))):
    out = fs.upload_payroll(db, await file.read())
    audit(db, user, "payroll_upload", "PayrollCost", None, {"file": file.filename, "saved": out["saved"]})
    db.commit()
    return out


@router.get("/gl-accounts")
def gl_accounts(db: Session = Depends(get_db), user=Depends(require(*READ))):
    return fs.gl_accounts(db)


@router.put("/gl-accounts")
def set_gl_account(data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*WRITE))):
    if not data.get("account_name") or not data.get("category"):
        raise HTTPException(422, "account_name and category are required")
    out = fs.set_gl_map(db, data.get("account_code") or "", data["account_name"], data["category"])
    audit(db, user, "gl_map", "GlMap", out["id"], {"account": data["account_name"], "category": data["category"]})
    db.commit()
    return out


# ------------------------------------------------------------ monthly pack
@router.get("/packs")
def packs(db: Session = Depends(get_db), user=Depends(require(*READ))):
    from ..config import settings
    rows = db.query(ReportPack).order_by(ReportPack.id.desc()).limit(36).all()
    nxt = fs.nth_working_day(date.today().strftime("%Y-%m"), settings.pack_working_day)
    if nxt < date.today():
        nxt = fs.nth_working_day(fs.add_months(date.today().strftime("%Y-%m"), 1), settings.pack_working_day)
    return {"packs": [{k: v for k, v in p.to_dict().items() if k not in ("pdf", "xlsx")} for p in rows],
            "recipients": pack_service.recipients(db), "smtp": bool(settings.smtp_host),
            "schedule": {"working_day": settings.pack_working_day, "next_run": nxt.isoformat()}}


@router.post("/packs/{month}")
def make_pack(month: str, data: dict = Body(default={}), db: Session = Depends(get_db), user=Depends(require(*WRITE))):
    month = fs._month(month)
    p = pack_service.generate(db, month, send=bool(data.get("send")), trigger="manual")
    audit(db, user, "pack_generate", "ReportPack", p.id, {"month": month, "send": bool(data.get("send"))})
    db.commit()
    return {k: v for k, v in p.to_dict().items() if k not in ("pdf", "xlsx")}


@router.get("/packs/{pid}/file.{kind}")
def pack_file(pid: int, kind: str, db: Session = Depends(get_db), user=Depends(require(*READ))):
    p = get_or_404(db, ReportPack, pid)
    if kind not in ("pdf", "xlsx"):
        raise HTTPException(404, "pdf or xlsx")
    body = p.pdf if kind == "pdf" else p.xlsx
    media = "application/pdf" if kind == "pdf" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(body, media_type=media, headers={"Content-Disposition": f'attachment; filename="Sandhata_C-suite_pack_{p.month}.{kind}"',
                                                     "Cache-Control": "private, no-store"})
