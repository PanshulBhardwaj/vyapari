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
import jwt
from fastapi import Body

from app.models import AuthToken, Membership, RefreshSession, Role, User
from app.schemas import (
    ChangePasswordIn, DeleteAccountIn, ForgotIn, LoginIn, MfaChallenge, MfaCodeIn, MfaDisableIn, MfaVerifyIn, ProfileIn, RegisterIn,
    ResetIn, SessionOut, TokenOut, UserOut, VerifyIn,
)
from app.security import (
    create_access_token, decode_token, dummy_verify, hash_password, hash_token, new_opaque_token, rate_limiter, verify_password,
)
from app.services import mfa
from app.services.email import link, send_email

MFA_TOKEN_SECONDS = 300
MFA_MAX_FAILURES = 5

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
    _send_verification(email, user.name, token)
    return user


def _send_verification(email: str, name: str, token: str) -> None:
    send_email(email, "Verify your VyaparAI email",
               [f"Hi {name},", "Confirm this is your email address to finish setting up VyaparAI. The link works for 24 hours."],
               ("Verify email", link(f"/verify-email?token={token}")))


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
    _send_verification(user.email, user.name, token)
    return {"ok": True}


@router.post("/login", response_model=TokenOut | MfaChallenge)
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    s = get_settings()
    email = body.email.lower()
    _limit(request, "login", email)
    user = db.scalar(select(User).where(User.email == email))
    if not user or user.deleted_at:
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
    if user.mfa_enabled:
        # Password was right; the session is issued only after the second factor.
        audit(db, "auth.mfa_challenge", user_id=user.id, ip=client_ip(request))
        db.commit()
        return MfaChallenge(mfa_token=_mfa_token(user), expires_in=MFA_TOKEN_SECONDS)
    out = _issue_tokens(db, user, request, response)
    audit(db, "auth.login", user_id=user.id, ip=client_ip(request))
    db.commit()
    return out


def _mfa_token(user: User) -> str:
    from app.config import get_settings as _gs

    s = _gs()
    now = _now()
    return jwt.encode({"sub": str(user.id), "typ": "mfa", "iat": now, "exp": now + timedelta(seconds=MFA_TOKEN_SECONDS),
                       "pwh": hash_token(user.password_hash)[:16]}, s.jwt_secret, algorithm=s.jwt_algorithm)


def _check_second_factor(db: Session, user: User, code: str) -> str | None:
    """Return 'totp' or 'recovery' when the code is valid, else None. Updates replay and lockout state."""
    if user.mfa_locked_until and user.mfa_locked_until > _now():
        raise HTTPException(status.HTTP_423_LOCKED, "Too many wrong codes. Two-factor sign-in is locked for 15 minutes.")
    secret = mfa.decrypt(user.mfa_secret_enc or "")
    kind = None
    if secret and any(ch.isdigit() for ch in code) and len("".join(c for c in code if c.isdigit())) == mfa.DIGITS and "-" not in code:
        counter = mfa.verify(secret, code, user.mfa_last_counter)
        if counter is not None:
            user.mfa_last_counter = counter
            kind = "totp"
    if kind is None:
        h = mfa.hash_recovery(code)
        hashes = list(user.mfa_recovery_hashes or [])
        if h in hashes:
            hashes.remove(h)  # single use
            user.mfa_recovery_hashes = hashes
            kind = "recovery"
    if kind is None:
        user.mfa_failed_count = (user.mfa_failed_count or 0) + 1
        if user.mfa_failed_count >= MFA_MAX_FAILURES:
            user.mfa_locked_until = _now() + timedelta(minutes=15)
            user.mfa_failed_count = 0
            audit(db, "auth.mfa_lockout", user_id=user.id)
        return None
    user.mfa_failed_count = 0
    user.mfa_locked_until = None
    return kind


@router.post("/mfa/verify", response_model=TokenOut)
def mfa_verify(body: MfaVerifyIn, request: Request, response: Response, db: Session = Depends(get_db)):
    _limit(request, "mfa")
    try:
        data = decode_token(body.mfa_token, "mfa")
        user = db.get(User, uuid.UUID(data["sub"]))
    except (jwt.PyJWTError, ValueError, KeyError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign-in expired. Enter your password again.")
    # A password change after the challenge was issued invalidates it.
    if not user or not user.mfa_enabled or data.get("pwh") != hash_token(user.password_hash)[:16]:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign-in expired. Enter your password again.")
    kind = _check_second_factor(db, user, body.code)
    if kind is None:
        audit(db, "auth.mfa_failed", user_id=user.id, ip=client_ip(request))
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "That code is not valid. Check your authenticator app and try again.")
    out = _issue_tokens(db, user, request, response)
    audit(db, "auth.login", user_id=user.id, ip=client_ip(request), details={"second_factor": kind})
    db.commit()
    if kind == "recovery":
        left = len(user.mfa_recovery_hashes or [])
        send_email(user.email, "A recovery code was used on your VyaparAI account",
                   [f"Hi {user.name},", f"Someone signed in with one of your recovery codes. {left} code(s) are left.",
                    "If this was not you, change your password and generate new recovery codes."])
    return out


@router.post("/mfa/setup")
def mfa_setup(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.mfa_enabled:
        raise HTTPException(409, "Two-factor sign-in is already on")
    secret = mfa.new_secret()
    user.mfa_pending_secret_enc = mfa.encrypt(secret)
    db.add(user)
    db.commit()
    return {"secret": secret, "otpauth_uri": mfa.otpauth_uri(secret, user.email)}


@router.post("/mfa/enable")
def mfa_enable(body: MfaCodeIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _limit(request, "mfa-enable", str(user.id))
    secret = mfa.decrypt(user.mfa_pending_secret_enc or "")
    if not secret:
        raise HTTPException(400, "Start setup again")
    counter = mfa.verify(secret, body.code, None)
    if counter is None:
        raise HTTPException(400, "That code is not valid. Check the time on your phone and try the newest code.")
    codes = mfa.new_recovery_codes()
    user.mfa_secret_enc, user.mfa_pending_secret_enc = user.mfa_pending_secret_enc, None
    user.mfa_enabled, user.mfa_last_counter = True, counter
    user.mfa_recovery_hashes = [mfa.hash_recovery(c) for c in codes]
    user.mfa_failed_count, user.mfa_locked_until = 0, None
    db.add(user)
    audit(db, "auth.mfa_enabled", user_id=user.id, ip=client_ip(request))
    db.commit()
    send_email(user.email, "Two-factor sign-in is on", [f"Hi {user.name},", "Two-factor sign-in was turned on for your VyaparAI account.",
                                                        "If this was not you, contact your organisation owner immediately."])
    return {"enabled": True, "recovery_codes": codes}


@router.post("/mfa/recovery-codes")
def mfa_new_recovery_codes(body: MfaCodeIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _limit(request, "mfa-codes", str(user.id))
    if not user.mfa_enabled:
        raise HTTPException(400, "Two-factor sign-in is off")
    if _check_second_factor(db, user, body.code) != "totp":
        db.commit()
        raise HTTPException(400, "Enter a current code from your authenticator app")
    codes = mfa.new_recovery_codes()
    user.mfa_recovery_hashes = [mfa.hash_recovery(c) for c in codes]
    audit(db, "auth.mfa_recovery_regenerated", user_id=user.id, ip=client_ip(request))
    db.commit()
    return {"recovery_codes": codes}


@router.post("/mfa/disable")
def mfa_disable(body: MfaDisableIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _limit(request, "mfa-disable", str(user.id))
    if not user.mfa_enabled:
        return {"enabled": False}
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(400, "Password is incorrect")
    if _check_second_factor(db, user, body.code) is None:
        db.commit()
        raise HTTPException(400, "That code is not valid")
    user.mfa_enabled, user.mfa_secret_enc, user.mfa_recovery_hashes, user.mfa_last_counter = False, None, None, None
    audit(db, "auth.mfa_disabled", user_id=user.id, ip=client_ip(request))
    db.commit()
    send_email(user.email, "Two-factor sign-in was turned off", [f"Hi {user.name},", "Two-factor sign-in was turned off for your VyaparAI account.",
                                                                 "If this was not you, change your password now and turn it back on."])
    return {"enabled": False}


@router.delete("/me")
def delete_account(request: Request, body: DeleteAccountIn = Body(...), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Erase the user's personal data. Rows other people rely on (invoices they uploaded, audit history)
    keep a reference to an anonymous 'Deleted user' instead of being destroyed."""
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(400, "Password is incorrect")
    owned = db.scalars(select(Membership).where(Membership.user_id == user.id, Membership.role.in_([Role.org_owner, Role.ca_admin]),
                                                Membership.status == "active")).all()
    for m in owned:
        others = db.scalar(select(Membership).where(Membership.organization_id == m.organization_id, Membership.user_id != user.id,
                                                    Membership.role.in_([Role.org_owner, Role.ca_admin]), Membership.status == "active"))
        if not others:
            raise HTTPException(409, f"You are the only owner of “{m.organization.name}”. Delete that organisation or make someone else its owner first.")
    db.query(Membership).filter(Membership.user_id == user.id).delete()
    db.execute(update(RefreshSession).where(RefreshSession.user_id == user.id, RefreshSession.revoked_at.is_(None)).values(revoked_at=_now()))
    db.query(AuthToken).filter(AuthToken.user_id == user.id).delete()
    audit(db, "user.deleted", user_id=user.id, ip=client_ip(request))
    user.name, user.email = "Deleted user", f"deleted-{user.id}@deleted.invalid"
    user.password_hash = hash_password(new_opaque_token())
    user.mfa_enabled, user.mfa_secret_enc, user.mfa_pending_secret_enc, user.mfa_recovery_hashes = False, None, None, None
    user.email_verified, user.deleted_at = False, _now()
    db.commit()
    return {"deleted": True}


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
        send_email(user.email, "Reset your VyaparAI password",
                   [f"Hi {user.name},", "Someone asked to reset your VyaparAI password. The link works once, for 30 minutes.",
                    "If it was not you, ignore this email; your password stays the same."],
                   ("Choose a new password", link(f"/reset-password?token={token}")))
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
