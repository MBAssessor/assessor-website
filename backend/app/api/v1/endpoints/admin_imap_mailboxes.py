from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.deps import get_db, require_designated_global_mb_admin
from app.models.imap_mailbox import ImapMailbox
from app.models.user import User
from app.schemas.imap_mailbox import ImapMailboxOut, ImapMailboxPatch
from app.services.audit import log_event

router = APIRouter()


@router.get("/admin/imap_mailboxes", response_model=list[ImapMailboxOut])
def admin_list_imap_mailboxes(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_designated_global_mb_admin),
) -> list[ImapMailboxOut]:
    rows = db.execute(select(ImapMailbox).order_by(ImapMailbox.id.asc())).scalars().all()

    log_event(
        db=db,
        event_type="admin.imap_mailbox.list",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"count": len(rows)},
    )

    return rows


@router.patch("/admin/imap_mailboxes/{mailbox_id}", response_model=ImapMailboxOut)
def admin_patch_imap_mailbox(
    mailbox_id: int,
    payload: ImapMailboxPatch,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_designated_global_mb_admin),
) -> ImapMailboxOut:
    if payload.is_enabled is None:
        raise HTTPException(status_code=422, detail="Provide is_enabled")

    row = db.execute(select(ImapMailbox).where(ImapMailbox.id == mailbox_id)).scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Mailbox not found")

    old_enabled = bool(row.is_enabled)
    row.is_enabled = 1 if payload.is_enabled else 0
    db.commit()
    db.refresh(row)

    log_event(
        db=db,
        event_type="admin.imap_mailbox.update",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "mailbox_id": mailbox_id,
            "changes": {"is_enabled": {"from": old_enabled, "to": bool(row.is_enabled)}},
        },
    )

    return row
