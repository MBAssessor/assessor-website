from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.deps import get_db, require_roles
from app.domain.declarations.builder import build_declaration_dataset
from app.domain.declarations.validator import validate_declaration_dataset
from app.domain.declarations.xml_generator import generate_declaration_xml
from app.domain.submissions.orchestrator import (
    get_submission_for_draft,
    orchestrator_state_for,
)
from app.domain.submissions.providers.registry import get_provider
from app.models.order_draft import OrderDraft
from app.models.user import User
from app.services.audit import log_event

router = APIRouter(prefix="/admin/order_drafts")


class ImdasValidateOut(BaseModel):
    ok: bool
    correlation_id: str
    errors: list[str]
    warnings: list[str]
    xml_sha256: str


def _load_draft(db: Session, draft_id: int) -> OrderDraft:
    draft = db.query(OrderDraft).filter(OrderDraft.id == draft_id).first()
    if draft is None:
        raise HTTPException(status_code=404, detail="draft_not_found")
    if draft.order_id is None:
        raise HTTPException(status_code=422, detail="draft_order_missing")
    return draft


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _redact_obj(value: Any, *, parent_key: str | None = None) -> Any:
    sensitive_keys = {"authorization", "token", "password", "secret", "cert", "key"}
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            key = str(k)
            low = key.lower()
            if any(s in low for s in sensitive_keys):
                out[key] = "[REDACTED]"
            else:
                out[key] = _redact_obj(v, parent_key=key)
        return out
    if isinstance(value, list):
        return [_redact_obj(v, parent_key=parent_key) for v in value]
    if isinstance(value, str):
        if parent_key and any(s in parent_key.lower() for s in sensitive_keys):
            return "[REDACTED]"
        return value
    return value


def _runtime_last_path(draft_id: int) -> Path:
    repo_root = Path(__file__).resolve().parents[5]
    return repo_root / ".runtime" / "imdas" / "validate" / f"draft-{draft_id}" / "last.json"


@router.post("/{draft_id}/imdas_validate", response_model=ImdasValidateOut)
def admin_imdas_validate_draft(
    draft_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin")),
    schema_profile: str = "ie513",
) -> ImdasValidateOut:
    draft = _load_draft(db, draft_id)

    dataset = build_declaration_dataset(draft_id=draft_id, actor_user_id=current_user.id)
    validation = validate_declaration_dataset(dataset)
    if not bool(validation.get("ok")):
        errors = [str(item) for item in (validation.get("errors") or []) if isinstance(item, str)]
        raise HTTPException(status_code=422, detail={"reason": "declaration_invalid", "errors": errors})

    xml_text = generate_declaration_xml(dataset)
    xml_sha256 = _sha256_text(xml_text)
    correlation_id = str(uuid4())

    provider = get_provider("imdas")
    if not hasattr(provider, "validate"):
        raise HTTPException(status_code=500, detail="imdas_provider_unavailable")

    submission = get_submission_for_draft(draft.order_id, draft_id)
    submission_id = submission.id if submission else None
    orchestrator_state = orchestrator_state_for(submission) if submission else None
    approval_status = None
    if submission is not None:
        raw_meta = submission.payload.get("orchestrator") if isinstance(submission.payload, dict) else None
        if isinstance(raw_meta, dict):
            approval_status = raw_meta.get("approval_status")

    log_event(
        db=db,
        event_type="imdas_validate_requested",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "draft_id": draft_id,
            "order_id": draft.order_id,
            "submission_id": submission_id,
            "correlation_id": correlation_id,
            "xml_sha256": xml_sha256,
            "orchestrator_state": orchestrator_state,
            "approval_status": approval_status,
        },
    )

    started_at = datetime.now(timezone.utc).isoformat()
    try:
        result = provider.validate(
            xml_text,
            schema_profile=schema_profile,
            correlation_id=correlation_id,
        )
    except ValueError as exc:
        reason = str(exc)
        log_event(
            db=db,
            event_type="imdas_validate_failed",
            client_id=current_user.client_id,
            user_id=current_user.id,
            request=request,
            meta_dict={
                "draft_id": draft_id,
                "order_id": draft.order_id,
                "submission_id": submission_id,
                "correlation_id": correlation_id,
                "xml_sha256": xml_sha256,
                "reason": reason,
                "errors_count": 1,
                "warnings_count": 0,
            },
        )
        raise HTTPException(status_code=422, detail=reason) from exc
    except Exception as exc:
        log_event(
            db=db,
            event_type="imdas_validate_failed",
            client_id=current_user.client_id,
            user_id=current_user.id,
            request=request,
            meta_dict={
                "draft_id": draft_id,
                "order_id": draft.order_id,
                "submission_id": submission_id,
                "correlation_id": correlation_id,
                "xml_sha256": xml_sha256,
                "reason": f"{type(exc).__name__}",
                "errors_count": 1,
                "warnings_count": 0,
            },
        )
        raise HTTPException(status_code=503, detail="imdas_validate_failed") from exc

    redacted_response = _redact_obj({"raw_response": result.raw_response})
    raw_response_text = result.raw_response or ""
    response_sha256 = _sha256_text(raw_response_text)

    runtime_payload = {
        "draft_id": draft_id,
        "order_id": draft.order_id,
        "submission_id": submission_id,
        "correlation_id": correlation_id,
        "mode": "validate",
        "started_at": started_at,
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "xml_sha256": xml_sha256,
        "status_code": int(result.status_code),
        "ok": bool(result.ok),
        "errors": [str(item) for item in result.errors],
        "warnings": [str(item) for item in result.warnings],
        "errors_count": len(result.errors),
        "warnings_count": len(result.warnings),
        "response_sha256": response_sha256,
        "response_redacted": redacted_response,
    }
    out_path = _runtime_last_path(draft_id)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(runtime_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    event_name = "imdas_validate_completed" if result.ok else "imdas_validate_failed"
    log_event(
        db=db,
        event_type=event_name,
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "draft_id": draft_id,
            "order_id": draft.order_id,
            "submission_id": submission_id,
            "correlation_id": correlation_id,
            "xml_sha256": xml_sha256,
            "errors_count": len(result.errors),
            "warnings_count": len(result.warnings),
            "response_sha256": response_sha256,
            "response_redacted": redacted_response,
        },
    )

    return ImdasValidateOut(
        ok=bool(result.ok),
        correlation_id=correlation_id,
        errors=[str(item) for item in result.errors],
        warnings=[str(item) for item in result.warnings],
        xml_sha256=xml_sha256,
    )
