from datetime import datetime, timedelta
import secrets

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response, Request, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.deps import get_current_user, get_db
from app.core.security import hash_token, verify_password
from app.core.security_hardening import clear_login_failures, is_login_blocked, register_login_failure
from app.models.session import Session as DbSession
from app.models.user import User
from app.schemas.auth import LoginRequest
from app.schemas.user import UserOut
from app.services.audit import log_event

router = APIRouter()

SESSION_DAYS = 7
COOKIE_NAME = "assessor_session"


def _session_cookie_secure() -> bool:
    if settings.SESSION_COOKIE_SECURE is not None:
        return settings.SESSION_COOKIE_SECURE
    return settings.ENV.lower() == "prod"

@router.post("/auth/login")
def login(
    payload: LoginRequest,
    response: Response,
    request: Request,
    db: Session = Depends(get_db),
) -> dict:
    ip = request.client.host if request.client else "unknown"
    if is_login_blocked(
        ip,
        limit=settings.LOGIN_BRUTE_FORCE_LIMIT,
        window_seconds=settings.LOGIN_BRUTE_FORCE_WINDOW_SECONDS,
    ):
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Too many failed login attempts")

    user = db.execute(select(User).where(User.email == payload.email)).scalar_one_or_none()
    if not user or not user.is_active or not verify_password(payload.password, user.password_hash):
        register_login_failure(ip, window_seconds=settings.LOGIN_BRUTE_FORCE_WINDOW_SECONDS)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    clear_login_failures(ip)

    token = secrets.token_urlsafe(32)
    token_hash = hash_token(token)
    now = datetime.utcnow()
    expires_at = now + timedelta(days=SESSION_DAYS)

    db_session = DbSession(
        user_id=user.id,
        token_hash=token_hash,
        created_at=now,
        expires_at=expires_at,
    )
    db.add(db_session)
    db.commit()

    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        max_age=SESSION_DAYS * 24 * 60 * 60,
        secure=_session_cookie_secure(),
        samesite=settings.SESSION_COOKIE_SAMESITE.lower(),
        domain=settings.SESSION_COOKIE_DOMAIN,
    )
    log_event(
        db=db,
        event_type="auth.login",
        client_id=user.client_id,
        user_id=user.id,
        request=request,
        meta_dict={"email": user.email},
    )
    return {"status": "ok"}

@router.post("/auth/logout")
def logout(
    request: Request,
    response: Response,
    assessor_session: str | None = Cookie(default=None),
    db: Session = Depends(get_db),
) -> dict:
    user_id = None
    client_id = None
    if assessor_session:
        token_hash = hash_token(assessor_session)
        db_session = db.execute(
            select(DbSession).where(DbSession.token_hash == token_hash)
        ).scalar_one_or_none()
        if db_session:
            user = db.execute(select(User).where(User.id == db_session.user_id)).scalar_one_or_none()
            if user:
                user_id = user.id
                client_id = user.client_id
        db.execute(delete(DbSession).where(DbSession.token_hash == token_hash))
        db.commit()

    response.delete_cookie(key=COOKIE_NAME, domain=settings.SESSION_COOKIE_DOMAIN)
    log_event(
        db=db,
        event_type="auth.logout",
        client_id=client_id,
        user_id=user_id,
        request=request,
        meta_dict=None,
    )
    return {"status": "ok"}

@router.get("/me", response_model=UserOut)
def read_me(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserOut:
    log_event(
        db=db,
        event_type="auth.me",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict=None,
    )
    return UserOut(
        id=current_user.id,
        client_id=current_user.client_id,
        email=current_user.email,
        is_active=current_user.is_active,
        role_name=current_user.role.name if current_user.role else "",
    )
