from __future__ import annotations

from pathlib import Path

from app.core.config import settings
from app.domain.declarations.builder import build_declaration_dataset
from app.domain.declarations.validator import validate_declaration_dataset
from app.domain.submissions.policy_gate import PolicyGateResult, evaluate_submission_policy
from app.domain.submissions.providers.registry import get_provider
from app.services.submission_store import (
    SubmissionRecord,
    add_artifact,
    artifact_path,
    list_submissions,
    update_submission,
)


class SubmissionOrchestratorError(Exception):
    pass


class SubmissionOrchestratorNotFoundError(SubmissionOrchestratorError):
    pass


class SubmissionOrchestratorConflictError(SubmissionOrchestratorError):
    pass


class SubmissionOrchestratorValidationError(SubmissionOrchestratorError):
    def __init__(self, detail: str, *, errors: list[str] | None = None):
        super().__init__(detail)
        self.detail = detail
        self.errors = [str(item) for item in (errors or []) if isinstance(item, str)]


class SubmissionOrchestratorUnavailableError(SubmissionOrchestratorError):
    pass


def _default_drop_path() -> str:
    backend_root = Path(__file__).resolve().parents[3]
    return str(backend_root / "storage" / "submissions" / "drop")


def _orchestrator_meta(submission: SubmissionRecord) -> dict:
    payload = submission.payload if isinstance(submission.payload, dict) else {}
    raw = payload.get("orchestrator")
    if isinstance(raw, dict):
        return dict(raw)
    return {}


def _approval_status_for(submission: SubmissionRecord) -> str:
    meta = _orchestrator_meta(submission)
    value = str(meta.get("approval_status") or "").strip().lower()
    if value in {"pending", "approved", "rejected", "not_required"}:
        return value
    return "pending" if settings.SUBMISSION_SOFT_APPROVAL_REQUIRED else "not_required"


def _with_orchestrator_meta(submission: SubmissionRecord, **updates: object) -> SubmissionRecord:
    payload = dict(submission.payload or {})
    meta = _orchestrator_meta(submission)
    for key, value in updates.items():
        meta[key] = value
    payload["orchestrator"] = meta
    return update_submission(submission.id, payload=payload)


def orchestrator_state_for(submission: SubmissionRecord) -> str:
    status = (submission.status or "").strip().lower()
    approval = _approval_status_for(submission)
    if status in {"exported", "cancelled", "failed"}:
        return status
    if status == "bundle_ready":
        if approval == "approved":
            return "ready_for_export"
        if approval == "rejected":
            return "approval_rejected"
        return "awaiting_approval"
    if status == "xml_generated":
        return "xml_ready"
    return "draft"


def can_retry(submission: SubmissionRecord) -> bool:
    max_retries = int(getattr(settings, "SUBMISSION_MAX_RETRIES", 3))
    return (submission.status or "").strip().lower() == "failed" and int(submission.retry_count or 0) < max_retries


def can_export_now(submission: SubmissionRecord) -> bool:
    gate = evaluate_submission_policy(submission, action="export")
    return gate.allowed and not settings.SUBMISSION_EXPORT_KILL_SWITCH


def _find_by_draft(order_id: int, draft_id: int) -> SubmissionRecord | None:
    for item in list_submissions(order_id):
        payload = item.payload if isinstance(item.payload, dict) else {}
        raw_draft_id = payload.get("__draft_id")
        try:
            if int(raw_draft_id) == int(draft_id):
                return item
        except (TypeError, ValueError):
            continue
    return None


def ensure_submission_for_draft(order_id: int, draft_id: int, actor_user_id: int) -> SubmissionRecord:
    existing = _find_by_draft(order_id, draft_id)
    if existing is not None:
        return existing
    provider = get_provider("file")
    submission = provider.create_submission(
        order_id=order_id,
        payload={
            "provider": "file",
            "provider_config": {"drop_path": _default_drop_path(), "mode": "copy"},
            "payload": {"__draft_id": int(draft_id), "orchestrator": {}},
        },
        idempotency_key=None,
        user_id=actor_user_id,
    )
    return _with_orchestrator_meta(
        submission,
        approval_status=("pending" if settings.SUBMISSION_SOFT_APPROVAL_REQUIRED else "not_required"),
        policy_gate_status="skipped",
        policy_gate_reasons=[],
    )


def get_submission_for_draft(order_id: int, draft_id: int) -> SubmissionRecord | None:
    return _find_by_draft(order_id, draft_id)


def evaluate_policy(submission: SubmissionRecord, *, action: str) -> tuple[SubmissionRecord, PolicyGateResult]:
    gate = evaluate_submission_policy(submission, action=action)
    updated = _with_orchestrator_meta(
        submission,
        policy_gate_status=gate.status,
        policy_gate_reasons=gate.reasons,
    )
    return updated, gate


def _ensure_xml(submission: SubmissionRecord) -> SubmissionRecord:
    if "xml/IE513.xml" in set(submission.artifacts or []):
        return submission
    provider = get_provider("file")
    try:
        return provider.generate_xml(submission.id)
    except Exception as exc:
        raise SubmissionOrchestratorUnavailableError("xml_generation_failed") from exc


def _validate_declaration_prerequisites(*, draft_id: int, actor_user_id: int) -> None:
    dataset = build_declaration_dataset(draft_id=draft_id, actor_user_id=actor_user_id)
    validation = validate_declaration_dataset(dataset)
    if bool(validation.get("ok")):
        return
    errors = validation.get("errors")
    if not isinstance(errors, list):
        errors = ["declaration_invalid"]
    raise SubmissionOrchestratorValidationError(
        "declaration_invalid",
        errors=[str(item) for item in errors if isinstance(item, str)],
    )


def _ensure_bundle_local(submission: SubmissionRecord) -> SubmissionRecord:
    if "bundle/IE513.xml" in set(submission.artifacts or []):
        return submission
    try:
        xml_path = artifact_path(submission.id, "xml/IE513.xml")
        if not xml_path.exists() or not xml_path.is_file():
            raise SubmissionOrchestratorValidationError("xml_missing")
        bundle_path = artifact_path(submission.id, "bundle/IE513.xml")
        bundle_path.parent.mkdir(parents=True, exist_ok=True)
        bundle_path.write_bytes(xml_path.read_bytes())
        add_artifact(submission.id, "bundle/IE513.xml")
        return update_submission(submission.id, status="bundle_ready")
    except SubmissionOrchestratorError:
        raise
    except Exception as exc:
        raise SubmissionOrchestratorUnavailableError("bundle_prepare_failed") from exc


def orchestrate_submission(
    *,
    order_id: int,
    draft_id: int,
    actor_user_id: int,
    mode: str = "step",
) -> SubmissionRecord:
    if not bool(getattr(settings, "SUBMISSION_ORCHESTRATOR_ENABLED", True)):
        raise SubmissionOrchestratorConflictError("orchestrator_disabled")

    normalized_mode = (mode or "step").strip().lower()
    if normalized_mode not in {"step", "full"}:
        raise SubmissionOrchestratorValidationError("invalid_mode")
    from app.services.exporter_gate import reject_unbound_export
    reject_unbound_export()

    submission = ensure_submission_for_draft(order_id, draft_id, actor_user_id)
    if _approval_status_for(submission) == "rejected":
        raise SubmissionOrchestratorConflictError("approval_rejected")

    _validate_declaration_prerequisites(draft_id=draft_id, actor_user_id=actor_user_id)

    submission = _ensure_xml(submission)
    submission = _ensure_bundle_local(submission)

    if _approval_status_for(submission) not in {"approved", "not_required"}:
        submission = _with_orchestrator_meta(
            submission,
            approval_status=("pending" if settings.SUBMISSION_SOFT_APPROVAL_REQUIRED else "not_required"),
        )

    submission, gate = evaluate_policy(submission, action="export")
    if normalized_mode == "full" and not gate.allowed:
        raise SubmissionOrchestratorValidationError(
            "blocked",
            errors=[str(item) for item in gate.reasons if isinstance(item, str)] or ["policy_gate_failed"],
        )

    return submission


def approve_submission(*, submission: SubmissionRecord) -> SubmissionRecord:
    if not settings.SUBMISSION_SOFT_APPROVAL_REQUIRED:
        raise SubmissionOrchestratorConflictError("soft_approval_disabled")
    if (submission.status or "").strip().lower() != "bundle_ready":
        raise SubmissionOrchestratorConflictError("approval_not_allowed_for_status")
    return _with_orchestrator_meta(
        submission,
        approval_status="approved",
        policy_gate_status="skipped",
        policy_gate_reasons=[],
    )


def reject_submission(*, submission: SubmissionRecord) -> SubmissionRecord:
    if (submission.status or "").strip().lower() == "exported":
        raise SubmissionOrchestratorConflictError("cannot_reject_exported_submission")
    return _with_orchestrator_meta(
        submission,
        approval_status="rejected",
        policy_gate_status="skipped",
        policy_gate_reasons=[],
    )


def retry_submission(*, submission: SubmissionRecord) -> SubmissionRecord:
    if not can_retry(submission):
        raise SubmissionOrchestratorConflictError("retry_not_allowed")
    next_retry = int(submission.retry_count or 0) + 1
    updated = update_submission(
        submission.id,
        status="draft",
        error_code=None,
        error_message=None,
        retry_count=next_retry,
    )
    return _with_orchestrator_meta(
        updated,
        approval_status=("pending" if settings.SUBMISSION_SOFT_APPROVAL_REQUIRED else "not_required"),
        policy_gate_status="skipped",
        policy_gate_reasons=[],
    )
