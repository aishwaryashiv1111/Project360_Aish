from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import AuditLog, User

bearer = HTTPBearer(auto_error=False)
ROLES = ["admin", "sales", "pmo", "finance", "management"]


def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()


def verify_password(pw: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(pw.encode(), hashed.encode())
    except ValueError:
        return False


def create_token(user: User) -> str:
    exp = datetime.now(timezone.utc) + timedelta(hours=settings.jwt_hours)
    return jwt.encode({"sub": str(user.id), "role": user.role, "exp": exp}, settings.jwt_secret, algorithm="HS256")


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)) -> User:
    if not creds:
        raise HTTPException(401, "Not authenticated")
    try:
        data = jwt.decode(creds.credentials, settings.jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid or expired token") from None
    user = db.get(User, int(data["sub"]))
    if not user or not user.active:
        raise HTTPException(401, "User disabled")
    return user


COST_ROLES = ("finance", "management", "pmo")  # who may see day costs, cost totals and margin (admin always)
COST_FIELDS = ("cost_rate_day", "cost_currency")


def has_role(user: User, *roles: str) -> bool:
    """The one place a role is compared; routes still enforce access with require(...)."""
    return user is not None and user.role in roles


def can_see_cost(user: User) -> bool:
    return has_role(user, "admin", *COST_ROLES)


def strip_cost(row: dict, user: User) -> dict:
    """Remove day-cost fields from a row for users who may not see costs."""
    return row if can_see_cost(user) else {k: v for k, v in row.items() if k not in COST_FIELDS}


def require(*roles: str):
    """Dependency: user must have one of the roles (admin always passes)."""

    def dep(user: User = Depends(current_user)) -> User:
        if user.role != "admin" and user.role not in roles:
            raise HTTPException(403, f"Requires role: {', '.join(roles)}")
        return user

    return dep


def audit(db: Session, user: User | None, action: str, entity: str, entity_id: int | None, detail: dict | None = None):
    db.add(AuditLog(user_id=user.id if user else None, action=action, entity=entity, entity_id=entity_id, detail=detail or {}))
