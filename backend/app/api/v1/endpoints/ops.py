from __future__ import annotations

import json
import hashlib
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.deps import get_db, require_roles
from app.models.audit_log import AuditLog
from app.models.billing_event import BillingEvent
from app.services.ops_runtime import get_workers_heartbeat
from app.services.audit import build_audit_hash_v2

router = APIRouter()


def public_readiness():
    from app.db.session import SessionLocal

    with SessionLocal() as db:
        ok, _ = run_readiness_checks(db)
    if ok:
        return {"status": "ready"}
    return JSONResponse(status_code=503, content={"status": "not_ready"})


@router.get("/ops/version")
def ops_version(
    _current_user=Depends(require_roles("admin", "manager")),
):
    return {
        "git_sha": settings.APP_GIT_SHA,
        "build_time": settings.APP_BUILD_TIME,
        "env": settings.ENV,
    }


@router.get("/ops/workers")
def workers_status(
    _current_user=Depends(require_roles("admin", "manager")),
):
    now = datetime.now(timezone.utc)
    stale_after = int(settings.WORKER_HEARTBEAT_STALE_SECONDS)

    raw = get_workers_heartbeat()
    items: list[dict] = []
    for worker_name, info in raw.items():
        last = info.get("last_heartbeat")
        parsed = None
        if isinstance(last, str):
            try:
                parsed = datetime.fromisoformat(last.replace("Z", "+00:00"))
            except Exception:
                parsed = None
        state = str(info.get("status") or "unknown")
        if parsed:
            age = int((now - parsed).total_seconds())
            if age > stale_after and state not in {"stopped"}:
                state = "stale"
        else:
            age = None

        items.append(
            {
                "worker_name": worker_name,
                "last_heartbeat": last,
                "status": state,
                "age_seconds": age,
                "details": info.get("details") or {},
            }
        )

    return {"workers": sorted(items, key=lambda x: x["worker_name"])}


@router.get("/ops/audit-sanity")
def audit_sanity(
    db: Session = Depends(get_db),
    _current_user=Depends(require_roles("admin", "manager")),
):
    billing_ids = [row[0] for row in db.execute(select(BillingEvent.id)).all()]
    missing_billing_audit = 0
    for bid in billing_ids:
        like1 = f'%\"billing_event_id\": {int(bid)}%'
        row = db.execute(
            select(AuditLog.id).where(
                AuditLog.event_type.in_(["billing_event_created", "billing_event.create_auto"]),
                AuditLog.meta_json.like(like1),
            ).limit(1)
        ).first()
        if not row:
            missing_billing_audit += 1

    reused_rows = db.execute(
        select(AuditLog.meta_json).where(AuditLog.event_type == "accounting_export_reused")
    ).all()
    created_rows = db.execute(
        select(AuditLog.meta_json).where(AuditLog.event_type == "accounting_export_created")
    ).all()

    created_ids = set()
    for (meta_json,) in created_rows:
        try:
            meta = json.loads(meta_json or "{}")
            if meta.get("export_id"):
                created_ids.add(str(meta["export_id"]))
        except Exception:
            continue

    exports_without_audit = 0
    for (meta_json,) in reused_rows:
        try:
            meta = json.loads(meta_json or "{}")
            export_id = str(meta.get("export_id") or "")
            if export_id and export_id not in created_ids:
                exports_without_audit += 1
        except Exception:
            exports_without_audit += 1

    return {
        "billing_events_without_audit": missing_billing_audit,
        "exports_without_audit": exports_without_audit,
        "ok": missing_billing_audit == 0 and exports_without_audit == 0,
    }


@router.get("/ops/audit-integrity")
def audit_integrity(
    db: Session = Depends(get_db),
    _current_user=Depends(require_roles("admin", "manager")),
):
    rows = db.execute(select(AuditLog).order_by(AuditLog.id.asc())).scalars().all()
    prev_hash = ""
    seen_hashes: set[str] = set()
    first_v2_seen = False

    checked = 0
    broken = 0
    checked_v1 = 0
    checked_v2 = 0
    broken_v1 = 0
    broken_v2 = 0  # fatal: hash mismatch
    warnings_v2_prev_missing = 0
    first_broken_v1: dict | None = None
    first_broken_v2: dict | None = None
    first_warning_v2_prev_missing: dict | None = None

    for row in rows:
        meta = {}
        if row.meta_json:
            try:
                parsed = json.loads(row.meta_json)
                if isinstance(parsed, dict):
                    meta = parsed
            except Exception:
                meta = {}

        stored_hash = str(meta.get("_audit_hash") or "")
        stored_prev = str(meta.get("_audit_prev_hash") or "")
        hash_ver = int(meta.get("_audit_hash_ver") or 1)
        if not stored_hash:
            continue

        bare_meta = dict(meta)
        bare_meta.pop("_audit_hash", None)
        bare_meta.pop("_audit_prev_hash", None)
        bare_meta.pop("_audit_hash_ver", None)

        if hash_ver >= 2:
            checked_v2 += 1
            payload_json = meta.get("_audit_payload_v2")
            if isinstance(payload_json, str) and payload_json:
                expected_hash = hashlib.sha256(payload_json.encode("utf-8")).hexdigest()
            else:
                created_at = row.ts_utc
                expected_hash, _ = build_audit_hash_v2(
                    prev_hash=stored_prev,
                    event_type=row.event_type,
                    client_id=row.client_id,
                    user_id=row.user_id,
                    ip=row.ip,
                    user_agent=row.user_agent,
                    created_at=created_at,
                    meta_dict=bare_meta,
                )
            is_broken = False
            is_warning_prev_missing = False
            reason = ""
            if expected_hash != stored_hash:
                is_broken = True
                reason = "hash_mismatch"
            else:
                if first_v2_seen:
                    if (not stored_prev) or (stored_prev not in seen_hashes):
                        is_warning_prev_missing = True
                        reason = "prev_hash_missing"
                else:
                    # First v2 row is chain start for v2 validation.
                    first_v2_seen = True
        else:
            checked_v1 += 1
            payload = (
                f"{prev_hash}|{row.event_type}|{row.client_id}|{row.user_id}|{row.ip or ''}|{row.user_agent or ''}|"
                f"{json.dumps(bare_meta, sort_keys=True, ensure_ascii=False)}"
            )
            expected_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()
            is_broken = stored_prev != prev_hash or stored_hash != expected_hash
            reason = "legacy_chain_mismatch"
        checked += 1
        if is_broken:
            broken += 1
            if hash_ver >= 2:
                broken_v2 += 1
                if first_broken_v2 is None:
                    first_broken_v2 = {
                        "id": row.id,
                        "hash_ver": hash_ver,
                        "reason": reason,
                        "expected_prev_hash": "(exists in prior hashes)" if first_v2_seen else prev_hash,
                        "actual_prev_hash": stored_prev,
                        "expected_hash": expected_hash,
                        "actual_hash": stored_hash,
                    }
            else:
                broken_v1 += 1
                if first_broken_v1 is None:
                    first_broken_v1 = {
                        "id": row.id,
                        "hash_ver": hash_ver,
                        "reason": reason,
                        "expected_prev_hash": prev_hash,
                        "actual_prev_hash": stored_prev,
                        "expected_hash": expected_hash,
                        "actual_hash": stored_hash,
                    }
        elif hash_ver >= 2 and is_warning_prev_missing:
            warnings_v2_prev_missing += 1
            if first_warning_v2_prev_missing is None:
                first_warning_v2_prev_missing = {
                    "id": row.id,
                    "hash_ver": hash_ver,
                    "reason": "prev_hash_missing",
                    "expected_prev_hash": "(exists in prior hashes)",
                    "actual_prev_hash": stored_prev,
                    "expected_hash": expected_hash,
                    "actual_hash": stored_hash,
                }
        prev_hash = stored_hash
        seen_hashes.add(stored_hash)

    first_broken = None
    if first_broken_v1 and first_broken_v2:
        first_broken = first_broken_v1 if int(first_broken_v1["id"]) < int(first_broken_v2["id"]) else first_broken_v2
    elif first_broken_v1:
        first_broken = first_broken_v1
    elif first_broken_v2:
        first_broken = first_broken_v2

    return {
        # v2 is the active chain; v1 is legacy diagnostic only.
        "ok": broken_v2 == 0,
        "checked_entries": checked,
        "broken_entries": broken,
        "checked_entries_v1": checked_v1,
        "checked_entries_v2": checked_v2,
        "broken_entries_v1": broken_v1,
        "broken_entries_v2": broken_v2,
        "warnings_v2_prev_missing": warnings_v2_prev_missing,
        "first_broken": first_broken,
        "first_broken_v1": first_broken_v1,
        "first_broken_v2": first_broken_v2,
        "first_warning_v2_prev_missing": first_warning_v2_prev_missing,
        "first_broken_id": first_broken["id"] if first_broken else None,
        "expected_prev_hash": first_broken["expected_prev_hash"] if first_broken else None,
        "actual_prev_hash": first_broken["actual_prev_hash"] if first_broken else None,
        "expected_hash": first_broken["expected_hash"] if first_broken else None,
        "actual_hash": first_broken["actual_hash"] if first_broken else None,
        "first_broken_hash_ver": first_broken["hash_ver"] if first_broken else None,
        "last_hash": prev_hash or None,
    }


def run_readiness_checks(db: Session) -> tuple[bool, dict]:
    details: dict = {
        "db": {"ok": False},
        "storage": {"ok": False},
        "imap_poller": {"ok": True, "reason": "no heartbeat yet"},
    }
    ok = True

    try:
        db.execute(text("SELECT 1"))
        details["db"] = {"ok": True}
    except Exception as exc:
        ok = False
        details["db"] = {"ok": False, "reason": str(exc)}

    try:
        runtime_dir = Path(__file__).resolve().parents[4] / "storage" / "runtime"
        runtime_dir.mkdir(parents=True, exist_ok=True)
        tmp = runtime_dir / ".readiness_check"
        tmp.write_text("ok", encoding="utf-8")
        _ = tmp.read_text(encoding="utf-8")
        tmp.unlink(missing_ok=True)
        details["storage"] = {"ok": True, "path": str(runtime_dir)}
    except Exception as exc:
        ok = False
        details["storage"] = {"ok": False, "reason": str(exc)}

    try:
        workers = get_workers_heartbeat()
        hb = workers.get("imap_poller")
        if hb and hb.get("last_heartbeat"):
            last = datetime.fromisoformat(str(hb["last_heartbeat"]).replace("Z", "+00:00"))
            age = int((datetime.now(timezone.utc) - last).total_seconds())
            stale_after = int(settings.WORKER_HEARTBEAT_STALE_SECONDS)
            is_ok = age <= stale_after or str(hb.get("status")) in {"stopped"}
            details["imap_poller"] = {
                "ok": is_ok,
                "last_heartbeat": hb.get("last_heartbeat"),
                "age_seconds": age,
                "status": hb.get("status"),
            }
            if not is_ok:
                ok = False
        elif hb:
            details["imap_poller"] = {"ok": False, "reason": "heartbeat_missing_timestamp"}
            ok = False
    except Exception as exc:
        details["imap_poller"] = {"ok": False, "reason": str(exc)}
        ok = False

    return ok, details
