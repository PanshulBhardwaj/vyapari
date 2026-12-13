"""Authentication: registration, login with lockout, refresh rotation, logout,
email verification, password reset, sessions."""
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.deps import audit, client_ip, get_current_user
from app.models import AuthToken, RefreshSession, User
from app.schemas import (
    ChangePasswordIn, ForgotIn, LoginIn, ProfileIn, RegisterIn, ResetIn, SessionOut, TokenOut, UserOut, VerifyIn,
)
from app.security import (
    create_access_token, dummy_verify, hash_password, hash_token, new_opaque_token, rate_limiter, verify_password,
)
from app.services.email import send_email

router = APIRouter(prefix="/auth", tags=["auth"])
REFRESH_COOKIE = "vy_refresh"
GENERIC_LOGIN_ERROR = "Invalid email or password"


def _now():
    return datetime.now(timezone.utc)


def _limit(request: Request, bucket: str, extra: str = ""):
    s = get_settings()
    if not rate_limiter.hit(f"{bucket}:{client_ip(request)}:{extra}", s.rate_limit_auth_per_minute):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Please wait a minute and try again.")


def _issue_tokens(db: Session, user: User, request: Request, response: Response) -> TokenOut:
    s = get_settings()
    raw = new_opaque_token()
    db.add(RefreshSession(user_id=user.id, token_hash=hash_token(raw), user_agent=(request.headers.get("user-agent") or "")[:300],
                          ip_address=client_ip(request), expires_at=_now() + timedelta(days=s.refresh_token_days)))
    response.set_cookie(REFRESH_COOKIE, raw, httponly=True, secure=s.cookie_secure, samesite="strict",
                        max_age=s.refresh_token_days * 86400, path=f"{s.api_prefix}/auth")
    return TokenOut(access_token=create_access_token(user.id), expires_in=s.access_token_minutes * 60)


def _create_auth_token(db: Session, user: User, purpose: str, minutes: int) -> str:
    raw = new_opaque_token()
    db.add(AuthToken(user_id=user.id, purpose=purpose, token_hash=hash_token(raw), expires_at=_now() + timedelta(minutes=minutes)))
    return raw


def _consume_auth_token(db: Session, raw: str, purpose: str) -> User:
    tok = db.scalar(select(AuthToken).where(AuthToken.token_hash == hash_token(raw), AuthToken.purpose == purpose))
    if not tok or tok.used_at or tok.expires_at < _now():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This link is invalid or has expired")
    tok.used_at = _now()
    return db.get(User, tok.user_id)


@router.post("/register", response_model=UserOut, status_code=201)
def register(body: RegisterIn, request: Request, db: Session = Depends(get_db)):
    _limit(request, "register")
    email = body.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")
    # Privilege fields are never read from the request (schema forbids extra fields).
    user = User(name=body.name, email=email, password_hash=hash_password(body.password), is_platform_admin=False)
    db.add(user)
    db.flush()
    token = _create_auth_token(db, user, "verify_email", 60 * 24)
    audit(db, "user.register", user_id=user.id, entity_type="user", entity_id=user.id, ip=client_ip(request))
    db.commit()
    send_email(email, "Verify your VyaparAI email", f"Open /verify-email?token={token} to verify your account.")
    return user


@router.post("/verify-email")
def verify_email(body: VerifyIn, request: Request, db: Session = Depends(get_db)):
    _limit(request, "verify")
    user = _consume_auth_token(db, body.token, "verify_email")
    user.email_verified = True
    audit(db, "user.verify_email", user_id=user.id, entity_type="user", entity_id=user.id, ip=client_ip(request))
    db.commit()
    return {"ok": True}


@router.post("/resend-verification")
def resend_verification(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _limit(request, "resend", str(user.id))
    if user.email_verified:
        return {"ok": True}
    token = _create_auth_token(db, user, "verify_email", 60 * 24)
    db.commit()
    send_email(user.email, "Verify your VyaparAI email", f"Open /verify-email?token={token} to verify your account.")
    return {"ok": True}


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    s = get_settings()
    email = body.email.lower()
    _limit(request, "login", email)
    user = db.scalar(select(User).where(User.email == email))
    if not user:
        dummy_verify()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, GENERIC_LOGIN_ERROR)
    if user.locked_until and user.locked_until > _now():
        audit(db, "auth.login_blocked_locked", user_id=user.id, ip=client_ip(request))
        db.commit()
        raise HTTPException(status.HTTP_423_LOCKED, "Account temporarily locked after repeated failed attempts. Try again later or reset your password.")
    if not verify_password(body.password, user.password_hash):
        user.failed_login_count += 1
        if user.failed_login_count >= s.max_failed_logins:
            user.locked_until = _now() + timedelta(minutes=s.lockout_minutes)
            user.failed_login_count = 0
            audit(db, "auth.lockout", user_id=user.id, ip=client_ip(request))
        audit(db, "auth.login_failed", user_id=user.id, ip=client_ip(request))
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, GENERIC_LOGIN_ERROR)
    if s.require_email_verification and not user.email_verified:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Please verify your email before signing in")
    user.failed_login_count = 0
    user.locked_until = None
    out = _issue_tokens(db, user, request, response)
    audit(db, "auth.login", user_id=user.id, ip=client_ip(request))
    db.commit()
    return out


@router.post("/refresh", response_model=TokenOut)
def refresh(request: Request, response: Response, db: Session = Depends(get_db), vy_refresh: str | None = Cookie(default=None)):
    _limit(request, "refresh")
    if not vy_refresh:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "No session")
    sess = db.scalar(select(RefreshSession).where(RefreshSession.token_hash == hash_token(vy_refresh)))
    if not sess or sess.expires_at < _now():
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired")
    if sess.revoked_at:
        # Reuse of a rotated token suggests theft: revoke every session for this user.
        db.execute(update(RefreshSession).where(RefreshSession.user_id == sess.user_id, RefreshSession.revoked_at.is_(None)).values(revoked_at=_now()))
        audit(db, "auth.refresh_reuse_detected", user_id=sess.user_id, ip=client_ip(request))
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired")
    sess.revoked_at = _now()
    user = db.get(User, sess.user_id)
    out = _issue_tokens(db, user, request, response)
    db.commit()
    return out


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db), vy_refresh: str | None = Cookie(default=None)):
    if vy_refresh:
        sess = db.scalar(select(RefreshSession).where(RefreshSession.token_hash == hash_token(vy_refresh)))
        if sess and not sess.revoked_at:
            sess.revoked_at = _now()
            audit(db, "auth.logout", user_id=sess.user_id, ip=client_ip(request))
            db.commit()
    response.delete_cookie(REFRESH_COOKIE, path=f"{get_settings().api_prefix}/auth")
    return {"ok": True}


@router.post("/forgot-password")
def forgot_password(body: ForgotIn, request: Request, db: Session = Depends(get_db)):
    _limit(request, "forgot", body.email.lower())
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if user:
        token = _create_auth_token(db, user, "reset_password", get_settings().reset_token_minutes)
        audit(db, "auth.password_reset_requested", user_id=user.id, ip=client_ip(request))
        db.commit()
        send_email(user.email, "Reset your VyaparAI password", f"Open /reset-password?token={token} within 30 minutes.")
    # Identical response either way, so the endpoint cannot be used to discover accounts.
    return {"ok": True, "message": "If that email is registered, a reset link has been sent."}


@router.post("/reset-password")
def reset_password(body: ResetIn, request: Request, db: Session = Depends(get_db)):
    _limit(request, "reset")
    user = _consume_auth_token(db, body.token, "reset_password")
    user.password_hash = hash_password(body.new_password)
    user.failed_login_count = 0
    user.locked_until = None
    db.execute(update(RefreshSession).where(RefreshSession.user_id == user.id, RefreshSession.revoked_at.is_(None)).values(revoked_at=_now()))
    audit(db, "auth.password_reset", user_id=user.id, ip=client_ip(request))
    db.commit()
    return {"ok": True}


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user


@router.patch("/me", response_model=UserOut)
def update_me(body: ProfileIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if body.name is not None:
        user.name = body.name
    if body.preferred_language is not None:
        user.preferred_language = body.preferred_language
    db.add(user)
    audit(db, "user.profile_update", user_id=user.id, ip=client_ip(request))
    db.commit()
    return user


@router.post("/change-password")
def change_password(body: ChangePasswordIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _limit(request, "changepw", str(user.id))
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is incorrect")
    user.password_hash = hash_password(body.new_password)
    db.add(user)
    audit(db, "auth.password_change", user_id=user.id, ip=client_ip(request))
    db.commit()
    return {"ok": True}


# Mounted under /api/security in main.py
security_router = APIRouter(prefix="/security", tags=["security"])


@security_router.get("/sessions", response_model=list[SessionOut])
def list_sessions(user: User = Depends(get_current_user), db: Session = Depends(get_db), vy_refresh: str | None = Cookie(default=None)):
    current = hash_token(vy_refresh) if vy_refresh else None
    rows = db.scalars(select(RefreshSession).where(RefreshSession.user_id == user.id, RefreshSession.revoked_at.is_(None),
                                                   RefreshSession.expires_at > _now()).order_by(RefreshSession.created_at.desc())).all()
    return [SessionOut.model_validate(r).model_copy(update={"current": r.token_hash == current}) for r in rows]


@security_router.delete("/sessions/{session_id}")
def revoke_session(session_id: uuid.UUID, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    sess = db.scalar(select(RefreshSession).where(RefreshSession.id == session_id, RefreshSession.user_id == user.id))
    if not sess:
        raise HTTPException(404, "Session not found")
    sess.revoked_at = _now()
    audit(db, "auth.session_revoked", user_id=user.id, entity_type="session", entity_id=session_id, ip=client_ip(request))
    db.commit()
    return {"ok": True}
