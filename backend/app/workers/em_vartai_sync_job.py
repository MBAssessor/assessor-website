from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import logging
import threading
import time
from typing import Any, Callable
from uuid import uuid4

from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.order_submissions_repo import (
    advisory_unlock,
    list_submissions_for_sync,
    try_advisory_lock,
)
from app.db.session import SessionLocal
from app.domain.integrations.integration_modules_repo import get_module
from app.integrations.customs.em_vartai_outcome import apply_transport_result
from app.integrations.customs.em_vartai_transport import EmVartaiTransportClient
from app.models.order_submission import OrderSubmission
from app.db.order_submissions_repo import get_submission_for_update
from app.domain.submissions.state_machine import is_manual_test
from app.services.audit import log_event_system


logger = logging.getLogger(__name__)


def _audit_system(event_type: str, meta: dict[str, Any]) -> None:
    with SessionLocal() as db:
        try:
            log_event_system(db, event_type=event_type, meta_dict=meta)
        except Exception:
            db.rollback()


def _is_postgres(db: Session) -> bool:
    bind = db.get_bind()
    if bind is None:
        return False
    return str(bind.dialect.name).lower() == "postgresql"


def _try_lock(db: Session, *, key: int) -> bool:
    if not _is_postgres(db):
        return True
    return try_advisory_lock(db, key=key)


def _unlock(db: Session, *, key: int) -> bool:
    if not _is_postgres(db):
        return True
    return advisory_unlock(db, key=key)


def _process_item(
    *,
    db: Session,
    row: OrderSubmission,
    now_utc: datetime,
    mode: str,
    sync_tick_id: str,
    audit: Callable[[str, dict[str, Any]], None],
) -> int:
    fresh = get_submission_for_update(db, int(row.id))
    if fresh is None or is_manual_test(fresh):
        return 0
    row = fresh
    transport = EmVartaiTransportClient(db)
    request_xml = (
        f'<SyncProbe operation="pollStatus" submissionId="{row.id}" '
        f'lrn="{row.lrn or ""}" mrn="{row.mrn or ""}" timestamp="{now_utc.isoformat()}" />'
    )
    result = transport.send(
        "pollStatus",
        request_xml,
        correlation={
            "submission_id": int(row.id),
            "order_id": int(row.order_id),
            "submission_status": str(row.status or ""),
            "sync_tick_id": sync_tick_id,
            "lrn": row.lrn,
            "mrn": row.mrn,
            "force_fault": bool((int(row.id) % 2) == 0 and mode == "dry_run"),
        },
    )
    outcome = apply_transport_result(
        db,
        int(row.id),
        result,
        provider="em_vartai_sync",
        mode=mode,
        sync_tick_id=sync_tick_id,
    )
    error_code = str(outcome.error_code or "").strip() or None
    audit(
        "EM_VARTAI_SYNC_ITEM_RECORDED",
        {
            "submission_id": int(row.id),
            "order_id": int(row.order_id),
            "message_id": result.remote_message_id,
            "mode": mode,
            "message_type": result.message_type,
            "ok": outcome.ok,
            "status": outcome.status,
            "retryable": outcome.retryable,
            "error_code": error_code,
            "sync_tick_id": sync_tick_id,
        },
    )
    return 1 if outcome.ok else 0


def run_once(*, now_utc: datetime | None = None) -> dict[str, Any]:
    now = now_utc or datetime.now(timezone.utc)
    sync_enabled_env = bool(settings.EM_VARTAI_SYNC_ENABLED)
    network_enabled_env = bool(settings.EM_VARTAI_NETWORK_ENABLED)
    lock_key = int(settings.EM_VARTAI_SYNC_ADVISORY_LOCK_KEY)
    tick_id = str(uuid4())
    mode = "dry_run"
    effective_network_enabled = False
    module_enabled: bool | None = None
    module_sync_enabled: bool | None = None
    module_network_enabled: bool | None = None

    _audit_system(
        "EM_VARTAI_SYNC_TICK",
        {
            "sync_enabled_env": sync_enabled_env,
            "network_enabled_env": network_enabled_env,
            "mode": ("disabled" if not sync_enabled_env else "pending"),
            "sync_tick_id": tick_id,
        },
    )

    if not sync_enabled_env:
        return {
            "processed_count": 0,
            "mode": "disabled",
            "network_enabled": network_enabled_env,
            "sync_enabled": sync_enabled_env,
            "lock_acquired": False,
        }

    processed = 0
    lock_db = SessionLocal()
    has_lock = False
    try:
        has_lock = _try_lock(lock_db, key=lock_key)
        if not has_lock:
            _audit_system("EM_VARTAI_SYNC_LOCK_FAILED", {"lock_key": lock_key, "sync_tick_id": tick_id})
            return {
                "processed_count": 0,
                "mode": "skipped_locked",
                "network_enabled": network_enabled_env,
                "sync_enabled": sync_enabled_env,
                "lock_acquired": False,
            }

        module_state = get_module(lock_db, module_name="em_vartai")
        if module_state is not None:
            module_enabled = bool(module_state.enabled)
            module_sync_enabled = bool(module_state.sync_enabled)
            module_network_enabled = bool(module_state.network_enabled)
            if not module_enabled:
                return {
                    "processed_count": 0,
                    "mode": "disabled_db",
                    "network_enabled": False,
                    "sync_enabled": False,
                    "lock_acquired": True,
                    "module_enabled": module_enabled,
                    "module_sync_enabled": module_sync_enabled,
                    "module_network_enabled": module_network_enabled,
                }
            if not module_sync_enabled:
                return {
                    "processed_count": 0,
                    "mode": "disabled_db_sync",
                    "network_enabled": False,
                    "sync_enabled": False,
                    "lock_acquired": True,
                    "module_enabled": module_enabled,
                    "module_sync_enabled": module_sync_enabled,
                    "module_network_enabled": module_network_enabled,
                }
            effective_network_enabled = bool(network_enabled_env and module_network_enabled)
        else:
            # Backward-compatible fallback for DBs where migration 0182 is not applied yet.
            effective_network_enabled = network_enabled_env

        mode = "real_stub" if effective_network_enabled else "dry_run"

        with SessionLocal() as db:
            items = list_submissions_for_sync(
                db,
                limit=max(int(settings.EM_VARTAI_SYNC_BATCH_SIZE), 1),
                now_utc=now,
                cooldown_seconds=30,
            )
            for row in items:
                try:
                    _process_item(
                        db=db,
                        row=row,
                        now_utc=now,
                        mode=mode,
                        sync_tick_id=tick_id,
                        audit=_audit_system,
                    )
                    db.commit()
                    processed += 1
                except Exception as exc:
                    db.rollback()
                    _audit_system(
                        "EM_VARTAI_SYNC_ERROR",
                        {
                            "submission_id": int(row.id),
                            "order_id": int(row.order_id),
                            "error": f"{type(exc).__name__}:{str(exc)[:200]}",
                            "sync_tick_id": tick_id,
                        },
                    )
    finally:
        if has_lock:
            try:
                _unlock(lock_db, key=lock_key)
            except Exception:
                pass
        lock_db.close()

    return {
        "processed_count": processed,
        "mode": mode,
        "network_enabled": effective_network_enabled,
        "sync_enabled": True,
        "lock_acquired": True,
        "module_enabled": module_enabled,
        "module_sync_enabled": module_sync_enabled,
        "module_network_enabled": module_network_enabled,
    }


@dataclass
class EmVartaiSyncSchedulerHandle:
    thread: threading.Thread
    stop_event: threading.Event

    def stop(self, timeout_seconds: int = 5) -> None:
        self.stop_event.set()
        self.thread.join(timeout=timeout_seconds)


def _scheduler_loop(stop_event: threading.Event) -> None:
    interval = max(int(settings.EM_VARTAI_SYNC_INTERVAL_SECONDS), 1)
    legacy_due = 0.0
    while not stop_event.is_set():
        # Local automatic ticks must not accelerate legacy network polling.
        if time.monotonic() >= legacy_due:
            try:
                run_once()
            except Exception:
                logger.exception("em_vartai_sync_scheduler_tick_failed")
            legacy_due = time.monotonic() + interval
        if settings.BAP_AUTOMATIC_RESPONSE_READ_ENABLED:
            try:
                from app.domain.bap.automatic_response_read import run_once as run_automatic_read
                run_automatic_read()
            except Exception:
                logger.exception('automatic_response_read_tick_failed')
        remaining = max(legacy_due - time.monotonic(), 0.01)
        stop_event.wait(min(remaining, 1) if settings.BAP_AUTOMATIC_RESPONSE_READ_ENABLED else remaining)


def start_em_vartai_sync_scheduler() -> EmVartaiSyncSchedulerHandle | None:
    if not (settings.EM_VARTAI_SYNC_ENABLED or settings.BAP_AUTOMATIC_RESPONSE_READ_ENABLED):
        return None
    stop_event = threading.Event()
    thread = threading.Thread(target=_scheduler_loop, args=(stop_event,), daemon=True, name="em-vartai-sync-scheduler")
    thread.start()
    return EmVartaiSyncSchedulerHandle(thread=thread, stop_event=stop_event)
