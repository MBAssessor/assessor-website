from __future__ import annotations

import logging
import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import Select, and_, func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.domain.submissions.state_machine import validate_transition, require_ordinary_submission, is_manual_test, ManualTestOnly
from app.models.order_submission import OrderSubmission
from app.services.order_submission_lifecycle import change_status

logger = logging.getLogger(__name__)


DEFAULT_LRN_COMPANY_CODE = "303317642"
DEFAULT_LRN_USER_CODE = "90"
LRN_TOTAL_LENGTH = 19


def list_by_order_id(db: Session, order_id: int) -> list[OrderSubmission]:
    stmt: Select[tuple[OrderSubmission]] = (
        select(OrderSubmission).where(OrderSubmission.order_id == order_id).order_by(OrderSubmission.id.desc())
    )
    return list(db.execute(stmt).scalars().all())


def get_by_order_and_id(db: Session, order_id: int, submission_id: int) -> OrderSubmission | None:
    stmt: Select[tuple[OrderSubmission]] = select(OrderSubmission).where(
        OrderSubmission.order_id == order_id, OrderSubmission.id == submission_id
    )
    return db.execute(stmt).scalar_one_or_none()


def get_submission(db: Session, submission_id: int) -> OrderSubmission | None:
    stmt: Select[tuple[OrderSubmission]] = select(OrderSubmission).where(OrderSubmission.id == submission_id)
    return db.execute(stmt).scalar_one_or_none()


def get_submission_for_update(db: Session, submission_id: int) -> OrderSubmission | None:
    if _is_postgres(db):
        stmt: Select[tuple[OrderSubmission]] = (
            select(OrderSubmission).where(OrderSubmission.id == submission_id).with_for_update()
        )
    else:
        stmt = select(OrderSubmission).where(OrderSubmission.id == submission_id)
    return db.execute(stmt.execution_options(populate_existing=True)).scalar_one_or_none()


def _is_postgres(db: Session) -> bool:
    bind = db.get_bind()
    if bind is None:
        return False
    return str(bind.dialect.name).lower() == "postgresql"


def ordinary_submission_filter(db: Session):
    if _is_postgres(db):
        return and_(OrderSubmission.record_submission_id.is_(None), text("NOT COALESCE(CAST(order_submissions.last_result_json AS jsonb) ? 'record_ie515_test_v1', FALSE) AND NOT COALESCE(CAST(order_submissions.last_result_json AS jsonb) ? 'bap_one_xml_v1', FALSE)"))
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == 'sqlite':
        return and_(OrderSubmission.record_submission_id.is_(None), func.json_type(OrderSubmission.last_result_json, '$.record_ie515_test_v1').is_(None), func.json_type(OrderSubmission.last_result_json, '$.bap_one_xml_v1').is_(None))
    raise ValueError('MANUAL_TEST_GUARD_DIALECT_UNSUPPORTED')


def reject_manual_intent_collision(db: Session, *, order_id: int, xml_sha256: str,
                                   idempotency_key: str | None, lrn: str | None = None) -> None:
    conditions = [OrderSubmission.sha256 == xml_sha256]
    if idempotency_key:
        conditions.append(OrderSubmission.idempotency_key == idempotency_key)
    if lrn:
        conditions.append(OrderSubmission.lrn == lrn)
    rows = db.execute(select(OrderSubmission).where(OrderSubmission.order_id == order_id,
        or_(*conditions)).execution_options(populate_existing=True).with_for_update()).scalars()
    if any(is_manual_test(row) for row in rows):
        raise ManualTestOnly()


def create_submission(
    db: Session,
    *,
    order_id: int,
    transport: str,
    status: str,
    sha256: str,
    lrn: str | None = None,
    mrn: str | None = None,
    provider_correlation_id: str | None = None,
    idempotency_key: str | None = None,
    last_error_code: str | None = None,
    last_error_detail: str | None = None,
    uploaded_at: datetime | None = None,
) -> OrderSubmission:
    if idempotency_key:
        existing_stmt: Select[tuple[OrderSubmission]] = select(OrderSubmission).where(
            OrderSubmission.order_id == order_id,
            OrderSubmission.idempotency_key == idempotency_key,
        )
        existing = db.execute(existing_stmt).scalar_one_or_none()
        if existing is not None:
            require_ordinary_submission(existing)
            return existing

    row = OrderSubmission(
        order_id=order_id,
        transport=transport,
        status=status,
        sha256=sha256,
        lrn=lrn,
        mrn=mrn,
        provider_correlation_id=provider_correlation_id,
        idempotency_key=idempotency_key,
        last_error_code=last_error_code,
        last_error_detail=last_error_detail,
        retry_count=0,
        max_retries=5,
        uploaded_at=uploaded_at,
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        # Handle TOCTOU race for (order_id, idempotency_key) unique index:
        # another concurrent request could commit first after our initial lookup.
        if idempotency_key:
            existing_stmt: Select[tuple[OrderSubmission]] = select(OrderSubmission).where(
                OrderSubmission.order_id == order_id,
                OrderSubmission.idempotency_key == idempotency_key,
            )
            existing = db.execute(existing_stmt).scalar_one_or_none()
            if existing is not None:
                require_ordinary_submission(existing)
                logger.info(
                    "order_submission.idempotency_reused",
                    extra={
                        "order_id": order_id,
                        "idempotency_key": idempotency_key,
                        "idempotency_reused": True,
                    },
                )
                return existing
        raise
    db.refresh(row)
    return row


def set_error(db: Session, submission_id: int, code: str | None, detail: str | None) -> OrderSubmission:
    row = get_submission_for_update(db, submission_id)
    if row is None:
        raise ValueError("submission_not_found")
    require_ordinary_submission(row)
    row.last_error_code = (code.strip() if isinstance(code, str) else code) or None
    row.last_error_detail = (detail.strip() if isinstance(detail, str) else detail) or None
    row.updated_at = datetime.now(timezone.utc)
    db.add(row)
    db.flush()
    db.refresh(row)
    return row


def set_provider_correlation_id(db: Session, submission_id: int, value: str | None) -> OrderSubmission:
    row = get_submission_for_update(db, submission_id)
    if row is None:
        raise ValueError("submission_not_found")
    require_ordinary_submission(row)
    row.provider_correlation_id = (value.strip() if isinstance(value, str) else value) or None
    row.updated_at = datetime.now(timezone.utc)
    db.add(row)
    db.flush()
    db.refresh(row)
    return row


def update_lrn(db: Session, row: OrderSubmission, *, lrn: str) -> OrderSubmission:
    require_ordinary_submission(row)
    row.lrn = lrn
    if not row.mrn:
        change_status(row, "lrn_attached", reason="attach_lrn")
    row.updated_at = datetime.now(timezone.utc)
    db.add(row)
    db.flush()
    db.refresh(row)
    return row


def update_mrn(db: Session, row: OrderSubmission, *, mrn: str) -> OrderSubmission:
    require_ordinary_submission(row)
    row.mrn = mrn
    change_status(row, "mrn_attached", reason="attach_mrn")
    row.updated_at = datetime.now(timezone.utc)
    db.add(row)
    db.flush()
    db.refresh(row)
    return row


def update_remote_poll_result(
    db: Session,
    row: OrderSubmission,
    *,
    validation_found: bool,
    validation_ok: bool | None,
    errors_count: int,
    tradlog2_found: bool,
) -> OrderSubmission:
    require_ordinary_submission(row)
    row.last_poll_at = datetime.now(timezone.utc)
    if validation_found:
        change_status(
            row,
            "validated_remote_ok" if bool(validation_ok) else "validated_remote_failed",
            reason="poll_remote_validation_found",
        )
    last_result = {
        "validation_found": bool(validation_found),
        "validation_ok": (bool(validation_ok) if validation_ok is not None else None),
        "errors_count": int(errors_count),
        "tradlog2_found": bool(tradlog2_found),
    }
    row.last_result_json = last_result
    row.updated_at = datetime.now(timezone.utc)
    db.add(row)
    db.flush()
    db.refresh(row)
    return row


def list_due_for_poll(db: Session, *, limit: int, now: datetime | None = None) -> list[OrderSubmission]:
    now_utc = now or datetime.now(timezone.utc)
    stmt: Select[tuple[OrderSubmission]] = (
        select(OrderSubmission)
        .where(
            ordinary_submission_filter(db),
            OrderSubmission.status.in_(["lrn_attached", "mrn_attached"]),
            or_(OrderSubmission.next_poll_at.is_(None), OrderSubmission.next_poll_at <= now_utc),
        )
        .order_by(func.coalesce(OrderSubmission.next_poll_at, OrderSubmission.created_at).asc(), OrderSubmission.id.asc())
        .limit(max(int(limit), 1))
    )
    return list(db.execute(stmt).scalars().all())


def list_submissions_for_sync(
    db: Session,
    *,
    limit: int,
    now_utc: datetime | None = None,
    cooldown_seconds: int = 30,
) -> list[OrderSubmission]:
    now = now_utc or datetime.now(timezone.utc)
    cooldown = max(int(cooldown_seconds), 0)
    cutoff = now - timedelta(seconds=cooldown)
    stmt: Select[tuple[OrderSubmission]] = (
        select(OrderSubmission)
        .where(
            ordinary_submission_filter(db),
            OrderSubmission.status == "submitted",
            or_(OrderSubmission.next_retry_at.is_(None), OrderSubmission.next_retry_at <= now),
            or_(OrderSubmission.updated_at.is_(None), OrderSubmission.updated_at <= cutoff),
        )
        .order_by(func.coalesce(OrderSubmission.updated_at, OrderSubmission.created_at).asc(), OrderSubmission.id.asc())
        .limit(max(int(limit), 1))
    )
    return list(db.execute(stmt).scalars().all())


def mark_poll_result(
    db: Session,
    row: OrderSubmission,
    *,
    now: datetime | None = None,
    validation_found: bool,
    validation_ok: bool | None,
    errors_count: int,
    tradlog2_found: bool,
    backoff_seconds: int = 0,
    error: str | None = None,
) -> OrderSubmission:
    require_ordinary_submission(row)
    now_utc = now or datetime.now(timezone.utc)
    row.last_poll_at = now_utc

    current_attempts = int(row.poll_attempts or 0)
    if error:
        row.poll_attempts = current_attempts + 1
        row.next_poll_at = now_utc + timedelta(seconds=max(int(backoff_seconds), 0))
        row.last_poll_error = str(error).strip()[:512]
    elif validation_found:
        change_status(
            row,
            "validated_remote_ok" if bool(validation_ok) else "validated_remote_failed",
            reason="scheduler_validation_found",
        )
        row.poll_attempts = 0
        row.next_poll_at = None
        row.last_poll_error = None
    else:
        row.poll_attempts = current_attempts + 1
        row.next_poll_at = now_utc + timedelta(seconds=max(int(backoff_seconds), 0))
        row.last_poll_error = None

    last_result = {
        "validation_found": bool(validation_found),
        "validation_ok": (bool(validation_ok) if validation_ok is not None else None),
        "errors_count": int(errors_count),
        "tradlog2_found": bool(tradlog2_found),
        "error": (str(error).strip()[:512] if error else None),
    }
    row.last_result_json = last_result
    row.updated_at = now_utc
    db.add(row)
    db.flush()
    db.refresh(row)
    return row


def record_submission_attempt(
    db: Session,
    *,
    submission_id: int,
    mode: str,
    provider: str,
    provider_ok: bool,
    provider_error_code: str | None = None,
    provider_response_raw: str | None = None,
    event_status: str | None = None,
    event_type: str = "attempt_recorded",
) -> dict[str, object]:
    if _is_postgres(db):
        stmt: Select[tuple[OrderSubmission]] = (
            select(OrderSubmission).where(OrderSubmission.id == submission_id).with_for_update()
        )
    else:
        stmt = select(OrderSubmission).where(OrderSubmission.id == submission_id)

    row = db.execute(stmt).scalar_one_or_none()
    if row is None:
        raise ValueError("submission_not_found")

    require_ordinary_submission(row)
    attempt_no = int(
        db.execute(
            text(
                """
                SELECT COALESCE(MAX(attempt_no), 0) + 1
                FROM order_submission_attempts
                WHERE order_submission_id = :submission_id
                """
            ),
            {"submission_id": int(submission_id)},
        ).scalar_one()
    )
    now_utc = datetime.now(timezone.utc)

    db.execute(
        text(
            """
            INSERT INTO order_submission_attempts (
                order_submission_id,
                attempt_no,
                mode,
                provider,
                provider_ok,
                provider_error_code,
                provider_response_raw,
                created_at
            ) VALUES (
                :order_submission_id,
                :attempt_no,
                :mode,
                :provider,
                :provider_ok,
                :provider_error_code,
                :provider_response_raw,
                :created_at
            )
            """
        ),
        {
            "order_submission_id": int(submission_id),
            "attempt_no": attempt_no,
            "mode": str(mode),
            "provider": str(provider),
            "provider_ok": bool(provider_ok),
            "provider_error_code": provider_error_code,
            "provider_response_raw": provider_response_raw,
            "created_at": now_utc,
        },
    )

    row.last_attempt_no = attempt_no
    row.last_attempt_at = now_utc
    row.last_provider_ok = bool(provider_ok)
    row.last_error_code = (provider_error_code if not provider_ok else None)
    row.updated_at = now_utc
    db.add(row)

    event_details = {
        "attempt_no": attempt_no,
        "mode": str(mode),
        "provider_ok": bool(provider_ok),
        "provider_error_code": provider_error_code,
    }
    if provider_response_raw:
        event_details["provider_response_raw"] = provider_response_raw

    event_details_json = json.dumps(event_details, ensure_ascii=True)
    if _is_postgres(db):
        db.execute(
            text(
                """
                INSERT INTO order_submission_events (
                    order_submission_id,
                    event_type,
                    event_status,
                    provider,
                    details_json,
                    created_at
                ) VALUES (
                    :order_submission_id,
                    :event_type,
                    :event_status,
                    :provider,
                    CAST(:details_json AS JSONB),
                    :created_at
                )
                """
            ),
            {
                "order_submission_id": int(submission_id),
                "event_type": str(event_type),
                "event_status": event_status,
                "provider": str(provider),
                "details_json": event_details_json,
                "created_at": now_utc,
            },
        )
    else:
        db.execute(
            text(
                """
                INSERT INTO order_submission_events (
                    order_submission_id,
                    event_type,
                    event_status,
                    provider,
                    details_json,
                    created_at
                ) VALUES (
                    :order_submission_id,
                    :event_type,
                    :event_status,
                    :provider,
                    :details_json,
                    :created_at
                )
                """
            ),
            {
                "order_submission_id": int(submission_id),
                "event_type": str(event_type),
                "event_status": event_status,
                "provider": str(provider),
                "details_json": event_details_json,
                "created_at": now_utc,
            },
        )

    db.flush()
    db.refresh(row)
    return {"attempt_no": attempt_no, "submission": row}


def append_submission_event(
    db: Session,
    *,
    submission_id: int,
    event_type: str,
    event_status: str | None,
    provider: str | None = None,
    details: dict[str, object] | None = None,
) -> None:
    row = get_submission(db, submission_id)
    if row is None:
        raise ValueError("submission_not_found")
    now_utc = datetime.now(timezone.utc)
    payload_json = json.dumps(details or {}, ensure_ascii=True)
    event_provider = str(provider or row.transport or "")
    if _is_postgres(db):
        db.execute(
            text(
                """
                INSERT INTO order_submission_events (
                    order_submission_id,
                    event_type,
                    event_status,
                    provider,
                    details_json,
                    created_at
                ) VALUES (
                    :order_submission_id,
                    :event_type,
                    :event_status,
                    :provider,
                    CAST(:details_json AS JSONB),
                    :created_at
                )
                """
            ),
            {
                "order_submission_id": int(submission_id),
                "event_type": str(event_type),
                "event_status": event_status,
                "provider": event_provider,
                "details_json": payload_json,
                "created_at": now_utc,
            },
        )
    else:
        db.execute(
            text(
                """
                INSERT INTO order_submission_events (
                    order_submission_id,
                    event_type,
                    event_status,
                    provider,
                    details_json,
                    created_at
                ) VALUES (
                    :order_submission_id,
                    :event_type,
                    :event_status,
                    :provider,
                    :details_json,
                    :created_at
                )
                """
            ),
            {
                "order_submission_id": int(submission_id),
                "event_type": str(event_type),
                "event_status": event_status,
                "provider": event_provider,
                "details_json": payload_json,
                "created_at": now_utc,
            },
        )


def transition_submission_status(
    db: Session,
    *,
    submission_id: int,
    to_status: str,
    reason: str,
    provider: str | None = None,
    details: dict[str, object] | None = None,
    event_type: str = "submission_status_changed",
) -> OrderSubmission:
    row = get_submission_for_update(db, submission_id)
    if row is None:
        raise ValueError("submission_not_found")

    from_status = str(row.status or "").strip()
    require_ordinary_submission(row)
    target_status = str(to_status or "").strip()
    validate_transition(from_status, target_status)

    now_utc = datetime.now(timezone.utc)
    row.status = target_status
    row.last_status_changed_at = now_utc
    row.updated_at = now_utc
    db.add(row)

    event_details: dict[str, object] = {
        "reason": str(reason),
        "from_status": from_status,
        "to_status": target_status,
    }
    if details:
        event_details.update(details)
    append_submission_event(
        db,
        submission_id=int(submission_id),
        event_type=event_type,
        event_status=target_status,
        provider=str(provider or row.transport or ""),
        details=event_details,
    )

    db.flush()
    db.refresh(row)
    return row


def try_advisory_lock(db: Session, *, key: int) -> bool:
    locked = db.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": int(key)}).scalar()
    return bool(locked)


def advisory_unlock(db: Session, *, key: int) -> bool:
    unlocked = db.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": int(key)}).scalar()
    return bool(unlocked)


def allocate_next_lrn(
    db: Session,
    *,
    company_code: str = DEFAULT_LRN_COMPANY_CODE,
    user_code: str = DEFAULT_LRN_USER_CODE,
    now: datetime | None = None,
) -> dict[str, str | int]:
    if len(company_code) != 9 or not company_code.isdigit():
        raise ValueError("invalid_company_code")
    if len(user_code) != 2 or not user_code.isdigit():
        raise ValueError("invalid_user_code")

    now_utc = now or datetime.now(timezone.utc)
    yy = now_utc.strftime("%y")
    prefix = f"{yy}L{company_code}{user_code}"
    seq_len = LRN_TOTAL_LENGTH - len(prefix)
    if seq_len <= 0:
        raise ValueError("invalid_lrn_prefix_length")

    # Cluster-safe sequence allocation via row-level lock on (year_yy, user_code).
    db.execute(
        text(
            """
            INSERT INTO lrn_sequences (year_yy, user_code, last_seq)
            VALUES (:yy, :user_code, 0)
            ON CONFLICT (year_yy, user_code) DO NOTHING
            """
        ),
        {"yy": yy, "user_code": user_code},
    )

    current_seq = db.execute(
        text(
            """
            SELECT last_seq
            FROM lrn_sequences
            WHERE year_yy = :yy AND user_code = :user_code
            """ + (" FOR UPDATE" if db.get_bind().dialect.name == "postgresql" else "")
        ),
        {"yy": yy, "user_code": user_code},
    ).scalar_one()

    next_seq = int(current_seq) + 1

    max_seq = (10**seq_len) - 1
    if next_seq > max_seq:
        raise ValueError("lrn_sequence_exhausted")

    db.execute(
        text(
            """
            UPDATE lrn_sequences
            SET last_seq = :next_seq
            WHERE year_yy = :yy AND user_code = :user_code
            """
        ),
        {"yy": yy, "user_code": user_code, "next_seq": next_seq},
    )

    lrn = f"{prefix}{str(next_seq).zfill(seq_len)}"
    return {"lrn": lrn, "yy": yy, "user_code": user_code, "seq": next_seq}
