from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.deps import get_db, require_roles
from app.domain.ai_assist.service import AiAssistError, apply_ai_summary_patch, generate_checked_suggestions
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation.contracts import ExplicitReviewTrue
from app.models.user import User
from app.services.audit import log_event

router = APIRouter(prefix="/admin/order_drafts")


class AiSuggestionsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    focus: Literal["all"] = "all"


class AiSuggestionsOut(BaseModel):
    draft_id: int
    suggested_summary_patch: dict[str, Any]
    suggested_doc_code_overrides: list[dict[str, Any]]
    notes: str
    warnings: list[str]
    context_fingerprint: str
    requires_review: Literal[True] = True
    ready_for_submission: Literal[False] = False
    handoff_available: Literal[False] = False


class AiSummarySelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    summary_patch: dict[str, Any]


class ApplyAiSuggestionsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    apply: AiSummarySelection
    expected_context_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$", strict=True)
    reviewed: ExplicitReviewTrue


class ApplyAiSuggestionsOut(BaseModel):
    ok: bool
    changed: bool
    requires_review: Literal[True] = True
    ready_for_submission: Literal[False] = False
    handoff_available: Literal[False] = False


def _failure(exc):
    if isinstance(exc, (packages.DeclarationAttachmentAccessError, packages.DeclarationAttachmentNotFoundError)):
        return HTTPException(404, "draft_not_found")
    if isinstance(exc, packages.DeclarationAttachmentConflictError):
        return HTTPException(409, str(exc))
    if isinstance(exc, packages.DeclarationAttachmentValidationError):
        return HTTPException(422, {"errors": exc.errors})
    if isinstance(exc, AiAssistError):
        return HTTPException(404 if exc.code == "ai_assist_not_enabled" else 422, exc.code)
    return HTTPException(422, "ai_context_unavailable")


@router.post("/{draft_id}/ai_suggestions", response_model=AiSuggestionsOut)
def admin_get_ai_suggestions(
    draft_id: int,
    payload: AiSuggestionsIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin", "manager")),
) -> AiSuggestionsOut:
    if not settings.AI_ASSIST_ENABLED:
        raise HTTPException(404, "ai_assist_not_enabled")
    try:
        result = generate_checked_suggestions(draft_id, actor_user_id=current_user.id)
    except (AiAssistError, packages.DeclarationAttachmentError) as exc:
        raise _failure(exc) from exc
    log_event(db=db, event_type="ai_suggestions_requested", client_id=current_user.client_id,
              user_id=current_user.id, request=request,
              meta_dict={"draft_id": draft_id, "focus": payload.focus,
                         "context_fingerprint": result["context_fingerprint"]})
    return AiSuggestionsOut(**result)


@router.post("/{draft_id}/apply_ai_suggestions", response_model=ApplyAiSuggestionsOut)
def admin_apply_ai_suggestions(
    draft_id: int,
    payload: ApplyAiSuggestionsIn,
    request: Request,
    current_user: User = Depends(require_roles("admin", "manager")),
) -> ApplyAiSuggestionsOut:
    if not settings.AI_ASSIST_ENABLED:
        raise HTTPException(404, "ai_assist_not_enabled")
    try:
        result = apply_ai_summary_patch(draft_id, actor_user_id=current_user.id,
                                       summary_patch=payload.apply.summary_patch,
                                       expected_context_fingerprint=payload.expected_context_fingerprint,
                                       reviewed=payload.reviewed)
    except (AiAssistError, packages.DeclarationAttachmentError) as exc:
        raise _failure(exc) from exc
    return ApplyAiSuggestionsOut(**result)
