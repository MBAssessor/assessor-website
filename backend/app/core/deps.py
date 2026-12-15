from collections.abc import Generator
from datetime import datetime

from fastapi import Cookie, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import joinedload

from app.core.global_mb_policy import is_designated_global_mb_admin
from app.core.logging import set_request_context
from app.db.session import SessionLocal
from app.models.session import Session
from app.models.user import User
from app.core.security import hash_token


def get_db() -> Generator:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_current_user(
    db=Depends(get_db),
    assessor_session: str | None = Cookie(default=None),
) -> User:
    if not assessor_session:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")

    token_hash = hash_token(assessor_session)
    now = datetime.utcnow()
    session = db.execute(
        select(Session).where(
            Session.token_hash == token_hash,
            Session.expires_at > now,
        )
    ).scalar_one_or_none()
    if not session:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")

    user = db.execute(
        select(User)
        .options(joinedload(User.role))
        .where(User.id == session.user_id)
    ).scalar_one_or_none()

    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")

    set_request_context(user_id=user.id)
    return user


def require_roles(*allowed_role_names: str):
    def _dep(current_user: User = Depends(get_current_user)) -> User:
        role_name = getattr(getattr(current_user, "role", None), "name", None)
        if role_name not in allowed_role_names:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
        return current_user

    return _dep


def require_designated_global_mb_admin(
    current_user: User = Depends(get_current_user),
) -> User:
    if not is_designated_global_mb_admin(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return current_user
