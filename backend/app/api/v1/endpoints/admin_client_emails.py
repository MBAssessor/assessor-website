from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.client_resource_access import can_access_client
from app.core.deps import get_db, require_roles
from app.core.global_mb_policy import is_designated_global_mb_admin
from app.models.client_email import ClientEmail
from app.models.user import User
from app.schemas.client_email import ClientEmailCreate, ClientEmailOut, ClientEmailPatch
from app.services.audit import log_event

router = APIRouter()


@router.get("/admin/client_emails", response_model=list[ClientEmailOut])
def admin_list_client_emails(
    request: Request,
    client_id: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> list[ClientEmailOut]:
    if not can_access_client(current_user, current_user.client_id, staff_only=True, db=db):
        raise HTTPException(status_code=403, detail="Forbidden")

    stmt = select(ClientEmail)
    if client_id is not None:
        if not can_access_client(current_user, client_id, staff_only=True, db=db):
            raise HTTPException(status_code=404, detail="Client not found")
        stmt = stmt.where(ClientEmail.client_id == client_id)
    elif not is_designated_global_mb_admin(current_user):
        stmt = stmt.where(ClientEmail.client_id == current_user.client_id)

    rows = db.execute(stmt.order_by(ClientEmail.id.asc())).scalars().all()

    log_event(
        db=db,
        event_type="admin.client_email.list",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"count": len(rows), "filter_client_id": client_id},
    )

    return rows


@router.post("/admin/client_emails", response_model=ClientEmailOut, status_code=status.HTTP_201_CREATED)
def admin_create_client_email(
    payload: ClientEmailCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> ClientEmailOut:
    if not can_access_client(current_user, payload.client_id, staff_only=True, db=db):
        raise HTTPException(status_code=404, detail="Client not found")

    email = payload.email.strip().lower()

    # ensure unique per client
    exists = db.execute(
        select(ClientEmail).where(ClientEmail.client_id == payload.client_id, ClientEmail.email == email)
    ).scalar_one_or_none()
    if exists:
        raise HTTPException(status_code=409, detail="Client email already exists")

    row = ClientEmail(
        client_id=payload.client_id,
        email=email,
        is_active=True,
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    log_event(
        db=db,
        event_type="admin.client_email.create",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"id": row.id, "for_client_id": row.client_id, "email": row.email},
    )

    return row


@router.patch("/admin/client_emails/{client_email_id}", response_model=ClientEmailOut)
def admin_patch_client_email(
    client_email_id: int,
    payload: ClientEmailPatch,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> ClientEmailOut:
    stmt = select(ClientEmail).where(ClientEmail.id == client_email_id)
    if not is_designated_global_mb_admin(current_user):
        stmt = stmt.where(ClientEmail.client_id == current_user.client_id)
    row = db.execute(stmt).scalar_one_or_none()
    if not row or not can_access_client(current_user, row.client_id, staff_only=True, db=db):
        raise HTTPException(status_code=404, detail="Client email not found")

    row.is_active = bool(payload.is_active)

    db.commit()
    db.refresh(row)

    log_event(
        db=db,
        event_type="admin.client_email.update",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"id": row.id, "is_active": row.is_active},
    )

    return row
