from datetime import datetime, timedelta, timezone
import secrets
import uuid
from typing import List, Optional

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Request, Response, status
from jose import JWTError
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import settings
from app.core.rate_limit import enforce_auth_rate_limit, get_client_ip
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    generate_opaque_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.db.session import get_db
from app.models.security import AuthActionToken, RefreshSession
from app.models.user import User, UserModule, UserPreference, UserProfile
from app.schemas.auth import (
    ActiveSessionOut,
    AuthSessionResponse,
    ForgotPasswordRequest,
    LogoutRequest,
    RefreshTokenRequest,
    ResetPasswordRequest,
    TokenResponse,
    UserAuthSummary,
    UserLoginRequest,
    UserRegisterRequest,
    VerifyEmailRequest,
)
from app.schemas.user import UserMeResponse
from app.services.audit_service import record_audit_event

router = APIRouter(prefix="/auth", tags=["Authentication"])

DEFAULT_CORE_MODULES = ["tasks", "goals", "habits", "calendar", "memory", "analytics"]
REFRESH_COOKIE_NAME = "lifesync_refresh_token"
CSRF_COOKIE_NAME = "lifesync_csrf_token"


def _set_auth_cookies(response: Response, refresh_token: str) -> None:
    max_age = settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite=settings.COOKIE_SAMESITE,
        max_age=max_age,
        path="/api/v1/auth",
    )
    csrf_token = secrets.token_urlsafe(24)
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf_token,
        httponly=False,
        secure=settings.COOKIE_SECURE,
        samesite=settings.COOKIE_SAMESITE,
        max_age=max_age,
        path="/",
    )


def _clear_auth_cookies(response: Response) -> None:
    response.delete_cookie(key=REFRESH_COOKIE_NAME, path="/api/v1/auth")
    response.delete_cookie(key=CSRF_COOKIE_NAME, path="/")


def _extract_device_metadata(request: Request) -> tuple[str, str]:
    ua = (request.headers.get("user-agent") or "unknown")[:300]
    ip = get_client_ip(request)[:64]
    return ua, ip


async def _issue_session_tokens(
    db: AsyncSession,
    user: User,
    request: Request,
    response: Response,
    family_id: Optional[uuid.UUID] = None,
) -> tuple[TokenResponse, RefreshSession]:
    now = datetime.now(timezone.utc)
    session_id = uuid.uuid4()
    fam_id = family_id or uuid.uuid4()
    refresh_jwt = create_refresh_token(subject=str(user.id), session_id=str(session_id))
    access_jwt = create_access_token(subject=str(user.id))
    ua, ip = _extract_device_metadata(request)

    session = RefreshSession(
        id=session_id,
        user_id=user.id,
        family_id=fam_id,
        token_hash=hash_token(refresh_jwt),
        device_name=ua[:120],
        user_agent=ua,
        ip_address=ip,
        expires_at=now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
        last_used_at=now,
    )
    db.add(session)
    _set_auth_cookies(response, refresh_jwt)

    return (
        TokenResponse(
            access_token=access_jwt,
            refresh_token=refresh_jwt,
            expires_in_minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES,
        ),
        session,
    )


@router.post("/register", response_model=AuthSessionResponse, status_code=status.HTTP_201_CREATED)
async def register_user(
    payload: UserRegisterRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    await enforce_auth_rate_limit(request, "register", payload.email)

    existing = await db.execute(select(User).where(User.email == payload.email.lower()))
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    user = User(
        email=payload.email.lower(),
        hashed_password=hash_password(payload.password),
        full_name=payload.full_name.strip(),
        is_active=True,
        is_email_verified=False,
        is_onboarded=False,
    )
    db.add(user)
    await db.flush()

    db.add(UserProfile(user_id=user.id))
    db.add(UserPreference(user_id=user.id))
    for mod_key in DEFAULT_CORE_MODULES:
        db.add(UserModule(user_id=user.id, module_key=mod_key, is_enabled=True))

    raw_verify_token = generate_opaque_token(32)
    db.add(
        AuthActionToken(
            user_id=user.id,
            purpose="verify_email",
            token_hash=hash_token(raw_verify_token),
            expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
        )
    )

    tokens, _ = await _issue_session_tokens(db, user, request, response)
    await record_audit_event(
        db,
        action="auth.register",
        resource_type="user",
        user_id=user.id,
        resource_id=str(user.id),
        ip_address=get_client_ip(request),
        details={"email": user.email},
    )

    await db.commit()
    await db.refresh(user)

    return AuthSessionResponse(
        user=UserAuthSummary.model_validate(user),
        tokens=tokens,
        verification_token_preview=raw_verify_token if not settings.is_production else None,
    )


@router.post("/verify-email")
async def verify_email(
    payload: VerifyEmailRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    await enforce_auth_rate_limit(request, "verify_email")
    now = datetime.now(timezone.utc)
    res = await db.execute(
        select(AuthActionToken).where(
            AuthActionToken.token_hash == hash_token(payload.token),
            AuthActionToken.purpose == "verify_email",
        )
    )
    action_tok = res.scalar_one_or_none()
    if not action_tok or action_tok.used_at is not None or action_tok.expires_at < now:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired verification token.")

    user_res = await db.execute(select(User).where(User.id == action_tok.user_id))
    user = user_res.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

    user.is_email_verified = True
    action_tok.used_at = now
    await record_audit_event(
        db,
        action="auth.verify_email",
        resource_type="user",
        user_id=user.id,
        resource_id=str(user.id),
        ip_address=get_client_ip(request),
    )
    await db.commit()
    return {"status": "verified", "is_email_verified": True}


@router.post("/resend-verification")
async def resend_verification(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await enforce_auth_rate_limit(request, "resend_verification", current_user.email)
    if current_user.is_email_verified:
        return {"status": "already_verified"}

    raw_token = generate_opaque_token(32)
    db.add(
        AuthActionToken(
            user_id=current_user.id,
            purpose="verify_email",
            token_hash=hash_token(raw_token),
            expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
        )
    )
    await db.commit()
    return {
        "status": "verification_issued",
        "verification_token_preview": raw_token if not settings.is_production else None,
    }


@router.post("/login", response_model=AuthSessionResponse)
async def login_user(
    payload: UserLoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    await enforce_auth_rate_limit(request, "login", payload.email)

    result = await db.execute(select(User).where(User.email == payload.email.lower()))
    user = result.scalar_one_or_none()

    if user is None or not verify_password(payload.password, user.hashed_password):
        await record_audit_event(
            db,
            action="auth.login_failed",
            resource_type="user",
            status="failed",
            ip_address=get_client_ip(request),
            details={"email": payload.email.lower()},
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password.",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is disabled.",
        )

    tokens, _ = await _issue_session_tokens(db, user, request, response)
    await record_audit_event(
        db,
        action="auth.login",
        resource_type="user",
        user_id=user.id,
        resource_id=str(user.id),
        ip_address=get_client_ip(request),
    )
    await db.commit()

    return AuthSessionResponse(
        user=UserAuthSummary.model_validate(user),
        tokens=tokens,
    )


@router.post("/refresh", response_model=TokenResponse)
async def refresh_tokens(
    request: Request,
    response: Response,
    payload: Optional[RefreshTokenRequest] = None,
    lifesync_refresh_token: Optional[str] = Cookie(default=None, alias=REFRESH_COOKIE_NAME),
    lifesync_csrf_token: Optional[str] = Cookie(default=None, alias=CSRF_COOKIE_NAME),
    x_csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
    db: AsyncSession = Depends(get_db),
):
    await enforce_auth_rate_limit(request, "refresh")

    # Use explicit body token if supplied, otherwise HttpOnly cookie
    using_cookie = False
    raw_refresh = payload.refresh_token if (payload and payload.refresh_token) else None
    if not raw_refresh and lifesync_refresh_token:
        raw_refresh = lifesync_refresh_token
        using_cookie = True

    if not raw_refresh:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing refresh token.")

    # CSRF check when relying on cookie authentication
    if using_cookie and lifesync_csrf_token:
        if not x_csrf_token or not secrets.compare_digest(x_csrf_token, lifesync_csrf_token):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF verification failed.")

    try:
        decoded = decode_token(raw_refresh)
        if decoded.get("type") != "refresh":
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token.")
        user_id = uuid.UUID(decoded["sub"])
    except (JWTError, KeyError, ValueError):
        _clear_auth_cookies(response)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired refresh token.")

    now = datetime.now(timezone.utc)
    tok_hash = hash_token(raw_refresh)
    sess_res = await db.execute(select(RefreshSession).where(RefreshSession.token_hash == tok_hash))
    session = sess_res.scalar_one_or_none()

    if session is None:
        _clear_auth_cookies(response)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh session not found or revoked.")

    # Token reuse detection: if a rotated/revoked token is replayed, revoke the entire token family!
    if session.revoked_at is not None:
        await db.execute(
            update(RefreshSession)
            .where(RefreshSession.family_id == session.family_id, RefreshSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        await record_audit_event(
            db,
            action="auth.refresh_reuse_detected",
            resource_type="refresh_session",
            user_id=session.user_id,
            resource_id=str(session.family_id),
            status="blocked",
            ip_address=get_client_ip(request),
        )
        await db.commit()
        _clear_auth_cookies(response)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token reuse detected. Session family revoked.")

    if session.expires_at < now:
        session.revoked_at = now
        await db.commit()
        _clear_auth_cookies(response)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh session expired.")

    result = await db.execute(select(User).where(User.id == user_id, User.is_active.is_(True)))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found.")

    # Rotate refresh session
    new_tokens, new_session = await _issue_session_tokens(db, user, request, response, family_id=session.family_id)
    session.revoked_at = now
    session.replaced_by_id = new_session.id
    await db.commit()

    return new_tokens


@router.post("/logout")
async def logout(
    request: Request,
    response: Response,
    payload: Optional[LogoutRequest] = None,
    lifesync_refresh_token: Optional[str] = Cookie(default=None, alias=REFRESH_COOKIE_NAME),
    db: AsyncSession = Depends(get_db),
):
    raw_refresh = (payload.refresh_token if payload and payload.refresh_token else None) or lifesync_refresh_token
    if raw_refresh:
        tok_hash = hash_token(raw_refresh)
        res = await db.execute(select(RefreshSession).where(RefreshSession.token_hash == tok_hash))
        session = res.scalar_one_or_none()
        if session and session.revoked_at is None:
            session.revoked_at = datetime.now(timezone.utc)
            await record_audit_event(
                db,
                action="auth.logout",
                resource_type="refresh_session",
                user_id=session.user_id,
                resource_id=str(session.id),
                ip_address=get_client_ip(request),
            )
            await db.commit()

    _clear_auth_cookies(response)
    return {"status": "logged_out"}


@router.post("/logout-all")
async def logout_all_sessions(
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    await db.execute(
        update(RefreshSession)
        .where(RefreshSession.user_id == current_user.id, RefreshSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await record_audit_event(
        db,
        action="auth.logout_all",
        resource_type="user",
        user_id=current_user.id,
        resource_id=str(current_user.id),
        ip_address=get_client_ip(request),
    )
    await db.commit()
    _clear_auth_cookies(response)
    return {"status": "all_sessions_revoked"}


@router.get("/sessions", response_model=List[ActiveSessionOut])
async def list_active_sessions(
    lifesync_refresh_token: Optional[str] = Cookie(default=None, alias=REFRESH_COOKIE_NAME),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    now = datetime.now(timezone.utc)
    current_hash = hash_token(lifesync_refresh_token) if lifesync_refresh_token else None
    res = await db.execute(
        select(RefreshSession)
        .where(
            RefreshSession.user_id == current_user.id,
            RefreshSession.revoked_at.is_(None),
            RefreshSession.expires_at > now,
        )
        .order_by(RefreshSession.last_used_at.desc())
    )
    sessions = res.scalars().all()
    return [
        ActiveSessionOut(
            id=s.id,
            device_name=s.device_name,
            ip_address=s.ip_address,
            created_at=s.created_at,
            last_used_at=s.last_used_at,
            expires_at=s.expires_at,
            is_current=bool(current_hash and s.token_hash == current_hash),
        )
        for s in sessions
    ]


@router.delete("/sessions/{session_id}")
async def revoke_session(
    session_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(RefreshSession).where(
            RefreshSession.id == session_id,
            RefreshSession.user_id == current_user.id,
        )
    )
    session = res.scalar_one_or_none()
    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found.")
    if session.revoked_at is None:
        session.revoked_at = datetime.now(timezone.utc)
        await db.commit()
    return {"status": "revoked", "session_id": str(session_id)}


@router.post("/forgot-password")
async def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    await enforce_auth_rate_limit(request, "forgot_password", payload.email)
    res = await db.execute(select(User).where(User.email == payload.email.lower(), User.is_active.is_(True)))
    user = res.scalar_one_or_none()

    reset_preview = None
    if user:
        raw_reset = generate_opaque_token(32)
        db.add(
            AuthActionToken(
                user_id=user.id,
                purpose="password_reset",
                token_hash=hash_token(raw_reset),
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
            )
        )
        await record_audit_event(
            db,
            action="auth.forgot_password_requested",
            resource_type="user",
            user_id=user.id,
            resource_id=str(user.id),
            ip_address=get_client_ip(request),
        )
        await db.commit()
        if not settings.is_production:
            reset_preview = raw_reset

    return {
        "status": "ok",
        "message": "If an account exists for that email, password reset instructions have been issued.",
        "reset_token_preview": reset_preview,
    }


@router.post("/reset-password")
async def reset_password(
    payload: ResetPasswordRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    await enforce_auth_rate_limit(request, "reset_password")
    now = datetime.now(timezone.utc)
    res = await db.execute(
        select(AuthActionToken).where(
            AuthActionToken.token_hash == hash_token(payload.token),
            AuthActionToken.purpose == "password_reset",
        )
    )
    action_tok = res.scalar_one_or_none()
    if not action_tok or action_tok.used_at is not None or action_tok.expires_at < now:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired password reset token.")

    user_res = await db.execute(select(User).where(User.id == action_tok.user_id))
    user = user_res.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

    user.hashed_password = hash_password(payload.new_password)
    action_tok.used_at = now
    # Revoke all existing sessions on password reset
    await db.execute(
        update(RefreshSession)
        .where(RefreshSession.user_id == user.id, RefreshSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await record_audit_event(
        db,
        action="auth.password_reset",
        resource_type="user",
        user_id=user.id,
        resource_id=str(user.id),
        ip_address=get_client_ip(request),
    )
    await db.commit()
    _clear_auth_cookies(response)
    return {"status": "password_reset_complete"}


@router.get("/me", response_model=UserMeResponse)
async def get_authenticated_user(current_user: User = Depends(get_current_user)):
    return current_user
