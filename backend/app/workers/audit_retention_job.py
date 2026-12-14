from __future__ import annotations

from datetime import datetime, timedelta, timezone
import gzip
import json
import logging
from pathlib import Path
from typing import Callable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.order_submissions_repo import advisory_unlock, try_advisory_lock
from app.models.audit_log import AuditLog


logger = logging.getLogger(__name__)

_RETENTION_RUN_EVENTS = {
    "AUDIT_RETENTION_DRY_RUN",
    "AUDIT_RETENTION_ARCHIVED",
    "AUDIT_RETENTION_DELETED",
    "AUDIT_RETENTION_FAILED",
}


def _is_retention_window(now_utc: datetime, run_hour: int) -> bool:
    hour = max(0, min(int(run_hour), 23))
    return int(now_utc.hour) == hour


def _has_retention_run_today(db: Session, now_utc: datetime) -> bool:
    day_start = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
    count = int(
        db.execute(
            select(func.count(AuditLog.id)).where(
                AuditLog.event_type.in_(_RETENTION_RUN_EVENTS),
                AuditLog.ts_utc >= day_start,
            )
        ).scalar()
        or 0
    )
    return count > 0


def _count_old_rows(db: Session, cutoff_utc: datetime) -> int:
    return int(
        db.execute(select(func.count(AuditLog.id)).where(AuditLog.ts_utc < cutoff_utc)).scalar()
        or 0
    )


def _archive_old_rows(
    db: Session,
    *,
    cutoff_utc: datetime,
    batch_size: int,
    archive_dir: Path,
    now_utc: datetime,
) -> tuple[Path, int]:
    archive_dir.mkdir(parents=True, exist_ok=True)
    archive_path = archive_dir / f"audit_{now_utc.strftime('%Y%m%d_%H%M%S')}_ndjson.gz"

    written = 0
    last_id = 0
    limit = max(int(batch_size), 1)
    with gzip.open(archive_path, "wt", encoding="utf-8", newline="\n") as gz:
        while True:
            rows = db.execute(
                select(AuditLog)
                .where(AuditLog.ts_utc < cutoff_utc, AuditLog.id > last_id)
                .order_by(AuditLog.id.asc())
                .limit(limit)
            ).scalars().all()
            if not rows:
                break
            for row in rows:
                payload = {
                    "id": row.id,
                    "ts_utc": row.ts_utc.isoformat() if row.ts_utc else None,
                    "event_type": row.event_type,
                    "client_id": row.client_id,
                    "user_id": row.user_id,
                    "ip": row.ip,
                    "user_agent": row.user_agent,
                    "meta_json": row.meta_json,
                }
                gz.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n")
                written += 1
                last_id = int(row.id)
    return archive_path, written


def _delete_old_rows(db: Session, *, cutoff_utc: datetime, batch_size: int) -> int:
    total_deleted = 0
    limit = max(int(batch_size), 1)
    while True:
        ids = db.execute(
            select(AuditLog.id).where(AuditLog.ts_utc < cutoff_utc).order_by(AuditLog.id.asc()).limit(limit)
        ).scalars().all()
        if not ids:
            break
        deleted = db.query(AuditLog).filter(AuditLog.id.in_(ids)).delete(synchronize_session=False)
        db.commit()
        total_deleted += int(deleted or 0)
        if deleted == 0:
            break
    return total_deleted


def run_audit_retention(
    *,
    db: Session,
    now_utc: datetime,
    retention_days: int,
    dry_run: bool,
    batch_size: int,
    archive_dir: str,
    audit: Callable[[str, dict], None],
) -> dict[str, object]:
    cutoff_utc = now_utc - timedelta(days=max(int(retention_days), 1))
    candidates = _count_old_rows(db, cutoff_utc)

    if dry_run:
        logger.info(
            "audit_retention_dry_run",
            extra={"cutoff": cutoff_utc.isoformat(), "candidate_count": candidates},
        )
        audit(
            "AUDIT_RETENTION_DRY_RUN",
            {"cutoff": cutoff_utc.isoformat(), "candidate_count": candidates},
        )
        return {"mode": "dry_run", "cutoff": cutoff_utc.isoformat(), "candidate_count": candidates}

    archive_path, archived_count = _archive_old_rows(
        db,
        cutoff_utc=cutoff_utc,
        batch_size=batch_size,
        archive_dir=Path(archive_dir),
        now_utc=now_utc,
    )
    audit(
        "AUDIT_RETENTION_ARCHIVED",
        {
            "cutoff": cutoff_utc.isoformat(),
            "archive_path": str(archive_path),
            "archived_count": archived_count,
        },
    )

    deleted_count = _delete_old_rows(db, cutoff_utc=cutoff_utc, batch_size=batch_size)
    audit(
        "AUDIT_RETENTION_DELETED",
        {
            "cutoff": cutoff_utc.isoformat(),
            "deleted_count": deleted_count,
            "archive_path": str(archive_path),
        },
    )
    logger.info(
        "audit_retention_completed",
        extra={
            "cutoff": cutoff_utc.isoformat(),
            "archive_path": str(archive_path),
            "archived_count": archived_count,
            "deleted_count": deleted_count,
        },
    )
    return {
        "mode": "delete",
        "cutoff": cutoff_utc.isoformat(),
        "archive_path": str(archive_path),
        "archived_count": archived_count,
        "deleted_count": deleted_count,
    }


def maybe_run_audit_retention(
    *,
    db: Session,
    now_utc: datetime,
    audit: Callable[[str, dict], None],
) -> dict[str, object]:
    if not settings.AUDIT_RETENTION_ENABLED:
        return {"ran": False, "reason": "disabled"}
    if not _is_retention_window(now_utc, int(settings.AUDIT_RETENTION_RUN_HOUR)):
        return {"ran": False, "reason": "outside_window"}

    lock_key = int(settings.AUDIT_RETENTION_ADVISORY_LOCK_KEY)
    has_lock = try_advisory_lock(db, key=lock_key)
    if not has_lock:
        return {"ran": False, "reason": "lock_not_acquired"}

    try:
        if _has_retention_run_today(db, now_utc):
            return {"ran": False, "reason": "already_ran_today"}
        result = run_audit_retention(
            db=db,
            now_utc=now_utc,
            retention_days=int(settings.AUDIT_RETENTION_DAYS),
            dry_run=bool(settings.AUDIT_RETENTION_DRY_RUN),
            batch_size=int(settings.AUDIT_RETENTION_BATCH_SIZE),
            archive_dir=str(settings.AUDIT_ARCHIVE_DIR),
            audit=audit,
        )
        return {"ran": True, "result": result}
    except Exception as exc:
        logger.exception("audit_retention_failed")
        audit(
            "AUDIT_RETENTION_FAILED",
            {"error": f"{type(exc).__name__}:{str(exc)[:200]}"},
        )
        db.rollback()
        return {"ran": False, "reason": "failed", "error": f"{type(exc).__name__}:{str(exc)[:200]}"}
    finally:
        try:
            advisory_unlock(db, key=lock_key)
        except Exception:
            pass
