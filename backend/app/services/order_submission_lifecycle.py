from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable
from app.domain.submissions.state_machine import require_ordinary_submission


CANONICAL_STATUSES = {
    "draft",
    "validated",
    "ready_to_submit",
    "submitting",
    "submitted",
    "accepted",
    "rejected",
    "blocked",
    "error",
}

LEGACY_STATUSES = {
    "submitted_pending_mrn",
    "lrn_attached",
    "mrn_attached",
    "validated_remote_ok",
    "validated_remote_failed",
}

ALLOWED_STATUSES = CANONICAL_STATUSES | LEGACY_STATUSES

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "draft": {"validated"},
    "validated": {"ready_to_submit"},
    "ready_to_submit": {"submitting"},
    "submitting": {"submitted"},
    "submitted": {"accepted", "rejected"},
    "rejected": {"draft"},
    # Legacy / transitional flow.
    "submitted_pending_mrn": {"lrn_attached", "mrn_attached", "validated_remote_ok", "validated_remote_failed"},
    "lrn_attached": {"mrn_attached", "validated_remote_ok", "validated_remote_failed"},
    "mrn_attached": {"validated_remote_ok", "validated_remote_failed"},
}


class SubmissionLifecycleError(ValueError):
    def __init__(self, code: str, from_status: str, to_status: str):
        super().__init__(code)
        self.code = code
        self.from_status = from_status
        self.to_status = to_status


def validate_transition(from_status: str, to_status: str) -> None:
    from_s = (from_status or "").strip()
    to_s = (to_status or "").strip()
    if not from_s or not to_s:
        raise SubmissionLifecycleError("status_required", from_s, to_s)
    if from_s not in ALLOWED_STATUSES:
        raise SubmissionLifecycleError("invalid_from_status", from_s, to_s)
    if to_s not in ALLOWED_STATUSES:
        raise SubmissionLifecycleError("invalid_to_status", from_s, to_s)
    if from_s == to_s:
        return
    if to_s in {"blocked", "error"}:
        return
    if to_s in ALLOWED_TRANSITIONS.get(from_s, set()):
        return
    raise SubmissionLifecycleError("invalid_transition", from_s, to_s)


def change_status(
    submission: Any,
    to_status: str,
    *,
    reason: str | None = None,
    actor_user_id: int | None = None,
    audit_hook: Callable[[str, dict[str, Any]], None] | None = None,
) -> tuple[str, str, bool]:
    require_ordinary_submission(submission)
    from_status = str(getattr(submission, "status", "") or "")
    validate_transition(from_status, to_status)

    changed = from_status != to_status
    if changed:
        submission.status = to_status
        if hasattr(submission, "updated_at"):
            submission.updated_at = datetime.now(timezone.utc)
        if audit_hook is not None:
            audit_hook(
                "submission_status_changed",
                {
                    "submission_id": getattr(submission, "id", None),
                    "order_id": getattr(submission, "order_id", None),
                    "from": from_status,
                    "to": to_status,
                    "reason": reason,
                    "actor_user_id": actor_user_id,
                },
            )
    return from_status, to_status, changed
