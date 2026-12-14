from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import settings
from app.db import order_submissions_repo as repo
from app.domain.submissions.error_policy import ErrorPolicy, map_error
from app.domain.submissions.state_machine import SubmissionStateMachineError, compute_backoff_seconds
from app.integrations.customs.em_vartai_transport import TransportResult
from app.domain.submissions.state_machine import require_ordinary_submission


@dataclass(frozen=True)
class TransportOutcome:
    ok: bool
    status: str
    error_code: str | None
    retryable: bool


def _normalize_error_code(result: TransportResult) -> str | None:
    code = str(result.error_code or "").strip()
    return code or None


def _apply_retry_fields(
    *,
    policy: ErrorPolicy,
    row: Any,
    now_utc: datetime,
    error_code: str | None,
) -> None:
    current_retry = int(row.retry_count or 0) + 1
    row.retry_count = current_retry
    row.max_retries = int(row.max_retries or settings.SUBMISSION_MAX_RETRIES or 5)
    row.last_error_code = error_code
    row.last_error_detail = policy.user_message
    if policy.retryable:
        backoff = int(policy.backoff_override_seconds or compute_backoff_seconds(retry_count=max(current_retry - 1, 0), max_seconds=900))
        row.next_retry_at = now_utc + timedelta(seconds=backoff)
    else:
        row.next_retry_at = None


def apply_transport_result(
    db: Session,
    submission_id: int,
    result: TransportResult,
    *,
    provider: str = "em_vartai",
    mode: str = "dry_run",
    sync_tick_id: str | None = None,
) -> TransportOutcome:
    row = repo.get_submission_for_update(db, int(submission_id))
    if row is None:
        raise ValueError("submission_not_found")
    require_ordinary_submission(row)

    now_utc = datetime.now(timezone.utc)
    error_code = _normalize_error_code(result)

    repo.record_submission_attempt(
        db,
        submission_id=int(row.id),
        mode=mode,
        provider=provider,
        provider_ok=bool(result.ok),
        provider_error_code=error_code,
        provider_response_raw=(str(result.response_xml or "")[:2000] or error_code or "TRANSPORT_RESULT"),
        event_status=str(row.status or ""),
        event_type=("sync_inbound_message_recorded" if result.ok else "transport_error_mapped"),
    )

    if result.ok:
        target_status = "accepted" if str(result.message_type or "").upper() == "IE599" else "awaiting_response"
        try:
            updated = repo.transition_submission_status(
                db,
                submission_id=int(row.id),
                to_status=target_status,
                reason="transport_result_ok",
                provider=provider,
                details={
                    "mode": mode,
                    "sync_tick_id": sync_tick_id,
                    "message_type": result.message_type,
                    "remote_message_id": result.remote_message_id,
                    "http_status": result.http_status,
                },
            )
            updated.retry_count = 0
            updated.next_retry_at = None
            updated.last_error_code = None
            updated.last_error_detail = None
            updated.updated_at = now_utc
            db.add(updated)
            return TransportOutcome(ok=True, status=str(updated.status or target_status), error_code=None, retryable=False)
        except SubmissionStateMachineError:
            row.retry_count = 0
            row.next_retry_at = None
            row.last_error_code = None
            row.last_error_detail = None
            row.updated_at = now_utc
            db.add(row)
            return TransportOutcome(ok=True, status=str(row.status or ""), error_code=None, retryable=False)

    policy = map_error(
        provider=provider,
        error_code=error_code,
        http_status=result.http_status,
        exception_name=None,
    )
    repo.append_submission_event(
        db,
        submission_id=int(row.id),
        event_type="transport_error_mapped",
        event_status=str(row.status or ""),
        provider=provider,
        details={
            "mode": mode,
            "sync_tick_id": sync_tick_id,
            "error_code": error_code,
            "error_class": policy.error_class,
            "retryable": policy.retryable,
            "transition_to": policy.transition_to,
            "severity": policy.severity,
            "user_message": policy.user_message,
            "internal_message": policy.internal_message,
            "http_status": result.http_status,
            "message_type": result.message_type,
            "remote_message_id": result.remote_message_id,
        },
    )

    _apply_retry_fields(policy=policy, row=row, now_utc=now_utc, error_code=error_code)

    target_status = str(policy.transition_to or "failed")
    # Canonical matrix does not allow submitted -> queued; keep current lifecycle state and schedule retry.
    if target_status == "queued" and str(row.status or "") in {"submitted", "awaiting_response"}:
        row.updated_at = now_utc
        db.add(row)
        return TransportOutcome(ok=False, status=str(row.status or ""), error_code=error_code, retryable=policy.retryable)

    try:
        updated = repo.transition_submission_status(
            db,
            submission_id=int(row.id),
            to_status=target_status,
            reason="transport_result_error",
            provider=provider,
            details={
                "mode": mode,
                "sync_tick_id": sync_tick_id,
                "error_code": error_code,
                "error_class": policy.error_class,
                "retryable": policy.retryable,
                "http_status": result.http_status,
            },
        )
        updated.updated_at = now_utc
        db.add(updated)
        return TransportOutcome(
            ok=False,
            status=str(updated.status or target_status),
            error_code=error_code,
            retryable=policy.retryable,
        )
    except SubmissionStateMachineError:
        row.updated_at = now_utc
        db.add(row)
        return TransportOutcome(ok=False, status=str(row.status or ""), error_code=error_code, retryable=policy.retryable)

