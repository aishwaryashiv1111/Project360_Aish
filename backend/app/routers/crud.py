"""Generic CRUD router factory for simple reference/master tables."""
from datetime import date, datetime

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy import Date, DateTime
from sqlalchemy.orm import Session

from ..db import get_db
from ..security import audit, current_user, require
from ..services.common import get_or_404, parse_date


def coerce(model, data: dict, fields: list[str]) -> dict:
    out = {}
    cols = model.__table__.columns
    for f in fields:
        if f not in data:
            continue
        v = data[f]
        col = cols.get(f)
        if col is not None and isinstance(col.type, (Date, DateTime)) and isinstance(v, str):
            try:
                v = parse_date(v) if v else None
            except ValueError as e:
                raise HTTPException(422, str(e))
        if v == "" and col is not None and col.nullable:
            v = None
        out[f] = v
    return out


def apply(obj, data: dict, fields: list[str]):
    for k, v in coerce(type(obj), data, fields).items():
        setattr(obj, k, v)
    return obj


def crud_router(model, prefix: str, fields: list[str], write_roles: tuple[str, ...], required: tuple[str, ...] = (),
                filters: tuple[str, ...] = (), order=None, read_roles: tuple[str, ...] | None = None,
                strip=None) -> APIRouter:
    """Generic list/create/update/delete routes. read_roles limits who may list (default: anyone signed in);
    strip(row: dict, user) -> dict removes fields a user may not see from each listed row."""
    r = APIRouter(prefix=prefix, tags=[prefix.strip("/")])
    name = model.__name__

    @r.get("")
    def list_items(db: Session = Depends(get_db), user=Depends(require(*read_roles) if read_roles else current_user)):
        rows = [o.to_dict() for o in db.query(model).order_by(order if order is not None else model.id).all()]
        return [strip(x, user) for x in rows] if strip else rows

    @r.post("")
    def create(data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*write_roles))):
        missing = [f for f in required if not data.get(f)]
        if missing:
            raise HTTPException(422, f"Missing: {', '.join(missing)}")
        obj = model(**coerce(model, data, fields))
        db.add(obj)
        db.flush()
        audit(db, user, "create", name, obj.id)
        db.commit()
        return obj.to_dict()

    @r.put("/{obj_id}")
    def update(obj_id: int, data: dict = Body(...), db: Session = Depends(get_db), user=Depends(require(*write_roles))):
        obj = apply(get_or_404(db, model, obj_id), data, fields)
        audit(db, user, "update", name, obj_id, {k: str(v) for k, v in data.items()})
        db.commit()
        return obj.to_dict()

    @r.delete("/{obj_id}")
    def delete(obj_id: int, db: Session = Depends(get_db), user=Depends(require(*write_roles))):
        obj = get_or_404(db, model, obj_id)
        db.delete(obj)
        audit(db, user, "delete", name, obj_id)
        db.commit()
        return {"ok": True}

    return r
