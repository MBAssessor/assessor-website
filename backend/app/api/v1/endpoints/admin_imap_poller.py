import json

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.deps import get_db, require_roles
from app.models.audit_log import AuditLog

router = APIRouter()


@router.get("/admin/imap_poller_status")
def get_imap_poller_status(
    db: Session = Depends(get_db),
    _current_user=Depends(require_roles("admin", "manager")),
):
    row = (
        db.query(AuditLog)
        .filter(AuditLog.event_type.in_(["imap_poller.run", "imap_poller.error"]))
        .order_by(AuditLog.id.desc())
        .first()
    )

    if not row:
        return {
            "status": "unknown",
            "event_type": None,
            "created_at": None,
            "payload": None,
        }

    status = "ok" if row.event_type == "imap_poller.run" else "error"
    payload = None
    if row.meta_json:
        try:
            payload = json.loads(row.meta_json)
        except Exception:
            payload = None

    return {
        "status": status,
        "event_type": row.event_type,
        "created_at": row.ts_utc,
        "payload": payload,
    }
