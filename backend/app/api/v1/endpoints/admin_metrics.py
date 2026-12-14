from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging

from fastapi import APIRouter, Depends, Request
from sqlalchemy import case, func, select, text
from sqlalchemy.orm import Session

from app.alerts import maybe_raise_incident
from app.core.config import settings
from app.core.deps import get_db, require_roles
from app.db.order_submissions_repo import DEFAULT_LRN_USER_CODE
from app.models.order_submission import OrderSubmission
from app.models.user import User
from app.services.audit import log_event

router = APIRouter()
logger = logging.getLogger(__name__)


def _should_warn_failed(failed_recent: int, threshold: int) -> bool:
    return int(failed_recent) > int(threshold)


def _should_warn_lrn(last_seq: int, threshold: int) -> bool:
    return int(last_seq) > int(threshold)


@router.get("/admin/metrics/submissions")
def admin_metrics_submissions(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin")),
):
    total_submissions = int(db.execute(select(func.count(OrderSubmission.id))).scalar() or 0)
    validated_ok_count = int(
        db.execute(
            select(func.count(OrderSubmission.id)).where(OrderSubmission.status == "validated_remote_ok")
        ).scalar()
        or 0
    )
    validated_failed_count = int(
        db.execute(
            select(func.count(OrderSubmission.id)).where(OrderSubmission.status == "validated_remote_failed")
        ).scalar()
        or 0
    )
    pending_count = max(total_submissions - validated_ok_count - validated_failed_count, 0)

    rows = db.execute(
        select(
            OrderSubmission.transport,
            func.count(OrderSubmission.id).label("total"),
            func.sum(case((OrderSubmission.status == "validated_remote_ok", 1), else_=0)).label("ok_count"),
            func.sum(case((OrderSubmission.status == "validated_remote_failed", 1), else_=0)).label("failed_count"),
        ).group_by(OrderSubmission.transport)
    ).all()

    by_transport: dict[str, dict[str, int]] = {}
    for transport, total, ok_count, failed_count in rows:
        t = int(total or 0)
        ok = int(ok_count or 0)
        failed = int(failed_count or 0)
        by_transport[str(transport or "unknown")] = {
            "total": t,
            "pending": max(t - ok - failed, 0),
            "validated_ok": ok,
            "validated_failed": failed,
        }

    window_minutes = int(settings.METRICS_VALIDATED_FAILED_WINDOW_MINUTES)
    threshold = int(settings.METRICS_VALIDATED_FAILED_WARN_THRESHOLD)
    from_ts = datetime.now(timezone.utc) - timedelta(minutes=window_minutes)
    failed_recent = int(
        db.execute(
            select(func.count(OrderSubmission.id)).where(
                OrderSubmission.status == "validated_remote_failed",
                OrderSubmission.updated_at >= from_ts,
            )
        ).scalar()
        or 0
    )
    if _should_warn_failed(failed_recent, threshold):
        logger.warning(
            "metrics_warning_validated_failed_rate",
            extra={
                "failed_recent": failed_recent,
                "threshold": threshold,
                "window_minutes": window_minutes,
            },
        )
        maybe_raise_incident(
            kind="validated_failed_threshold_exceeded",
            severity="high",
            payload={
                "failed_recent": failed_recent,
                "threshold": threshold,
                "window_minutes": window_minutes,
            },
            request_id=getattr(request.state, "request_id", None),
        )

    log_event(
        db=db,
        event_type="ADMIN_METRICS_ACCESSED",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"metric": "submissions"},
    )

    return {
        "total_submissions": total_submissions,
        "pending_count": pending_count,
        "validated_ok_count": validated_ok_count,
        "validated_failed_count": validated_failed_count,
        "by_transport": by_transport,
    }


@router.get("/admin/metrics/lrn")
def admin_metrics_lrn(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles("admin")),
):
    current_year = datetime.now(timezone.utc).strftime("%y")
    current_user_code = DEFAULT_LRN_USER_CODE

    last_seq = 0
    try:
        row = db.execute(
            text(
                """
                SELECT last_seq
                FROM lrn_sequences
                WHERE year_yy = :yy AND user_code = :user_code
                """
            ),
            {"yy": current_year, "user_code": current_user_code},
        ).first()
        if row:
            last_seq = int(row[0] or 0)
    except Exception:
        # If lrn_sequences is not migrated yet, keep metrics endpoint safe.
        last_seq = 0

    total_allocated_this_year = int(
        db.execute(
            select(func.count(OrderSubmission.id)).where(OrderSubmission.lrn.like(f"{current_year}L%"))
        ).scalar()
        or 0
    )

    lrn_warn_threshold = int(settings.METRICS_LRN_WARN_THRESHOLD)
    if _should_warn_lrn(last_seq, lrn_warn_threshold):
        logger.warning(
            "metrics_warning_lrn_seq_high",
            extra={
                "year_yy": current_year,
                "user_code": current_user_code,
                "last_seq": last_seq,
                "threshold": lrn_warn_threshold,
            },
        )
        maybe_raise_incident(
            kind="lrn_threshold_exceeded",
            severity="medium",
            payload={
                "year_yy": current_year,
                "user_code": current_user_code,
                "last_seq": last_seq,
                "threshold": lrn_warn_threshold,
            },
            request_id=getattr(request.state, "request_id", None),
        )

    log_event(
        db=db,
        event_type="ADMIN_METRICS_ACCESSED",
        client_id=current_user.client_id,
        user_id=current_user.id,
        request=request,
        meta_dict={"metric": "lrn"},
    )

    return {
        "current_year": current_year,
        "current_user_code": current_user_code,
        "last_seq": last_seq,
        "total_allocated_this_year": total_allocated_this_year,
    }
