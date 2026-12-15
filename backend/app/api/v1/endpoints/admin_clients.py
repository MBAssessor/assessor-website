from app.core.client_resource_access import can_access_client, can_administer_client_accounts
from app.core.global_mb_policy import is_designated_global_mb_admin
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.deps import get_db, require_roles, require_designated_global_mb_admin
from app.core.security import get_password_hash
from app.models.client import Client
from app.models.user import User
from app.schemas.client import AdminCreateClientUser, ClientCreate, ClientOut, ClientUpdate
from app.schemas.user import AdminResetPasswordIn, UserOut
from app.services.audit import log_event

router = APIRouter()


@router.get("/admin/clients", response_model=list[ClientOut])
def admin_list_clients(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> list[ClientOut]:
    if not can_access_client(current_user, current_user.client_id, staff_only=True, db=db):
        raise HTTPException(status_code=403, detail="Forbidden")

    stmt = select(Client)
    if not is_designated_global_mb_admin(current_user):
        stmt = stmt.where(Client.id == current_user.client_id)
    rows = db.execute(stmt.order_by(Client.id.asc())).scalars().all()

    log_event(
        db=db,
        event_type="admin.client.list",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"count": len(rows)},
    )

    return rows


@router.post("/admin/clients", response_model=ClientOut, status_code=status.HTTP_201_CREATED)
def admin_create_client(
    payload: ClientCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> ClientOut:
    if (not can_access_client(current_user, current_user.client_id, staff_only=True, db=db)
            or not is_designated_global_mb_admin(current_user)):
        raise HTTPException(status_code=403, detail="Forbidden")

    c = Client(
        name=payload.name.strip(),
        company_code=payload.company_code,
        vat_code=payload.vat_code,
        eori_code=payload.eori_code,
        address=payload.address,
        city=payload.city,
        country_code=payload.country_code,
        postal_code=payload.postal_code,
        broker_contract_no=payload.broker_contract_no,
        broker_contract_date=payload.broker_contract_date,
    )
    try:
        db.add(c)
        db.flush()
        log_event(
            db=db,
            event_type="admin.client.create",
            client_id=current_user.client_id,
            user_id=current_user.id,
            request=request,
            meta_dict={"created_client_id": c.id, "name": c.name},
            commit=False,
        )
        db.commit()
        db.refresh(c)
    except Exception:
        db.rollback()
        raise
    return c


@router.patch("/admin/clients/{client_id}", response_model=ClientOut)
def admin_update_client(
    client_id: int,
    payload: ClientUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> ClientOut:
    stmt = select(Client).where(Client.id == client_id)
    if not is_designated_global_mb_admin(current_user):
        stmt = stmt.where(Client.id == current_user.client_id)
    c = db.execute(stmt).scalar_one_or_none()
    if not c or not can_access_client(current_user, c.id, staff_only=True, db=db):
        raise HTTPException(status_code=404, detail="Client not found")

    # patch fields if provided
    if payload.name is not None:
        c.name = payload.name.strip()
    if payload.company_code is not None:
        c.company_code = payload.company_code
    if payload.vat_code is not None:
        c.vat_code = payload.vat_code
    if payload.eori_code is not None:
        c.eori_code = payload.eori_code
    if payload.address is not None:
        c.address = payload.address
    if payload.city is not None:
        c.city = payload.city
    if payload.country_code is not None:
        c.country_code = payload.country_code
    if payload.postal_code is not None:
        c.postal_code = payload.postal_code
    if payload.broker_contract_no is not None:
        c.broker_contract_no = payload.broker_contract_no
    if payload.broker_contract_date is not None:
        c.broker_contract_date = payload.broker_contract_date

    db.commit()
    db.refresh(c)

    log_event(
        db=db,
        event_type="admin.client.update",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"updated_client_id": c.id},
    )
    return c


@router.post("/admin/clients/{client_id}/users", status_code=status.HTTP_201_CREATED)
def admin_create_client_user(
    client_id: int,
    payload: AdminCreateClientUser,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_designated_global_mb_admin),
) -> dict:
    c = db.execute(select(Client).where(Client.id == client_id)).scalar_one_or_none()
    if not c:
        raise HTTPException(status_code=404, detail="Client not found")
    if not can_administer_client_accounts(db, current_user, c.id):
        raise HTTPException(status_code=403, detail="Client account administration forbidden")

    email = payload.email.strip().lower()
    if not email or "@" not in email:
        raise HTTPException(status_code=400, detail="Invalid email")

    exists = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if exists:
        raise HTTPException(status_code=409, detail="User with this email already exists")

    # Role provisioning belongs to the reviewed bootstrap/migration owner.
    # Normal account creation only consumes the existing canonical client role.
    role_id = db.execute(text("SELECT id FROM roles WHERE name = 'client'")).scalar_one_or_none()
    if not role_id:
        raise HTTPException(status_code=409, detail="client_role_not_provisioned")

    u = User(
        email=email,
        password_hash=get_password_hash(payload.password),
        is_active=bool(payload.is_active),
        client_id=c.id,
        role_id=int(role_id),
    )
    try:
        db.add(u)
        db.flush()
        log_event(
            db=db,
            event_type="admin.client_user.create",
            client_id=c.id,
            user_id=current_user.id,
            request=request,
            meta_dict={"actor_client_id": current_user.client_id, "created_user_id": u.id, "email": u.email, "for_client_id": c.id},
            commit=False,
        )
        db.commit()
        db.refresh(u)
    except Exception:
        db.rollback()
        raise

    return {"id": u.id, "email": u.email, "client_id": u.client_id, "role_name": "client", "is_active": u.is_active}


@router.get("/admin/clients/{client_id}/users", response_model=list[UserOut])
def admin_list_client_users(
    client_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_designated_global_mb_admin),
) -> list[UserOut]:
    c = db.execute(select(Client).where(Client.id == client_id)).scalar_one_or_none()
    if not c:
        raise HTTPException(status_code=404, detail="Client not found")
    if not can_administer_client_accounts(db, current_user, c.id):
        raise HTTPException(status_code=403, detail="Client account administration forbidden")

    users = db.execute(select(User).where(User.client_id == client_id).order_by(User.id.asc())).scalars().all()

    log_event(
        db=db,
        event_type="admin.client_user.list",
        client_id=c.id,
        user_id=current_user.id,
        request=request,
        meta_dict={"actor_client_id": current_user.client_id, "for_client_id": client_id, "count": len(users)},
    )

    # UserOut expects role_name: compute here
    out: list[UserOut] = []
    for u in users:
        role_name = getattr(getattr(u, "role", None), "name", None) or "client"
        out.append(
            UserOut(
                id=u.id,
                client_id=u.client_id,
                email=u.email,
                is_active=bool(u.is_active),
                role_name=role_name,
            )
        )
    return out


@router.post("/admin/users/{user_id}/reset_password")
def admin_reset_user_password(
    user_id: int,
    payload: AdminResetPasswordIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_designated_global_mb_admin),
) -> dict:
    u = db.execute(select(User).where(User.id == user_id)).scalar_one_or_none()
    if not u:
        raise HTTPException(status_code=404, detail="User not found")
    if not can_administer_client_accounts(db, current_user, u.client_id):
        raise HTTPException(status_code=403, detail="Client account administration forbidden")

    try:
        u.password_hash = get_password_hash(payload.new_password)
        log_event(
            db=db,
            event_type="admin.user.reset_password",
            client_id=u.client_id,
            user_id=current_user.id,
            request=request,
            meta_dict={"target_user_id": u.id, "target_client_id": u.client_id},
            commit=False,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    return {"ok": True, "user_id": u.id}
