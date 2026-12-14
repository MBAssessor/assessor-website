import json
import hashlib
import threading
from datetime import datetime
from typing import Any

from fastapi import Request
from sqlalchemy.orm import Session

# Ensure all FK/relationship-referenced tables exist in SQLAlchemy metadata
# (CLI/background processes may not import the whole app like FastAPI does).
try:
    import app.models.client  # noqa: F401
    import app.models.role  # noqa: F401
    import app.models.session  # noqa: F401
    import app.models.user  # noqa: F401
except Exception:
    # If the project is in a partial state, don't hard-fail here.
    pass

from app.models.audit_log import AuditLog

_AUDIT_CHAIN_LOCK = threading.Lock()


def _normalize_meta(meta_dict: dict[str, Any] | None) -> dict[str, Any]:
    raw_meta = dict(meta_dict or {})
    raw_meta.pop("_audit_hash", None)
    raw_meta.pop("_audit_prev_hash", None)
    raw_meta.pop("_audit_hash_ver", None)
    return raw_meta


def build_audit_hash_v2(
    *,
    prev_hash: str,
    event_type: str,
    client_id: int | None,
    user_id: int | None,
    ip: str | None,
    user_agent: str | None,
    created_at: datetime,
    meta_dict: dict[str, Any] | None,
) -> tuple[str, str]:
    normalized_meta = _normalize_meta(meta_dict)
    meta_json = json.dumps(normalized_meta, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    payload = {
        "prev_hash": prev_hash,
        "event_type": event_type,
        "entity_type": "audit_log",
        "entity_id": None,
        "actor_user_id": user_id,
        "created_at": created_at.replace(microsecond=0).isoformat() + "Z",
        "client_id": client_id,
        "ip": ip or "",
        "user_agent": user_agent or "",
        "meta_json": meta_json,
    }
    payload_json = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload_json.encode("utf-8")).hexdigest(), payload_json


def _meta_with_integrity(
    db: Session,
    *,
    event_type: str,
    client_id: int | None,
    user_id: int | None,
    ip: str | None,
    user_agent: str | None,
    created_at: datetime,
    meta_dict: dict[str, Any] | None,
) -> dict[str, Any]:
    raw_meta = _normalize_meta(meta_dict)

    last_row = db.query(AuditLog).order_by(AuditLog.id.desc()).first()
    prev_hash = ""
    if last_row and last_row.meta_json:
        try:
            last_meta = json.loads(last_row.meta_json)
            if isinstance(last_meta, dict):
                prev_hash = str(last_meta.get("_audit_hash") or "")
        except Exception:
            prev_hash = ""

    current_hash, payload_json = build_audit_hash_v2(
        prev_hash=prev_hash,
        event_type=event_type,
        client_id=client_id,
        user_id=user_id,
        ip=ip,
        user_agent=user_agent,
        created_at=created_at,
        meta_dict=raw_meta,
    )
    raw_meta["_audit_hash_ver"] = 2
    raw_meta["_audit_payload_v2"] = payload_json
    raw_meta["_audit_prev_hash"] = prev_hash
    raw_meta["_audit_hash"] = current_hash
    return raw_meta


def log_event(
    db: Session,
    event_type: str,
    client_id: int | None,
    user_id: int | None,
    request: Request,
    meta_dict: dict[str, Any] | None = None,
    *,
    commit: bool = True,
) -> None:
    """
    Audit logger for HTTP requests (FastAPI endpoints).
    """
    ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    with _AUDIT_CHAIN_LOCK:
        created_at = datetime.utcnow()
        integrity_meta = _meta_with_integrity(
            db,
            event_type=event_type,
            client_id=client_id,
            user_id=user_id,
            ip=ip,
            user_agent=user_agent,
            created_at=created_at,
            meta_dict=meta_dict,
        )
        meta_json = json.dumps(integrity_meta, sort_keys=True, separators=(",", ":"), ensure_ascii=False) if integrity_meta else None

        entry = AuditLog(
            ts_utc=created_at,
            event_type=event_type,
            client_id=client_id,
            user_id=user_id,
            ip=ip,
            user_agent=user_agent,
            meta_json=meta_json,
        )
        db.add(entry)
        if commit:
            db.commit()
        else:
            db.flush()


def log_event_system(
    db: Session,
    event_type: str,
    client_id: int | None = None,
    user_id: int | None = None,
    meta_dict: dict[str, Any] | None = None,
    *,
    ip: str | None = None,
    user_agent: str | None = None,
    commit: bool = True,
) -> None:
    """
    Audit logger for background/system processes (e.g., IMAP polling).
    Keeps schema consistent with AuditLog table.

    - ip/user_agent are optional; provide if known.
    - meta_dict is JSON serialized same as in log_event.
    """
    with _AUDIT_CHAIN_LOCK:
        created_at = datetime.utcnow()
        integrity_meta = _meta_with_integrity(
            db,
            event_type=event_type,
            client_id=client_id,
            user_id=user_id,
            ip=ip,
            user_agent=user_agent,
            created_at=created_at,
            meta_dict=meta_dict,
        )
        meta_json = json.dumps(integrity_meta, sort_keys=True, separators=(",", ":"), ensure_ascii=False) if integrity_meta else None

        entry = AuditLog(
            ts_utc=created_at,
            event_type=event_type,
            client_id=client_id,
            user_id=user_id,
            ip=ip,
            user_agent=user_agent,
            meta_json=meta_json,
        )
        db.add(entry)
        if commit:
            db.commit()
        else:
            db.flush()
