from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable
from uuid import uuid4

from sqlalchemy.orm import Session

from app.alerts import maybe_raise_incident
from app.core.config import settings
from app.db.order_submissions_repo import (
    advisory_unlock,
    list_due_for_poll,
    mark_poll_result,
    try_advisory_lock,
    update_mrn,
)
from app.db.session import SessionLocal
from app.domain.submissions.providers.avilda_provider import AvildaProvider
from app.em_vartai_direct_provider import EmVartaiDirectProvider
from app.models.order_submission import OrderSubmission
from app.db.order_submissions_repo import get_submission_for_update
from app.domain.submissions.state_machine import is_manual_test
from app.services.audit import log_event_system
from app.workers.audit_retention_job import maybe_run_audit_retention


logger = logging.getLogger(__name__)


def compute_backoff_seconds(*, poll_attempts: int, base_seconds: int, max_seconds: int) -> int:
    base = max(int(base_seconds), 1)
    max_delay = max(int(max_seconds), base)
    attempts = max(int(poll_attempts), 0)
    delay = base * (2**attempts)
    return min(delay, max_delay)


def _provider_for_transport(transport: str):
    key = (transport or "avilda").strip().lower()
    if key == "em_vartai_direct":
        return EmVartaiDirectProvider()
    return AvildaProvider()


def _run_item(
    *,
    db: Session,
    item: OrderSubmission,
    now_utc: datetime,
    backoff_base_seconds: int,
    backoff_max_seconds: int,
    scheduler_tick_id: str,
    audit: Callable[[str, dict], None],
) -> None:
    fresh = get_submission_for_update(db, int(item.id))
    if fresh is None or is_manual_test(fresh):
        return
    item = fresh
    def _audit_status_change(prev_status: str, current_status: str, reason: str) -> None:
        if prev_status == current_status:
            return
        audit(
            "submission_status_changed",
            {
                "submission_id": item.id,
                "order_id": item.order_id,
                "from": prev_status,
                "to": current_status,
                "reason": reason,
            },
        )

    backoff_seconds = compute_backoff_seconds(
        poll_attempts=int(item.poll_attempts or 0),
        base_seconds=backoff_base_seconds,
        max_seconds=backoff_max_seconds,
    )
    provider = _provider_for_transport(str(item.transport or "avilda"))

    audit(
        "REMOTE_POLL_ITEM_STARTED",
        {
            "submission_id": item.id,
            "order_id": item.order_id,
            "transport": item.transport,
            "status": item.status,
            "poll_attempts": int(item.poll_attempts or 0),
        },
    )
    logger.info(
        "remote_poll_item_started",
        extra={
            "scheduler_tick_id": scheduler_tick_id,
            "submission_id": item.id,
            "order_id": item.order_id,
            "transport": item.transport,
            "poll_attempts": int(item.poll_attempts or 0),
            "next_poll_at": (item.next_poll_at.isoformat() if item.next_poll_at else None),
        },
    )

    try:
        mrn = (item.mrn or "").strip()
        lrn = (item.lrn or "").strip()
        if not mrn and not lrn:
            prev_status = str(item.status or "")
            mark_poll_result(
                db,
                item,
                now=now_utc,
                validation_found=False,
                validation_ok=None,
                errors_count=0,
                tradlog2_found=False,
                backoff_seconds=backoff_seconds,
                error="identifier_required",
            )
            _audit_status_change(prev_status, str(item.status or ""), "scheduler_identifier_required")
            audit("REMOTE_POLL_ITEM_ERROR", {"submission_id": item.id, "error": "identifier_required"})
            logger.warning(
                "remote_poll_item_error",
                extra={
                    "scheduler_tick_id": scheduler_tick_id,
                    "submission_id": item.id,
                    "order_id": item.order_id,
                    "transport": item.transport,
                    "poll_attempts": int(item.poll_attempts or 0),
                    "next_poll_at": (item.next_poll_at.isoformat() if item.next_poll_at else None),
                },
            )
            return

        pre_resolved_tradlog2 = None
        if not mrn:
            derived = provider.derive_mrn_from_lrn(lrn, date_hint=None, audit=audit)
            if derived is None:
                prev_status = str(item.status or "")
                mark_poll_result(
                    db,
                    item,
                    now=now_utc,
                    validation_found=False,
                    validation_ok=None,
                    errors_count=0,
                    tradlog2_found=False,
                    backoff_seconds=backoff_seconds,
                    error=None,
                )
                _audit_status_change(prev_status, str(item.status or ""), "scheduler_mrn_not_derived")
                audit("REMOTE_POLL_ITEM_NOT_FOUND", {"submission_id": item.id, "reason": "mrn_not_derived"})
                logger.info(
                    "remote_poll_item_not_found",
                    extra={
                        "scheduler_tick_id": scheduler_tick_id,
                        "submission_id": item.id,
                        "order_id": item.order_id,
                        "transport": item.transport,
                        "poll_attempts": int(item.poll_attempts or 0),
                        "next_poll_at": (item.next_poll_at.isoformat() if item.next_poll_at else None),
                    },
                )
                return
            mrn, pre_resolved_tradlog2 = derived
            prev_status = str(item.status or "")
            update_mrn(db, item, mrn=mrn)
            _audit_status_change(prev_status, str(item.status or ""), "scheduler_mrn_derived")
            audit("MRN_DERIVED_FROM_LRN", {"submission_id": item.id, "lrn": lrn, "mrn": mrn})

        validation_report = provider.poll_validate(mrn, date_hint=None, audit=audit)
        tradlog2_status = pre_resolved_tradlog2 or provider.poll_tradlog2(mrn, date_hint=None, audit=audit)
        tradlog2_found = tradlog2_status is not None and bool(tradlog2_status.found)

        if validation_report is None:
            prev_status = str(item.status or "")
            mark_poll_result(
                db,
                item,
                now=now_utc,
                validation_found=False,
                validation_ok=None,
                errors_count=0,
                tradlog2_found=tradlog2_found,
                backoff_seconds=backoff_seconds,
                error=None,
            )
            _audit_status_change(prev_status, str(item.status or ""), "scheduler_validation_not_found")
            audit(
                "REMOTE_POLL_ITEM_NOT_FOUND",
                {"submission_id": item.id, "mrn": mrn, "tradlog2_found": tradlog2_found},
            )
            logger.info(
                "remote_poll_item_not_found",
                extra={
                    "scheduler_tick_id": scheduler_tick_id,
                    "submission_id": item.id,
                    "order_id": item.order_id,
                    "transport": item.transport,
                    "poll_attempts": int(item.poll_attempts or 0),
                    "next_poll_at": (item.next_poll_at.isoformat() if item.next_poll_at else None),
                },
            )
            return

        prev_status = str(item.status or "")
        mark_poll_result(
            db,
            item,
            now=now_utc,
            validation_found=True,
            validation_ok=validation_report.ok,
            errors_count=len(validation_report.errors),
            tradlog2_found=tradlog2_found,
            backoff_seconds=0,
            error=None,
        )
        _audit_status_change(prev_status, str(item.status or ""), "scheduler_validation_found")
        audit(
            "REMOTE_POLL_ITEM_FOUND_OK" if validation_report.ok else "REMOTE_POLL_ITEM_FOUND_FAILED",
            {
                "submission_id": item.id,
                "mrn": mrn,
                "errors_count": len(validation_report.errors),
                "tradlog2_found": tradlog2_found,
            },
        )
        logger.info(
            "remote_poll_item_found",
            extra={
                "scheduler_tick_id": scheduler_tick_id,
                "submission_id": item.id,
                "order_id": item.order_id,
                "transport": item.transport,
                "poll_attempts": int(item.poll_attempts or 0),
                "next_poll_at": (item.next_poll_at.isoformat() if item.next_poll_at else None),
            },
        )
    except Exception as exc:
        prev_status = str(item.status or "")
        mark_poll_result(
            db,
            item,
            now=now_utc,
            validation_found=False,
            validation_ok=None,
            errors_count=0,
            tradlog2_found=False,
            backoff_seconds=backoff_seconds,
            error=f"{type(exc).__name__}:{exc}",
        )
        _audit_status_change(prev_status, str(item.status or ""), "scheduler_exception")
        audit(
            "REMOTE_POLL_ITEM_ERROR",
            {"submission_id": item.id, "error": f"{type(exc).__name__}:{str(exc)[:200]}"},
        )
        logger.warning(
            "remote_poll_item_error",
            extra={
                "scheduler_tick_id": scheduler_tick_id,
                "submission_id": item.id,
                "order_id": item.order_id,
                "transport": item.transport,
                "poll_attempts": int(item.poll_attempts or 0),
                "next_poll_at": (item.next_poll_at.isoformat() if item.next_poll_at else None),
            },
        )
        if int(item.poll_attempts or 0) >= int(settings.ALERT_SCHEDULER_ERROR_REPEAT_THRESHOLD):
            maybe_raise_incident(
                kind="remote_poll_repeated_error",
                severity="high",
                payload={
                    "submission_id": item.id,
                    "order_id": item.order_id,
                    "transport": item.transport,
                    "poll_attempts": int(item.poll_attempts or 0),
                    "last_poll_error": (item.last_poll_error or "")[:200],
                },
                request_id=scheduler_tick_id,
            )


def run_scheduler_tick(
    *,
    db: Session,
    batch_size: int,
    backoff_base_seconds: int,
    backoff_max_seconds: int,
    audit: Callable[[str, dict], None],
) -> int:
    now_utc = datetime.now(timezone.utc)
    tick_id = str(uuid4())
    due = list_due_for_poll(db, limit=batch_size, now=now_utc)
    logger.info(
        "remote_poll_scheduler_tick",
        extra={"scheduler_tick_id": tick_id},
    )
    audit(
        "REMOTE_POLL_SCHEDULER_TICK",
        {"due_count": len(due), "batch_size": int(batch_size), "scheduler_tick_id": tick_id},
    )
    for item in due:
        _run_item(
            db=db,
            item=item,
            now_utc=now_utc,
            backoff_base_seconds=backoff_base_seconds,
            backoff_max_seconds=backoff_max_seconds,
            scheduler_tick_id=tick_id,
            audit=audit,
        )
        db.commit()
    return len(due)


def _audit_system(event_type: str, meta: dict) -> None:
    with SessionLocal() as db:
        try:
            log_event_system(db, event_type=event_type, meta_dict=meta)
        except Exception:
            db.rollback()


@dataclass
class RemotePollSchedulerHandle:
    thread: threading.Thread
    stop_event: threading.Event

    def stop(self, timeout_seconds: int = 5) -> None:
        self.stop_event.set()
        self.thread.join(timeout=timeout_seconds)


def _scheduler_loop(stop_event: threading.Event) -> None:
    lock_key = int(settings.REMOTE_POLL_ADVISORY_LOCK_KEY)
    lock_db = SessionLocal()
    has_lock = False
    try:
        has_lock = try_advisory_lock(lock_db, key=lock_key)
        if not has_lock:
            logger.info("remote_poll_scheduler_lock_not_acquired", extra={"lock_key": lock_key})
            _audit_system("REMOTE_POLL_SCHEDULER_LOCK_FAILED", {"lock_key": lock_key})
            return

        logger.info("remote_poll_scheduler_lock_acquired", extra={"lock_key": lock_key})
        _audit_system("REMOTE_POLL_SCHEDULER_LOCK_ACQUIRED", {"lock_key": lock_key})

        interval = max(int(settings.REMOTE_POLL_SCHEDULER_INTERVAL_SECONDS), 1)
        batch_size = max(int(settings.REMOTE_POLL_SCHEDULER_BATCH_SIZE), 1)
        backoff_base = max(int(settings.REMOTE_POLL_BACKOFF_BASE_SECONDS), 1)
        backoff_max = max(int(settings.REMOTE_POLL_BACKOFF_MAX_SECONDS), backoff_base)

        while not stop_event.is_set():
            with SessionLocal() as db:
                run_scheduler_tick(
                    db=db,
                    batch_size=batch_size,
                    backoff_base_seconds=backoff_base,
                    backoff_max_seconds=backoff_max,
                    audit=_audit_system,
                )
                maybe_run_audit_retention(
                    db=db,
                    now_utc=datetime.now(timezone.utc),
                    audit=_audit_system,
                )
            stop_event.wait(interval)
    finally:
        if has_lock:
            try:
                advisory_unlock(lock_db, key=lock_key)
            except Exception:
                pass
        lock_db.close()


def start_remote_poll_scheduler() -> RemotePollSchedulerHandle | None:
    if not settings.REMOTE_POLL_SCHEDULER_ENABLED:
        return None
    stop_event = threading.Event()
    thread = threading.Thread(target=_scheduler_loop, args=(stop_event,), daemon=True, name="remote-poll-scheduler")
    thread.start()
    return RemotePollSchedulerHandle(thread=thread, stop_event=stop_event)
