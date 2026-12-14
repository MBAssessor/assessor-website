import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.models.audit_log import AuditLog
from app.models.order import Order
from app.models.user import User

router = APIRouter()

EMAIL_EVENTS = ("email.sent", "email.failed")


def _parse_meta(meta_json: str | None) -> dict[str, Any]:
    if not meta_json:
        return {}
    try:
        return json.loads(meta_json)
    except Exception:
        return {}


@router.get("/orders/{order_id}/email-status")
def get_order_email_status(
    order_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    # Ensure order exists and belongs to current client
    order = db.execute(
        select(Order).where(Order.id == order_id, Order.client_id == current_user.client_id)
    ).scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    # SQLite MVP: filter by meta_json LIKE to avoid scanning whole table
    # Our json.dumps meta contains `"order_id": 1` (with a space), so we match that.
    like_pattern = f'%\"order_id\": {order_id}%'

    row = db.execute(
        select(AuditLog)
        .where(
            AuditLog.client_id == current_user.client_id,
            AuditLog.event_type.in_(EMAIL_EVENTS),
            AuditLog.meta_json.is_not(None),
            AuditLog.meta_json.like(like_pattern),
        )
        .order_by(AuditLog.id.desc())
        .limit(1)
    ).scalars().first()

    if not row:
        return {"found": False}

    meta = _parse_meta(row.meta_json)

    return {
        "found": True,
        "event_type": row.event_type,  # email.sent / email.failed
        "ts_utc": row.ts_utc.isoformat() if row.ts_utc else None,
        "to": meta.get("to"),
        "subject": meta.get("subject"),
        "template": meta.get("template"),
        "error": meta.get("error"),
        "audit_id": row.id,
    }
