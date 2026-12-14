from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

from app.core.config import settings
from app.db.session import SessionLocal
from app.services.audit import log_event_system
from app.services.email import send_email_smtp


logger = logging.getLogger(__name__)
_DEDUP_LOCK = threading.Lock()
_INCIDENT_CACHE: dict[str, datetime] = {}


def _cleanup_cache(now_utc: datetime, window_minutes: int) -> None:
    cutoff = now_utc - timedelta(minutes=max(int(window_minutes), 1))
    stale = [k for k, ts in _INCIDENT_CACHE.items() if ts < cutoff]
    for k in stale:
        _INCIDENT_CACHE.pop(k, None)


def _dedup_key(kind: str, severity: str, payload: dict[str, Any]) -> str:
    submission_id = payload.get("submission_id")
    order_id = payload.get("order_id")
    transport = payload.get("transport")
    return f"{kind}|{severity}|{submission_id}|{order_id}|{transport}"


def maybe_send_email(subject: str, body: str) -> bool:
    if not settings.ALERT_EMAIL_ENABLED:
        return False

    to_email = (settings.ALERT_EMAIL_TO or "").strip()
    if not to_email:
        raise ValueError("alert_email_to_required")

    result = send_email_smtp(
        smtp_host=settings.SMTP_HOST,
        smtp_port=int(settings.SMTP_PORT),
        smtp_user=settings.SMTP_USER,
        smtp_password=settings.SMTP_PASSWORD,
        mail_from=(settings.SMTP_FROM or settings.SMTP_USER),
        mail_to=to_email,
        subject=subject,
        body=body,
    )
    if not result.ok:
        logger.warning("incident_alert_email_failed", extra={"to_email": to_email, "error": result.error})
    return bool(result.ok)


def raise_incident(kind: str, severity: str, payload: dict[str, Any], request_id: str | None = None) -> None:
    meta = {
        "kind": str(kind),
        "severity": str(severity),
        "request_id": request_id,
        "payload": payload,
        "raised_at": datetime.now(timezone.utc).isoformat(),
    }

    logger.warning(
        "incident_raised",
        extra={
            "request_id": request_id,
            "order_id": payload.get("order_id"),
            "submission_id": payload.get("submission_id"),
            "transport": payload.get("transport"),
        },
    )

    with SessionLocal() as db:
        try:
            log_event_system(db=db, event_type="INCIDENT_RAISED", meta_dict=meta)
        except Exception:
            db.rollback()

    if settings.ALERT_EMAIL_ENABLED:
        subject = f"[Web Assessor] Incident: {kind} ({severity})"
        body = f"kind={kind}\nseverity={severity}\nrequest_id={request_id}\npayload={payload}"
        maybe_send_email(subject, body)


def maybe_raise_incident(kind: str, severity: str, payload: dict[str, Any], request_id: str | None = None) -> bool:
    if not settings.ALERTS_ENABLED:
        return False

    now_utc = datetime.now(timezone.utc)
    window_minutes = int(settings.ALERT_DEDUP_WINDOW_MINUTES)
    dedup = _dedup_key(kind, severity, payload)

    with _DEDUP_LOCK:
        _cleanup_cache(now_utc, window_minutes)
        if dedup in _INCIDENT_CACHE:
            return False
        _INCIDENT_CACHE[dedup] = now_utc

    raise_incident(kind=kind, severity=severity, payload=payload, request_id=request_id)
    return True
