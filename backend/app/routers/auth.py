from fastapi import APIRouter, Body, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..security import ROLES, audit, create_token, current_user, hash_password, require, verify_password
from ..services.common import get_or_404

router = APIRouter(prefix="/auth", tags=["auth"])
users = APIRouter(prefix="/users", tags=["users"])


_failures: dict[str, list[float]] = {}
MAX_FAILURES, WINDOW = 5, 15 * 60


@router.post("/login")
def login(request: Request, data: dict = Body(...), db: Session = Depends(get_db)):
    import time

    from ..config import settings
    email = (data.get("email") or "").lower().strip()
    key = f"{request.client.host if request.client else '-'}|{email}"
    recent = [t for t in _failures.get(key, []) if t > time.time() - WINDOW]
    if len(recent) >= MAX_FAILURES:  # slow down password guessing
        raise HTTPException(429, "Too many failed sign-ins. Try again in 15 minutes.")
    user = db.query(User).filter(User.email == email).first()
    if not user or not user.active or not verify_password(data.get("password") or "", user.password_hash):
        _failures[key] = recent + [time.time()]
        raise HTTPException(401, "Invalid email or password")
    if settings.sso_only and user.role != "admin":
        raise HTTPException(403, f"Use 'Sign in with {settings.sso_label}'. Password sign-in is reserved for admins.")
    _failures.pop(key, None)
    audit(db, user, "login", "User", user.id)
    db.commit()
    return {"token": create_token(user), "user": user.to_dict()}


@router.get("/me")
def me(user: User = Depends(current_user)):
    return user.to_dict()


@router.put("/me")
def update_me(data: dict = Body(...), db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Users can set their own phone (the dialer rings it first) and change their password."""
    if "phone" in data:
        user.phone = (data.get("phone") or "").strip() or None
    if data.get("new_password"):
        if not verify_password(data.get("current_password") or "", user.password_hash):
            raise HTTPException(400, "Current password is incorrect")
        if len(data["new_password"]) < 8:
            raise HTTPException(422, "New password must be at least 8 characters")
        user.password_hash = hash_password(data["new_password"])
    db.commit()
    return user.to_dict()


@users.get("")
def list_users(db: Session = Depends(get_db), user=Depends(current_user)):
    return [u.to_dict() for u in db.query(User).order_by(User.name)]


@users.post("")
def create_user(data: dict = Body(...), db: Session = Depends(get_db), admin=Depends(require("admin"))):
    if data.get("role") not in ROLES:
        raise HTTPException(422, f"role must be one of {ROLES}")
    if not data.get("email") or not data.get("password") or not data.get("name"):
        raise HTTPException(422, "name, email and password are required")
    if db.query(User).filter(User.email == data["email"].lower()).first():
        raise HTTPException(409, "Email already exists")
    u = User(email=data["email"].lower(), name=data["name"], role=data["role"], title=data.get("title"), phone=data.get("phone"),
             password_hash=hash_password(data["password"]))
    db.add(u)
    db.flush()
    audit(db, admin, "create", "User", u.id)
    db.commit()
    return u.to_dict()


@users.put("/{user_id}")
def update_user(user_id: int, data: dict = Body(...), db: Session = Depends(get_db), admin=Depends(require("admin"))):
    u = get_or_404(db, User, user_id)
    for f in ("name", "role", "title", "active", "phone"):
        if f in data:
            setattr(u, f, data[f])
    if data.get("password"):
        u.password_hash = hash_password(data["password"])
    audit(db, admin, "update", "User", u.id)
    db.commit()
    return u.to_dict()
