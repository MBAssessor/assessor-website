from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.deps import get_db, require_roles
from app.models.user import User
from app.services.audit import log_event
from app.workers.em_vartai_sync_job import run_once


router = APIRouter()


class EmVartaiSyncRunOnceOut(BaseModel):
    processed_count: int
    mode: str
    network_enabled: bool
    sync_enabled: bool
    lock_acquired: bool


@router.post("/v1/admin/em_vartai/sync/run_once", response_model=EmVartaiSyncRunOnceOut)
def admin_run_em_vartai_sync_once(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> EmVartaiSyncRunOnceOut:
    result = run_once()
    log_event(
        db=db,
        event_type="admin.em_vartai.sync.run_once",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "processed_count": int(result.get("processed_count", 0)),
            "mode": str(result.get("mode") or ""),
            "network_enabled": bool(result.get("network_enabled", False)),
            "sync_enabled": bool(result.get("sync_enabled", False)),
            "lock_acquired": bool(result.get("lock_acquired", False)),
        },
    )
    return EmVartaiSyncRunOnceOut(
        processed_count=int(result.get("processed_count", 0)),
        mode=str(result.get("mode") or "disabled"),
        network_enabled=bool(result.get("network_enabled", False)),
        sync_enabled=bool(result.get("sync_enabled", False)),
        lock_acquired=bool(result.get("lock_acquired", False)),
    )


@router.get('/v1/admin/em_vartai/monitor')
def get_em_vartai_monitor(db: Session = Depends(get_db), current_user: User = Depends(require_roles('admin', 'manager'))):
    from app.domain.bap.monitor import snapshot
    return snapshot(db, current_user)
