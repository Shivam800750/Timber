import hashlib
import secrets
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..deps import current_user
from ..models import PasswordReset, User
from ..schemas import ForgotIn, LoginIn, RegisterIn, ResetIn, UserOut
from ..security import create_token, hash_password, verify_password
from ..services import audit, google_oauth, notify, ratelimit

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _set_cookie(resp: Response, user: User):
    resp.set_cookie("access_token", create_token(user.id, user.role, user.session_epoch or 0), httponly=True, samesite="lax",
                    secure=settings.cookie_secure, max_age=settings.token_minutes * 60, path="/")


@router.post("/register", response_model=UserOut, status_code=201)
def register(body: RegisterIn, resp: Response, db: Session = Depends(get_db)):
    email = body.email
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "An account with this email already exists")
    user = User(email=email, full_name=body.full_name.strip(), password_hash=hash_password(body.password), role="customer")
    db.add(user)
    db.commit()
    audit.record(db, user.id, "register")
    _set_cookie(resp, user)
    return user


@router.post("/login", response_model=UserOut)
def login(body: LoginIn, request: Request, resp: Response, db: Session = Depends(get_db)):
    email = body.email
    ip = request.client.host if request.client else "unknown"
    if not ratelimit.allow(f"login:{ip}:{email}", limit=5):
        raise HTTPException(429, "Too many attempts. Please wait a minute and try again")
    user = db.scalar(select(User).where(User.email == email))
    if user and not user.is_active:
        audit.record(db, user.id, "login_suspended")
        raise HTTPException(403, "This account has been suspended. Please contact support.")
    if not verify_password(body.password, user.password_hash if user else None):
        audit.record(db, user.id if user else None, "login_failed")
        raise HTTPException(401, "Email or password is incorrect")
    audit.record(db, user.id, "login")
    _set_cookie(resp, user)
    return user


@router.get("/providers")
def providers():
    """Which sign-in methods this deployment offers, so the UI only shows buttons that work."""
    return {"password": True, "google": settings.google_enabled,
            "email": notify.customer_mode() != "off"}  # can this site send a password-reset link at all?


@router.get("/google/start")
def google_start(resp: Response):
    if not settings.google_enabled:
        raise HTTPException(404, "Google sign-in is not configured on this server")
    state = google_oauth.new_state()
    r = RedirectResponse(google_oauth.auth_url(state), status_code=307)
    # Short-lived, httpOnly: proves the callback belongs to a request this browser started (CSRF defence).
    r.set_cookie(google_oauth.STATE_COOKIE, state, httponly=True, samesite="lax",
                 secure=settings.cookie_secure, max_age=600, path="/")
    return r


@router.get("/google/callback")
def google_callback(request: Request, db: Session = Depends(get_db), code: str = "", state: str = "", error: str = ""):
    def back(reason: str):
        r = RedirectResponse(f"{settings.frontend_url}/login?error={reason}", status_code=307)
        r.delete_cookie(google_oauth.STATE_COOKIE, path="/")
        return r

    if not settings.google_enabled:
        raise HTTPException(404, "Google sign-in is not configured on this server")
    if error or not code:
        return back("cancelled")
    expected = request.cookies.get(google_oauth.STATE_COOKIE)
    if not expected or not state or not secrets.compare_digest(state, expected):
        audit.record(db, None, "google_state_mismatch")
        return back("state")
    try:
        info = google_oauth.exchange(code)
    except httpx.HTTPError:
        return back("google_unavailable")

    sub, email = info.get("sub"), (info.get("email") or "").lower()
    if not sub or not email or info.get("email_verified") not in (True, "true"):
        # An unverified address must never take over an existing account.
        return back("unverified")

    user = db.scalar(select(User).where(User.google_sub == sub))
    if user and not user.is_active:
        return back("suspended")
    if not user:
        user = db.scalar(select(User).where(User.email == email))
        if user:
            user.google_sub = sub  # link Google to the existing password account
        else:
            user = User(email=email, full_name=(info.get("name") or email.split("@")[0])[:100],
                        password_hash=None, google_sub=sub, role="customer")
            db.add(user)
        db.commit()
    audit.record(db, user.id, "login_google")
    r = RedirectResponse(settings.frontend_url + "/", status_code=307)
    _set_cookie(r, user)
    r.delete_cookie(google_oauth.STATE_COOKIE, path="/")
    return r


RESET_MINUTES = 30
GENERIC = {"ok": True, "message": "If an account exists for that email, we’ve sent a link to reset the password. "
                                  "It works for 30 minutes."}


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@router.post("/forgot")
def forgot(body: ForgotIn, request: Request, background: BackgroundTasks, db: Session = Depends(get_db)):
    """Always gives the same answer, so this can't be used to find out who has an account."""
    ip = request.client.host if request.client else "unknown"
    if not ratelimit.allow(f"forgot:{ip}:{body.email}", limit=3, window=900):
        raise HTTPException(429, "Too many reset requests. Please wait 15 minutes and try again.")
    user = db.scalar(select(User).where(User.email == body.email))
    if not user or not user.is_active:
        audit.record(db, None, "password_reset_requested", {"known_account": False})
        return GENERIC
    if not user.password_hash:  # signs in with Google only
        background.add_task(notify.google_account_reminder, user.id)
        audit.record(db, user.id, "password_reset_requested", {"google_only": True})
        return GENERIC
    token = secrets.token_urlsafe(32)
    db.add(PasswordReset(user_id=user.id, token_hash=_hash(token),
                         expires_at=datetime.now(timezone.utc) + timedelta(minutes=RESET_MINUTES)))
    db.commit()
    audit.record(db, user.id, "password_reset_requested", {})
    background.add_task(notify.password_reset_link, user.id, token)
    return GENERIC


@router.post("/reset")
def reset(body: ResetIn, background: BackgroundTasks, db: Session = Depends(get_db)):
    row = db.scalar(select(PasswordReset).where(PasswordReset.token_hash == _hash(body.token)))
    now = datetime.now(timezone.utc)
    expires = row.expires_at if row and row.expires_at.tzinfo else (row.expires_at.replace(tzinfo=timezone.utc) if row else None)
    user = db.get(User, row.user_id) if row else None
    if not row or row.used_at or expires < now or not user or not user.is_active:
        raise HTTPException(400, "This reset link is invalid or has expired. Please ask for a new one.")
    user.password_hash = hash_password(body.password)
    user.session_epoch = (user.session_epoch or 0) + 1  # signs out every existing session
    for other in db.scalars(select(PasswordReset).where(PasswordReset.user_id == user.id,
                                                        PasswordReset.used_at.is_(None))).all():
        other.used_at = now  # one reset spends every outstanding link
    db.commit()
    audit.record(db, user.id, "password_reset", {})
    background.add_task(notify.password_changed, user.id)
    return {"ok": True}


@router.post("/logout", status_code=204)
def logout(resp: Response):
    resp.delete_cookie("access_token", path="/")


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return user
