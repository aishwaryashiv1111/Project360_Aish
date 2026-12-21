import calendar
from datetime import date, timedelta

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ..config import settings
from ..models import FxRate


def get_or_404(db: Session, model, obj_id: int):
    obj = db.get(model, obj_id)
    if not obj:
        raise HTTPException(404, f"{model.__name__} {obj_id} not found")
    return obj


def fx(db: Session, amount: float, currency: str) -> float:
    """Convert to the reporting currency."""
    if not amount:
        return 0.0
    if currency == settings.reporting_currency:
        return float(amount)
    rate = db.query(FxRate).filter(FxRate.currency == currency).first()
    return float(amount) * (rate.rate_to_reporting if rate else 1.0)


def month_bounds(month: str) -> tuple[date, date]:
    y, m = (int(x) for x in month.split("-"))
    return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])


def month_days(month: str):
    start, end = month_bounds(month)
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def month_of(d: date | None) -> str | None:
    return d.strftime("%Y-%m") if d else None


def r2(x: float) -> float:
    return round(float(x or 0), 2)


def parse_date(value) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    from datetime import datetime
    s = str(value).strip()
    for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d/%m/%Y", "%d-%m-%Y", "%b %d, %Y", "%d %b %Y", "%Y/%m/%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Unrecognised date: {s}")


def h(value) -> str:
    """HTML-escape any value for printable documents; None becomes empty."""
    import html

    return "" if value is None else html.escape(str(value), quote=True)
