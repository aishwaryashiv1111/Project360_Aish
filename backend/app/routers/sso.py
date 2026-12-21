"""Single sign-on with OpenID Connect (Microsoft Entra ID, Google Workspace, Okta...). Authorization-code flow;
the ID token is verified against the provider's published keys, issuer, audience and nonce. Users must already
exist in Project 360 (an admin adds them with a role), so SSO never grants access on its own."""
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..models import User
from ..security import audit, create_token

router = APIRouter(prefix="/auth/sso", tags=["auth"])
_cache: dict = {}


def enabled() -> bool:
    return bool(settings.oidc_discovery_url and settings.oidc_client_id and settings.oidc_client_secret)


def discovery() -> dict:
    if "disc" not in _cache:
        r = httpx.get(settings.oidc_discovery_url, timeout=10)
        r.raise_for_status()
        _cache["disc"] = r.json()
    return _cache["disc"]


def redirect_uri(request: Request) -> str:
    base = settings.public_base_url or str(request.base_url).rstrip("/")
    return f"{base}/api/auth/sso/callback"


def make_state(nonce: str) -> str:
    exp = datetime.now(timezone.utc) + timedelta(minutes=10)
    return jwt.encode({"nonce": nonce, "exp": exp, "typ": "sso-state"}, settings.jwt_secret, algorithm="HS256")


def read_state(state: str) -> dict:
    try:
        data = jwt.decode(state, settings.jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(400, "Sign-in expired or was tampered with; please try again") from None
    if data.get("typ") != "sso-state":
        raise HTTPException(400, "Invalid sign-in state")
    return data


def email_allowed(email: str) -> bool:
    return not settings.sso_allowed_domains or email.split("@")[-1].lower() in settings.sso_allowed_domains


@router.get("/config")
def config():
    return {"enabled": enabled(), "label": settings.sso_label, "sso_only": settings.sso_only}


@router.get("/login")
def login(request: Request):
    if not enabled():
        raise HTTPException(404, "Single sign-on is not configured")
    nonce = secrets.token_urlsafe(16)
    q = {"client_id": settings.oidc_client_id, "response_type": "code", "scope": "openid email profile",
         "redirect_uri": redirect_uri(request), "state": make_state(nonce), "nonce": nonce, "prompt": "select_account"}
    return RedirectResponse(f"{discovery()['authorization_endpoint']}?{urlencode(q)}")


@router.get("/callback")
def callback(request: Request, code: str = "", state: str = "", error: str = "", db: Session = Depends(get_db)):
    if error:
        return RedirectResponse(f"/login#sso_error={error}")
    st = read_state(state)
    d = discovery()
    tok = httpx.post(d["token_endpoint"], timeout=15, data={
        "grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri(request),
        "client_id": settings.oidc_client_id, "client_secret": settings.oidc_client_secret}).json()
    if "id_token" not in tok:
        return RedirectResponse("/login#sso_error=token_exchange_failed")
    key = jwt.PyJWKClient(d["jwks_uri"]).get_signing_key_from_jwt(tok["id_token"])
    try:
        claims = jwt.decode(tok["id_token"], key.key, algorithms=["RS256"], audience=settings.oidc_client_id, issuer=d["issuer"])
    except jwt.PyJWTError:
        return RedirectResponse("/login#sso_error=invalid_id_token")
    if claims.get("nonce") != st["nonce"]:
        return RedirectResponse("/login#sso_error=nonce_mismatch")
    email = (claims.get("email") or claims.get("preferred_username") or "").lower()
    if not email or not email_allowed(email):
        return RedirectResponse("/login#sso_error=domain_not_allowed")
    user = db.query(User).filter(User.email == email).first()
    if not user or not user.active:
        return RedirectResponse("/login#sso_error=no_project360_account")
    audit(db, user, "sso_login", "User", user.id, {"provider": settings.sso_label})
    db.commit()
    return RedirectResponse(f"/login#sso_token={create_token(user)}")
