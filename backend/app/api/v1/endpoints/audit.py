from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.deps import get_current_user, get_db
from app.models.audit_log import AuditLog
from app.models.user import User
from app.schemas.audit_log import AuditLogOut

router = APIRouter()

@router.get("/audit", response_model=list[AuditLogOut])
def list_audit_logs(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[AuditLogOut]:
    role_name = current_user.role.name if current_user.role else None
    if role_name not in {"admin", "manager"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")

    stmt = select(AuditLog).order_by(desc(AuditLog.ts_utc)).limit(100)
    if current_user.client_id:
        stmt = stmt.where(AuditLog.client_id == current_user.client_id)

    rows = db.execute(stmt).scalars().all()
    return rows
