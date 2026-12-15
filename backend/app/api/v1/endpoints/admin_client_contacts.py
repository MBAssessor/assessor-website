from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.client_resource_access import can_access_client
from app.core.deps import get_db, require_roles
from app.core.global_mb_policy import is_designated_global_mb_admin
from app.models.client_contact import ClientContact
from app.models.user import User
from app.schemas.client_contact import ClientContactCreate, ClientContactOut, ClientContactPatch
from app.services.audit import log_event

router = APIRouter()


@router.get("/admin/client_contacts", response_model=list[ClientContactOut])
def admin_list_client_contacts(
    request: Request,
    client_id: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> list[ClientContactOut]:
    if not can_access_client(current_user, current_user.client_id, staff_only=True, db=db):
        raise HTTPException(status_code=403, detail="Forbidden")

    stmt = select(ClientContact)
    if client_id is not None:
        if not can_access_client(current_user, client_id, staff_only=True, db=db):
            raise HTTPException(status_code=404, detail="Client not found")
        stmt = stmt.where(ClientContact.client_id == client_id)
    elif not is_designated_global_mb_admin(current_user):
        stmt = stmt.where(ClientContact.client_id == current_user.client_id)

    rows = db.execute(stmt.order_by(ClientContact.id.asc())).scalars().all()

    log_event(
        db=db,
        event_type="admin.client_contact.list",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"count": len(rows), "filter_client_id": client_id},
    )

    return rows


@router.post("/admin/client_contacts", response_model=ClientContactOut, status_code=status.HTTP_201_CREATED)
def admin_create_client_contact(
    payload: ClientContactCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> ClientContactOut:
    if not can_access_client(current_user, payload.client_id, staff_only=True, db=db):
        raise HTTPException(status_code=404, detail="Client not found")

    full_name = payload.full_name.strip()
    email = payload.email.strip().lower()

    # enforce unique (client_id,email)
    exists = db.execute(
        select(ClientContact).where(ClientContact.client_id == payload.client_id, ClientContact.email == email)
    ).scalar_one_or_none()
    if exists:
        raise HTTPException(status_code=409, detail="Client contact with this email already exists")

    row = ClientContact(
        client_id=payload.client_id,
        full_name=full_name,
        email=email,
        phone=payload.phone,
        role_title=payload.role_title,
        is_active=True,
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    log_event(
        db=db,
        event_type="admin.client_contact.create",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"id": row.id, "for_client_id": row.client_id, "email": row.email, "full_name": row.full_name},
    )

    return row


@router.patch("/admin/client_contacts/{contact_id}", response_model=ClientContactOut)
def admin_patch_client_contact(
    contact_id: int,
    payload: ClientContactPatch,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> ClientContactOut:
    stmt = select(ClientContact).where(ClientContact.id == contact_id)
    if not is_designated_global_mb_admin(current_user):
        stmt = stmt.where(ClientContact.client_id == current_user.client_id)
    row = db.execute(stmt).scalar_one_or_none()
    if not row or not can_access_client(current_user, row.client_id, staff_only=True, db=db):
        raise HTTPException(status_code=404, detail="Client contact not found")

    if payload.full_name is not None:
        row.full_name = payload.full_name.strip()

    if payload.email is not None:
        row.email = payload.email.strip().lower()

    if payload.phone is not None:
        row.phone = payload.phone

    if payload.role_title is not None:
        row.role_title = payload.role_title

    if payload.is_active is not None:
        row.is_active = bool(payload.is_active)

    db.commit()
    db.refresh(row)

    log_event(
        db=db,
        event_type="admin.client_contact.update",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"id": row.id, "is_active": row.is_active},
    )

    return row
