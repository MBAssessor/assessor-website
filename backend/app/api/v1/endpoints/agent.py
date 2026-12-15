from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.client_resource_access import can_access_client
from app.core.config import settings
from app.core.deps import get_current_user, get_db
from app.core.global_mb_policy import is_designated_global_mb_admin
from app.core.security import hash_token
from app.models.user import User
from app.schemas.agent import (
    AgentDeviceOut,
    AgentJobOut,
    AgentJobPayload,
    AgentJobResultIn,
    AgentJobResultOut,
    AgentPairIn,
    AgentPairOut,
)
from app.services.audit import log_event, log_event_system

router = APIRouter()

COOKIE_NAME = "assessor_session"
SESSION_DAYS = 7


def _session_cookie_secure() -> bool:
    if settings.SESSION_COOKIE_SECURE is not None:
        return settings.SESSION_COOKIE_SECURE
    return settings.ENV.lower() == "prod"


def _role_name(current_user: User) -> str:
    return str(getattr(getattr(current_user, "role", None), "name", "") or "")


def _is_admin_or_manager(current_user: User) -> bool:
    return _role_name(current_user) in {"admin", "manager"}


def _is_client(current_user: User) -> bool:
    return _role_name(current_user) == "client"


def _require_agent_access(current_user: User) -> None:
    if not (_is_admin_or_manager(current_user) or _is_client(current_user)):
        raise HTTPException(status_code=403, detail="Forbidden")


def _device_row_to_out(row: dict) -> AgentDeviceOut:
    return AgentDeviceOut(
        id=int(row["id"]),
        user_id=int(row["user_id"]),
        client_id=int(row["client_id"]),
        device_name=str(row["device_name"]),
        is_active=bool(row["is_active"]),
        last_seen_at=row.get("last_seen_at"),
        created_at=row["created_at"],
    )


def _job_row_to_out(row: dict) -> AgentJobOut:
    raw_payload = row.get("payload_json")
    if isinstance(raw_payload, str):
        try:
            payload = json.loads(raw_payload)
        except Exception:
            payload = {}
    elif isinstance(raw_payload, dict):
        payload = raw_payload
    else:
        payload = {}
    normalized_payload = _normalize_job_payload(payload)
    payload_model = AgentJobPayload.model_validate(normalized_payload)
    return AgentJobOut(
        id=int(row["id"]),
        record_id=int(row["record_id"]),
        submission_id=int(row["submission_id"]),
        dataset_id=int(row["dataset_id"]),
        client_id=int(row["client_id"]),
        status=str(row["status"]),
        payload_json=payload_model,
        payload_hash=str(row["payload_hash"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _normalize_job_payload(raw_payload: dict | object) -> dict:
    payload: dict = raw_payload if isinstance(raw_payload, dict) else {}
    target_url = payload.get("target_url")
    if not isinstance(target_url, str) or not target_url.strip():
        target_url = None
    else:
        target_url = target_url.strip()

    timeout_raw = payload.get("timeout_seconds")
    timeout_seconds = 30
    if isinstance(timeout_raw, (int, float)):
        timeout_seconds = int(timeout_raw)
    elif isinstance(timeout_raw, str) and timeout_raw.strip().isdigit():
        timeout_seconds = int(timeout_raw.strip())
    if timeout_seconds < 1:
        timeout_seconds = 1
    if timeout_seconds > 300:
        timeout_seconds = 300

    headers_raw = payload.get("headers")
    if headers_raw is None:
        headers_raw = payload.get("request_headers")
    headers: dict[str, str] = {}
    if isinstance(headers_raw, dict):
        for key, value in headers_raw.items():
            if isinstance(key, str) and key.strip() and isinstance(value, (str, int, float, bool)):
                headers[key.strip()] = str(value)

    request_body = payload.get("body")
    if request_body is None:
        request_body = payload.get("request_body")
    if request_body is not None and not isinstance(request_body, str):
        request_body = str(request_body)

    method_raw = payload.get("method")
    if method_raw is None:
        method_raw = payload.get("request_method")
    if isinstance(method_raw, str):
        request_method = method_raw.strip().upper()
    else:
        request_method = "POST"
    if request_method not in {"POST", "GET", "PUT", "PATCH"}:
        request_method = "POST"

    verify_server_tls = payload.get("verify_server_tls", True)
    if not isinstance(verify_server_tls, bool):
        verify_server_tls = True

    allow_redirects = payload.get("allow_redirects", False)
    if not isinstance(allow_redirects, bool):
        allow_redirects = False

    return {
        "target_url": target_url,
        "method": request_method,
        "headers": headers,
        "body": request_body,
        "timeout_seconds": timeout_seconds,
        "verify_server_tls": verify_server_tls,
        "allow_redirects": allow_redirects,
    }


def _ensure_device_scope_or_404(db: Session, *, device_id: int, current_user: User) -> dict:
    row = db.execute(
        text(
            """
            SELECT id, user_id, client_id, device_name, is_active, last_seen_at, created_at
            FROM agent_devices
            WHERE id = :device_id
            """
        ),
        {"device_id": int(device_id)},
    ).mappings().first()
    if not row or not can_access_client(current_user, row["client_id"], db=db):
        raise HTTPException(status_code=404, detail="agent_device_not_found")
    return dict(row)


@router.post("/agent/pair", response_model=AgentPairOut)
def pair_agent(
    payload: AgentPairIn,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> AgentPairOut:
    code = payload.pairing_code.strip()
    now = datetime.utcnow()
    pairing = db.execute(
        text(
            """
            SELECT id, pairing_code, user_id, client_id, expires_at, used_at
            FROM agent_pairings
            WHERE pairing_code = :pairing_code
              AND expires_at > :now
              AND used_at IS NULL
            LIMIT 1
            """
        ),
        {"pairing_code": code, "now": now},
    ).mappings().first()
    if not pairing:
        raise HTTPException(status_code=401, detail="pairing_code_invalid_or_expired")

    device_name = (payload.device_name or "windows-agent").strip() or "windows-agent"
    inserted_device = db.execute(
        text(
            """
            INSERT INTO agent_devices (user_id, client_id, device_name, is_active, last_seen_at, created_at)
            VALUES (:user_id, :client_id, :device_name, TRUE, :now, :now)
            RETURNING id, user_id, client_id, device_name, is_active, last_seen_at, created_at
            """
        ),
        {
            "user_id": int(pairing["user_id"]),
            "client_id": int(pairing["client_id"]),
            "device_name": device_name,
            "now": now,
        },
    ).mappings().first()
    if not inserted_device:
        raise HTTPException(status_code=500, detail="agent_pair_failed")

    db.execute(
        text(
            """
            UPDATE agent_pairings
            SET used_at = :now, paired_device_id = :device_id
            WHERE id = :pairing_id
            """
        ),
        {"now": now, "device_id": int(inserted_device["id"]), "pairing_id": int(pairing["id"])},
    )

    token = secrets.token_urlsafe(32)
    token_hash = hash_token(token)
    expires_at = now + timedelta(days=SESSION_DAYS)
    db.execute(
        text(
            """
            INSERT INTO sessions (user_id, token_hash, created_at, expires_at)
            VALUES (:user_id, :token_hash, :created_at, :expires_at)
            """
        ),
        {
            "user_id": int(pairing["user_id"]),
            "token_hash": token_hash,
            "created_at": now,
            "expires_at": expires_at,
        },
    )
    db.commit()

    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        max_age=SESSION_DAYS * 24 * 60 * 60,
        secure=_session_cookie_secure(),
        samesite=settings.SESSION_COOKIE_SAMESITE.lower(),
        domain=settings.SESSION_COOKIE_DOMAIN,
    )
    log_event(
        db=db,
        event_type="agent.paired",
        client_id=int(pairing["client_id"]),
        user_id=int(pairing["user_id"]),
        request=request,
        meta_dict={
            "pairing_id": int(pairing["id"]),
            "device_id": int(inserted_device["id"]),
            "device_name": str(inserted_device["device_name"]),
        },
    )
    return AgentPairOut(
        paired=True,
        device_id=int(inserted_device["id"]),
        user_id=int(pairing["user_id"]),
        client_id=int(pairing["client_id"]),
        expires_at=pairing["expires_at"],
    )


@router.get("/agent/jobs/next", response_model=AgentJobOut | None)
def claim_next_agent_job(
    device_id: int = Query(..., ge=1),
    request: Request = None,  # kept optional for direct unit tests
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AgentJobOut | None:
    _require_agent_access(current_user)
    device = _ensure_device_scope_or_404(db, device_id=device_id, current_user=current_user)

    candidates = db.execute(
        text(
            """
            SELECT id, record_id, submission_id, dataset_id, client_id, status, payload_json, payload_hash, created_at, updated_at
            FROM agent_jobs
            WHERE status = 'queued'
              AND client_id = :client_id
            ORDER BY created_at ASC, id ASC
            """
        ).execution_options(stream_results=True, yield_per=64),
        {"client_id": int(device["client_id"])},
    ).mappings()
    from app.services.exporter_gate import require_agent_job_exporter
    job = None
    try:
        for candidate in candidates:
            try:
                require_agent_job_exporter(db, candidate)
            except HTTPException as exc:
                detail = exc.detail
                known_block = detail == 'agent_job_source_changed' or (
                    isinstance(detail, dict) and detail.get('reason') == 'exporter_archive_not_ready')
                if exc.status_code == 409 and known_block:
                    continue  # Preserve the blocked job; it must not starve later reads.
                raise
            job = candidate
            break
    finally:
        candidates.close()
    if job is None:
        return None

    now = datetime.utcnow()
    claimed = db.execute(
        text(
            """
            UPDATE agent_jobs
            SET status = 'claimed',
                claimed_by_device_id = :device_id,
                claimed_at = :claimed_at,
                updated_at = :updated_at
            WHERE id = :job_id AND client_id = :client_id AND status = 'queued'
            RETURNING id, record_id, submission_id, dataset_id, client_id, status, payload_json, payload_hash, created_at, updated_at
            """
        ),
        {
            "job_id": int(job["id"]),
            "client_id": int(device["client_id"]),
            "device_id": int(device["id"]),
            "claimed_at": now,
            "updated_at": now,
        },
    ).mappings().first()
    if not claimed:
        db.rollback()
        return None

    db.execute(
        text("UPDATE agent_devices SET last_seen_at = :now WHERE id = :device_id"),
        {"now": now, "device_id": int(device["id"])},
    )
    response = _job_row_to_out(dict(claimed))
    audit = dict(db=db, event_type="agent.job_claimed", client_id=int(device["client_id"]),
                 user_id=int(current_user.id),
                 meta_dict={"job_id": int(claimed["id"]), "device_id": int(device["id"])})
    try:
        if request is not None:
            log_event(request=request, **audit)
        else:
            log_event_system(**audit)
    except Exception:
        db.rollback()
        raise
    return response


@router.post("/agent/jobs/{job_id}/result", response_model=AgentJobResultOut)
def submit_agent_job_result(
    job_id: int,
    payload: AgentJobResultIn,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AgentJobResultOut:
    _require_agent_access(current_user)
    job = db.execute(
        text(
            """
            SELECT id, client_id, status
            FROM agent_jobs
            WHERE id = :job_id
            """
        ),
        {"job_id": int(job_id)},
    ).mappings().first()
    if not job or not can_access_client(current_user, job["client_id"], db=db):
        raise HTTPException(status_code=404, detail="agent_job_not_found")

    current_status = str(job["status"])
    if current_status in {"done", "failed"}:
        return AgentJobResultOut(job_id=int(job["id"]), status=current_status)
    if current_status not in {"queued", "claimed"}:
        raise HTTPException(status_code=409, detail="agent_job_not_claimable")

    now = datetime.utcnow()
    summary = {
        "http_status": payload.http_status,
        "response_sha256": payload.response_sha256,
        "response_excerpt": (
            payload.response_excerpt
            if payload.response_excerpt is not None
            else ((payload.response_xml or "")[:4096] if payload.response_xml else None)
        ),
        "error_class": payload.error_class,
        "diag_excerpt": (payload.diag_excerpt or "")[:1000] if payload.diag_excerpt else None,
        "duration_ms": payload.duration_ms,
    }
    updated = db.execute(
        text(
            """
            UPDATE agent_jobs
            SET status = :status,
                error_class = :error_class,
                result_summary_json = :result_summary_json,
                completed_at = :completed_at,
                updated_at = :updated_at
            WHERE id = :job_id AND client_id = :client_id
            RETURNING id, status, error_class, completed_at
            """
        ),
        {
            "status": payload.status,
            "error_class": payload.error_class,
            "result_summary_json": json.dumps(summary),
            "completed_at": now,
            "updated_at": now,
            "job_id": int(job_id),
            "client_id": int(job["client_id"]),
        },
    ).mappings().first()
    db.commit()
    if not updated:
        raise HTTPException(status_code=500, detail="agent_job_update_failed")

    event_type = "agent.job_completed" if payload.status == "done" else "agent.job_failed"
    log_event(
        db=db,
        event_type=event_type,
        client_id=int(job["client_id"]),
        user_id=int(current_user.id),
        request=request,
        meta_dict={"job_id": int(job_id), "error_class": payload.error_class},
    )
    return AgentJobResultOut(
        job_id=int(updated["id"]),
        status=str(updated["status"]),
        error_class=str(updated["error_class"]) if updated.get("error_class") is not None else None,
        completed_at=updated.get("completed_at"),
    )


@router.get("/agent/devices", response_model=list[AgentDeviceOut])
def list_agent_devices(
    client_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[AgentDeviceOut]:
    _require_agent_access(current_user)
    params: dict[str, object] = {}
    where: list[str] = []
    if client_id is None and not is_designated_global_mb_admin(current_user):
        client_id = current_user.client_id
        if client_id is None:
            return []
    if client_id is not None:
        if not can_access_client(current_user, client_id, db=db):
            return []
        where.append("client_id = :client_id")
        params["client_id"] = client_id

    sql = """
        SELECT id, user_id, client_id, device_name, is_active, last_seen_at, created_at
        FROM agent_devices
    """
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY COALESCE(last_seen_at, created_at) DESC, id DESC"
    rows = db.execute(text(sql), params).mappings().all()
    return [_device_row_to_out(dict(row)) for row in rows]
