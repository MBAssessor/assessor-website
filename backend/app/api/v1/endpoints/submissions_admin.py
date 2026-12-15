from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.client_resource_access import require_draft_resource, ResourceOwnershipError
from app.core.deps import get_db, require_roles
from app.domain.submissions.orchestrator import (
    SubmissionOrchestratorConflictError,
    SubmissionOrchestratorUnavailableError,
    SubmissionOrchestratorValidationError,
    approve_submission,
    can_export_now,
    can_retry,
    evaluate_policy,
    get_submission_for_draft,
    orchestrate_submission,
    orchestrator_state_for,
    reject_submission,
    retry_submission,
)
from app.models.order_draft import OrderDraft
from app.models.user import User
from app.schemas.submission import SubmissionOut
from app.services.audit import log_event

router = APIRouter(prefix="/admin/order_drafts")


class SubmissionActionOut(BaseModel):
    ok: bool
    submission: SubmissionOut


def _load_draft(db: Session, draft_id: int, current_user: User) -> OrderDraft:
    draft = db.query(OrderDraft).filter(OrderDraft.id == draft_id).first()
    if draft is None:
        raise HTTPException(status_code=404, detail="draft_not_found")
    try:
        require_draft_resource(db, draft, current_user)
    except ResourceOwnershipError as exc:
        raise HTTPException(status_code=404, detail="draft_not_found") from exc
    if draft.order_id is None:
        raise HTTPException(status_code=422, detail="draft_order_missing")
    return draft


def _orchestrator_meta(submission) -> dict:
    payload = submission.payload if isinstance(submission.payload, dict) else {}
    raw = payload.get("orchestrator")
    if isinstance(raw, dict):
        return dict(raw)
    return {}


def _to_out(submission) -> SubmissionOut:
    meta = _orchestrator_meta(submission)
    reasons = meta.get("policy_gate_reasons")
    if not isinstance(reasons, list):
        reasons = []
    return SubmissionOut(
        id=submission.id,
        order_id=submission.order_id,
        provider=submission.provider,
        provider_config=submission.provider_config,
        provider_key="file",
        idempotency_key=submission.idempotency_key,
        status=submission.status,
        error_code=submission.error_code,
        error_message=submission.error_message,
        retry_count=submission.retry_count,
        retry_allowed=submission.retry_allowed,
        created_at=submission.created_at,
        updated_at=submission.updated_at,
        artifacts=submission.artifacts,
        orchestrator_state=orchestrator_state_for(submission),
        approval_status=str(meta.get("approval_status") or "pending"),
        policy_gate_status=str(meta.get("policy_gate_status") or "skipped"),
        policy_gate_reasons=[str(item) for item in reasons if isinstance(item, str)],
        can_retry=can_retry(submission),
        can_export_now=can_export_now(submission),
    )


def _log_submission_event(
    *,
    db: Session,
    request: Request,
    current_user: User,
    event_type: str,
    draft_id: int,
    submission,
    action: str,
) -> None:
    meta = _orchestrator_meta(submission)
    reasons = meta.get("policy_gate_reasons")
    if not isinstance(reasons, list):
        reasons = []
    log_event(
        db=db,
        event_type=event_type,
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "draft_id": draft_id,
            "submission_id": submission.id,
            "action": action,
            "orchestrator_state": orchestrator_state_for(submission),
            "approval_status": meta.get("approval_status"),
            "policy_gate_status": meta.get("policy_gate_status"),
            "policy_gate_reasons": [str(item) for item in reasons if isinstance(item, str)],
            "retry_count": int(submission.retry_count or 0),
            "kill_switch_active": True,
        },
    )


def _normalize_reason_errors(*, reason: str, errors: list[str] | None = None) -> tuple[str, list[str]]:
    normalized_reason = (reason or "").strip() or "blocked"
    normalized_errors = [str(item).strip() for item in (errors or []) if isinstance(item, str) and str(item).strip()]
    if not normalized_errors:
        normalized_errors = [item.strip() for item in normalized_reason.split(",") if item.strip()]
    if normalized_errors and normalized_reason == ",".join(normalized_errors):
        normalized_reason = "blocked"
    return normalized_reason, normalized_errors


def _log_blocked_event(
    *,
    db: Session,
    request: Request,
    current_user: User,
    draft_id: int,
    submission,
    action: str,
    mode: str | None,
    reason: str,
    errors: list[str] | None = None,
) -> None:
    normalized_reason, normalized_errors = _normalize_reason_errors(reason=reason, errors=errors)
    meta = _orchestrator_meta(submission) if submission is not None else {}
    states = {normalized_reason, *normalized_errors}
    kill_switch_active = "kill_switch_active" in states
    log_event(
        db=db,
        event_type="submission_action_blocked",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={
            "draft_id": draft_id,
            "submission_id": getattr(submission, "id", None),
            "action": action,
            "mode": mode,
            "reason": normalized_reason,
            "errors": normalized_errors,
            "from_state": (orchestrator_state_for(submission) if submission is not None else None),
            "orchestrator_state": (orchestrator_state_for(submission) if submission is not None else None),
            "approval_status": meta.get("approval_status"),
            "retry_count": (int(getattr(submission, "retry_count", 0) or 0) if submission is not None else 0),
            "kill_switch_active": kill_switch_active,
        },
    )


@router.get("/{draft_id}/submission", response_model=SubmissionActionOut)
def admin_get_draft_submission(
    draft_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> SubmissionActionOut:
    draft = _load_draft(db, draft_id, current_user)
    submission = get_submission_for_draft(draft.order_id, draft_id)
    if submission is None:
        raise HTTPException(status_code=404, detail="submission_not_found")

    _log_submission_event(
        db=db,
        request=request,
        current_user=current_user,
        event_type="submission_orchestrate_completed",
        draft_id=draft_id,
        submission=submission,
        action="status",
    )
    return SubmissionActionOut(ok=True, submission=_to_out(submission))


@router.post("/{draft_id}/submission_orchestrate", response_model=SubmissionActionOut)
def admin_orchestrate_submission(
    draft_id: int,
    request: Request,
    mode: str = Query(default="step"),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> SubmissionActionOut:
    draft = _load_draft(db, draft_id, current_user)
    seed = get_submission_for_draft(draft.order_id, draft_id)
    if seed is not None:
        _log_submission_event(
            db=db,
            request=request,
            current_user=current_user,
            event_type="submission_orchestrate_requested",
            draft_id=draft_id,
            submission=seed,
            action=f"orchestrate:{mode}",
        )
    try:
        submission = orchestrate_submission(
            order_id=draft.order_id,
            draft_id=draft_id,
            actor_user_id=current_user.id,
            mode=mode,
        )
    except SubmissionOrchestratorConflictError as exc:
        blocked_submission = get_submission_for_draft(draft.order_id, draft_id) or seed
        _log_blocked_event(
            db=db,
            request=request,
            current_user=current_user,
            draft_id=draft_id,
            submission=blocked_submission,
            action="orchestrate",
            mode=mode,
            reason=str(exc),
            errors=[],
        )
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except SubmissionOrchestratorValidationError as exc:
        blocked_submission = get_submission_for_draft(draft.order_id, draft_id) or seed
        reason, errors = _normalize_reason_errors(
            reason=str(getattr(exc, "detail", "validation_failed") or "validation_failed"),
            errors=[str(item) for item in (getattr(exc, "errors", None) or []) if isinstance(item, str)],
        )
        _log_blocked_event(
            db=db,
            request=request,
            current_user=current_user,
            draft_id=draft_id,
            submission=blocked_submission,
            action="orchestrate",
            mode=mode,
            reason=reason,
            errors=errors,
        )
        raise HTTPException(
            status_code=422,
            detail={"reason": reason, "errors": errors},
        ) from exc
    except SubmissionOrchestratorUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    submission, gate = evaluate_policy(submission, action="export")
    _log_submission_event(
        db=db,
        request=request,
        current_user=current_user,
        event_type="submission_policy_gate_evaluated",
        draft_id=draft_id,
        submission=submission,
        action=f"orchestrate:{mode}",
    )
    if mode.strip().lower() == "full" and not gate.allowed:
        gate_errors = [str(item) for item in gate.reasons if isinstance(item, str)] or ["kill_switch_active"]
        _log_blocked_event(
            db=db,
            request=request,
            current_user=current_user,
            draft_id=draft_id,
            submission=submission,
            action="orchestrate",
            mode=mode,
            reason="blocked",
            errors=gate_errors,
        )
        raise HTTPException(
            status_code=422,
            detail={"reason": "blocked", "errors": gate_errors},
        )

    _log_submission_event(
        db=db,
        request=request,
        current_user=current_user,
        event_type="submission_orchestrate_completed",
        draft_id=draft_id,
        submission=submission,
        action=f"orchestrate:{mode}",
    )
    return SubmissionActionOut(ok=True, submission=_to_out(submission))


@router.post("/{draft_id}/submission_approve", response_model=SubmissionActionOut)
def admin_approve_submission(
    draft_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> SubmissionActionOut:
    draft = _load_draft(db, draft_id, current_user)
    submission = get_submission_for_draft(draft.order_id, draft_id)
    if submission is None:
        raise HTTPException(status_code=404, detail="submission_not_found")
    try:
        submission = approve_submission(submission=submission)
    except SubmissionOrchestratorConflictError as exc:
        _log_blocked_event(
            db=db,
            request=request,
            current_user=current_user,
            draft_id=draft_id,
            submission=submission,
            action="approve",
            mode=None,
            reason=str(exc),
            errors=[],
        )
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    _log_submission_event(
        db=db,
        request=request,
        current_user=current_user,
        event_type="submission_approval_updated",
        draft_id=draft_id,
        submission=submission,
        action="approve",
    )
    return SubmissionActionOut(ok=True, submission=_to_out(submission))


@router.post("/{draft_id}/submission_reject", response_model=SubmissionActionOut)
def admin_reject_submission(
    draft_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> SubmissionActionOut:
    draft = _load_draft(db, draft_id, current_user)
    submission = get_submission_for_draft(draft.order_id, draft_id)
    if submission is None:
        raise HTTPException(status_code=404, detail="submission_not_found")
    try:
        submission = reject_submission(submission=submission)
    except SubmissionOrchestratorConflictError as exc:
        _log_blocked_event(
            db=db,
            request=request,
            current_user=current_user,
            draft_id=draft_id,
            submission=submission,
            action="reject",
            mode=None,
            reason=str(exc),
            errors=[],
        )
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    _log_submission_event(
        db=db,
        request=request,
        current_user=current_user,
        event_type="submission_approval_updated",
        draft_id=draft_id,
        submission=submission,
        action="reject",
    )
    return SubmissionActionOut(ok=True, submission=_to_out(submission))


@router.post("/{draft_id}/submission_retry", response_model=SubmissionActionOut)
def admin_retry_submission(
    draft_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> SubmissionActionOut:
    draft = _load_draft(db, draft_id, current_user)
    submission = get_submission_for_draft(draft.order_id, draft_id)
    if submission is None:
        raise HTTPException(status_code=404, detail="submission_not_found")
    try:
        submission = retry_submission(submission=submission)
    except SubmissionOrchestratorConflictError as exc:
        _log_blocked_event(
            db=db,
            request=request,
            current_user=current_user,
            draft_id=draft_id,
            submission=submission,
            action="retry",
            mode=None,
            reason=str(exc),
            errors=[],
        )
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    _log_submission_event(
        db=db,
        request=request,
        current_user=current_user,
        event_type="submission_retry_requested",
        draft_id=draft_id,
        submission=submission,
        action="retry",
    )
    return SubmissionActionOut(ok=True, submission=_to_out(submission))
