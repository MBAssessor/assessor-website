from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from sqlalchemy.orm import Session

from app.core.config import settings
from app.db import order_submissions_repo as repo
from app.domain.submissions.error_policy import map_error
from app.domain.submissions.state_machine import (
    compute_backoff_seconds,
)
from app.domain.submissions import order_submission_messages_repo as messages_repo
from app.models.order_submission import OrderSubmission
from app.domain.submissions.state_machine import require_ordinary_submission, ManualTestOnly
from app.services.order_submission_lifecycle import SubmissionLifecycleError, change_status


class OrchestrationError(ValueError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _as_bool(v: Any) -> bool:
    return bool(v)


def get_submission_or_raise(db: Session, submission_id: int) -> OrderSubmission:
    row = repo.get_submission_for_update(db, submission_id)
    if row is None:
        raise OrchestrationError("submission_not_found")
    try:
        require_ordinary_submission(row)
    except ManualTestOnly as exc:
        raise OrchestrationError('BAP_ONE_XML_MANUAL_ONLY') from exc
    return row


def _apply_failed_attempt_policy(
    db: Session,
    *,
    row: OrderSubmission,
    provider_error_code: str,
    provider_response_raw: str,
) -> OrderSubmission:
    current_retry = int(row.retry_count or 0)
    max_retries = int(row.max_retries or settings.SUBMISSION_MAX_RETRIES or 5)
    policy = map_error(provider=row.transport, error_code=provider_error_code)

    if policy.retryable and current_retry < max_retries:
        to_status = str(policy.transition_to or "queued")
        backoff = policy.backoff_override_seconds
        if backoff is None:
            backoff = compute_backoff_seconds(retry_count=current_retry, max_seconds=900)
    else:
        to_status = "failed" if policy.retryable else str(policy.transition_to or "failed")
        backoff = None

    row = repo.transition_submission_status(
        db,
        submission_id=row.id,
        to_status=to_status,
        reason="submit_dry_run_provider_fail",
        provider=row.transport,
        details={
            "mode": "dry_run",
            "provider_error_code": provider_error_code,
            "error_class": policy.error_class,
            "retryable": policy.retryable,
        },
    )
    row.retry_count = current_retry + 1
    row.max_retries = max_retries
    row.last_error_code = provider_error_code
    row.last_error_detail = policy.user_message
    if to_status == "queued" and backoff is not None:
        row.next_retry_at = datetime.now(timezone.utc) + timedelta(seconds=max(int(backoff), 0))
    else:
        row.next_retry_at = None
    row.updated_at = datetime.now(timezone.utc)
    db.add(row)

    repo.append_submission_event(
        db,
        submission_id=row.id,
        event_type="error_mapped",
        event_status=row.status,
        provider=row.transport,
        details={
            "error_code": provider_error_code,
            "error_class": policy.error_class,
            "retryable": policy.retryable,
            "transition_to": to_status,
            "severity": policy.severity,
            "user_message": policy.user_message,
            "internal_message": policy.internal_message,
            "backoff_override_seconds": policy.backoff_override_seconds,
            "provider_response_raw": provider_response_raw,
        },
    )
    db.flush()
    db.refresh(row)
    return row


def approve_submission(
    db: Session,
    *,
    submission_id: int,
    actor_user_id: int | None = None,
    reason: str = "approval",
    audit_hook: Callable[[str, dict[str, Any]], None] | None = None,
) -> OrderSubmission:
    row = get_submission_or_raise(db, submission_id)
    try:
        change_status(row, "ready_to_submit", reason=reason, actor_user_id=actor_user_id, audit_hook=audit_hook)
    except SubmissionLifecycleError as exc:
        raise OrchestrationError(exc.code) from exc
    db.add(row)
    db.flush()
    db.refresh(row)
    return row


def submit_dry_run(
    db: Session,
    *,
    submission_id: int,
    actor_user_id: int | None = None,
    audit_hook: Callable[[str, dict[str, Any]], None] | None = None,
) -> OrderSubmission:
    row = get_submission_or_raise(db, submission_id)
    from app.services.exporter_gate import reject_unbound_export
    reject_unbound_export()
    current_status = str(row.status or "")
    if current_status == "queued":
        locked = repo.get_submission_for_update(db, row.id)
        if locked is None:
            raise OrchestrationError("submission_not_found")
        if str(locked.status or "") != "queued":
            raise OrchestrationError("submission_not_ready_to_submit")
        row = repo.transition_submission_status(
            db,
            submission_id=locked.id,
            to_status="sending",
            reason="submit_dry_run_start",
            provider=locked.transport,
            details={"mode": "dry_run"},
        )

        transport = (row.transport or "").strip().lower()
        provider_ok = bool(settings.EMVARTAI_SOAP_ENABLED)
        if provider_ok:
            provider_error_code = None
            provider_response_raw = "DRY_RUN_SUBMITTED"
        else:
            provider_error_code = "NETWORK_DISABLED"
            provider_response_raw = "EMVARTAI_SOAP_ENABLED is false"

        messages_repo.record_submission_message(
            db,
            order_submission_id=row.id,
            direction="outbound",
            system=("em_vartai" if transport == "direct_emvartai" else transport),
            message_type="IE515",
            lrn=row.lrn,
            mrn=row.mrn,
            remote_message_id=None,
            payload_bytes=(
                f'<MockOutbound transport="{row.transport}" submission_id="{row.id}" mode="dry_run" />'
            ).encode("utf-8"),
            content_type="application/xml",
            summary={"mode": "dry_run", "status": row.status, "provider_error_code": provider_error_code},
        )
        repo.record_submission_attempt(
            db,
            submission_id=row.id,
            mode="dry_run",
            provider=row.transport,
            provider_ok=provider_ok,
            provider_error_code=provider_error_code,
            provider_response_raw=provider_response_raw,
            event_status=row.status,
        )

        if provider_ok:
            row = repo.transition_submission_status(
                db,
                submission_id=row.id,
                to_status="submitted",
                reason="submit_dry_run_provider_ok",
                provider=row.transport,
                details={"mode": "dry_run"},
            )
            row.retry_count = 0
            row.next_retry_at = None
            row.last_error_code = None
            row.updated_at = datetime.now(timezone.utc)
            db.add(row)
            db.flush()
            db.refresh(row)
            return row

        row = _apply_failed_attempt_policy(
            db,
            row=row,
            provider_error_code=provider_error_code,
            provider_response_raw=provider_response_raw,
        )
        return row

    if current_status != "ready_to_submit":
        raise OrchestrationError("submission_not_ready_to_submit")

    try:
        change_status(
            row,
            "submitting",
            reason="submit_dry_run_start",
            actor_user_id=actor_user_id,
            audit_hook=audit_hook,
        )
    except SubmissionLifecycleError as exc:
        raise OrchestrationError(exc.code) from exc

    transport = (row.transport or "").strip().lower()
    provider_response_raw: str | None = None
    if transport == "direct_emvartai":
        if not _as_bool(settings.EMVARTAI_SOAP_ENABLED):
            provider_response_raw = "EMVARTAI_SOAP_ENABLED is false"
            change_status(
                row,
                "blocked",
                reason="emvartai_disabled",
                actor_user_id=actor_user_id,
                audit_hook=audit_hook,
            )
            row = repo.set_error(db, row.id, "emvartai_disabled", provider_response_raw)
        else:
            provider_response_raw = "Direct EM-VARTAI SOAP submit methods are not implemented yet"
            change_status(
                row,
                "error",
                reason="emvartai_not_implemented",
                actor_user_id=actor_user_id,
                audit_hook=audit_hook,
            )
            row = repo.set_error(db, row.id, "emvartai_not_implemented", provider_response_raw)
    elif transport == "avilda":
        provider_response_raw = "Use existing Avilda submission path endpoint"
        change_status(
            row,
            "blocked",
            reason="avilda_submit_out_of_scope",
            actor_user_id=actor_user_id,
            audit_hook=audit_hook,
        )
        row = repo.set_error(db, row.id, "avilda_submit_out_of_scope", provider_response_raw)
    else:
        raise OrchestrationError("invalid_transport")

    system = "em_vartai" if transport == "direct_emvartai" else transport
    outbound_payload = (
        f'<MockOutbound transport="{row.transport}" submission_id="{row.id}" mode="dry_run" />'
    ).encode("utf-8")
    messages_repo.record_submission_message(
        db,
        order_submission_id=row.id,
        direction="outbound",
        system=system,
        message_type="IE515",
        lrn=row.lrn,
        mrn=row.mrn,
        remote_message_id=None,
        payload_bytes=outbound_payload,
        content_type="application/xml",
        summary={
            "mode": "dry_run",
            "status": row.status,
            "provider_error_code": row.last_error_code,
        },
    )

    inbound_payload = (
        f'<MockResponse ok="false" code="{row.last_error_code or ""}" status="{row.status}" />'
    ).encode("utf-8")
    messages_repo.record_submission_message(
        db,
        order_submission_id=row.id,
        direction="inbound",
        system=system,
        message_type="IE528",
        lrn=row.lrn,
        mrn=row.mrn,
        remote_message_id=None,
        payload_bytes=inbound_payload,
        content_type="application/xml",
        summary={
            "mode": "dry_run",
            "status": row.status,
            "provider_error_code": row.last_error_code,
        },
    )

    attempt_result = repo.record_submission_attempt(
        db,
        submission_id=row.id,
        mode="dry_run",
        provider=row.transport,
        provider_ok=False,
        provider_error_code=row.last_error_code,
        provider_response_raw=provider_response_raw,
        event_status=row.status,
    )
    row = attempt_result["submission"]
    return row
