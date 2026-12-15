from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.deps import get_db, require_designated_global_mb_admin
from app.domain.integrations.integration_modules_repo import (
    IntegrationModuleState,
    get_module,
    list_modules,
    set_module_state,
)
from app.models.user import User
from app.services.audit import log_event


router = APIRouter()


class IntegrationModuleStateOut(BaseModel):
    module_name: str
    enabled: bool
    network_enabled: bool
    sync_enabled: bool
    updated_at: datetime | None
    updated_by: str | None
    comment: str | None


class IntegrationModuleUpdateIn(BaseModel):
    enabled: bool | None = None
    network_enabled: bool | None = None
    sync_enabled: bool | None = None
    comment: str | None = None


def _to_out(row: IntegrationModuleState) -> IntegrationModuleStateOut:
    return IntegrationModuleStateOut(
        module_name=row.module_name,
        enabled=bool(row.enabled),
        network_enabled=bool(row.network_enabled),
        sync_enabled=bool(row.sync_enabled),
        updated_at=row.updated_at,
        updated_by=row.updated_by,
        comment=row.comment,
    )


@router.get("/v1/admin/integrations/modules", response_model=list[IntegrationModuleStateOut])
def admin_list_integration_modules(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_designated_global_mb_admin),
) -> list[IntegrationModuleStateOut]:
    rows = list_modules(db)
    log_event(
        db=db,
        event_type="admin.integrations.modules.list",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"count": len(rows)},
    )
    return [_to_out(row) for row in rows]


@router.get("/v1/admin/integrations/modules/{module_name}", response_model=IntegrationModuleStateOut)
def admin_get_integration_module(
    module_name: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_designated_global_mb_admin),
) -> IntegrationModuleStateOut:
    row = get_module(db, module_name=module_name)
    if row is None:
        raise HTTPException(status_code=404, detail="module_not_found")
    log_event(
        db=db,
        event_type="admin.integrations.modules.get",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"module_name": row.module_name},
    )
    return _to_out(row)


@router.post("/v1/admin/integrations/modules/{module_name}", response_model=IntegrationModuleStateOut)
def admin_update_integration_module(
    module_name: str,
    payload: IntegrationModuleUpdateIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_designated_global_mb_admin),
) -> IntegrationModuleStateOut:
    actor = getattr(current_user, "email", None) or f"user:{current_user.id}"
    try:
        row = set_module_state(
            db,
            module_name=module_name,
            enabled=payload.enabled,
            network_enabled=payload.network_enabled,
            sync_enabled=payload.sync_enabled,
            updated_by=actor,
            comment=payload.comment,
        )
    except ValueError as exc:
        if str(exc) == "integration_modules_table_missing":
            raise HTTPException(status_code=409, detail="integration_modules_table_missing") from exc
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    log_event(
        db=db,
        event_type="admin.integrations.modules.update",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "module_name": row.module_name,
            "enabled": bool(row.enabled),
            "sync_enabled": bool(row.sync_enabled),
            "network_enabled": bool(row.network_enabled),
        },
    )
    return _to_out(row)

