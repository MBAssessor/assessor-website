from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any
from uuid import uuid4


ALLOWED_STATES = {
    "submitted_pending_mrn",
    "lrn_attached",
    "mrn_attached",
    "validated_remote_ok",
    "validated_remote_failed",
}

DEFAULT_LRN_COMPANY_CODE = "303317642"
DEFAULT_LRN_USER_CODE = "90"
LRN_TOTAL_LENGTH = 19


def _meta(data_json: dict[str, Any]) -> dict[str, Any]:
    meta = data_json.get("meta")
    if not isinstance(meta, dict):
        meta = {}
        data_json["meta"] = meta
    return meta


def _attempts(data_json: dict[str, Any]) -> list[dict[str, Any]]:
    meta = _meta(data_json)
    attempts = meta.get("submission_attempts")
    if not isinstance(attempts, list):
        attempts = []
        meta["submission_attempts"] = attempts
    return attempts


def list_attempts(data_json: dict[str, Any]) -> list[dict[str, Any]]:
    return deepcopy(_attempts(data_json))


def _declarations_dir() -> Path:
    backend_root = Path(__file__).resolve().parents[2]
    return backend_root / "storage" / "declarations"


def collect_existing_lrns_from_storage() -> set[str]:
    used: set[str] = set()
    base = _declarations_dir()
    if not base.exists():
        return used
    for p in base.glob("order_*.json"):
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        payload = raw.get("data_json") if isinstance(raw, dict) and "data_json" in raw else raw
        if not isinstance(payload, dict):
            continue
        attempts = (((payload.get("meta") or {}) if isinstance(payload.get("meta"), dict) else {}).get("submission_attempts"))
        if not isinstance(attempts, list):
            continue
        for item in attempts:
            if not isinstance(item, dict):
                continue
            lrn = (item.get("lrn") or "").strip()
            if lrn:
                used.add(lrn)
    return used


def _next_lrn_sequence(
    data_json: dict[str, Any],
    *,
    yy: str,
    user_code: str,
) -> int:
    meta = _meta(data_json)
    state = meta.get("lrn_next_seq")
    if not isinstance(state, dict):
        return 1
    if str(state.get("yy") or "") != yy:
        return 1
    if str(state.get("user_code") or "") != user_code:
        return 1
    try:
        nxt = int(state.get("next") or 1)
    except (TypeError, ValueError):
        return 1
    return nxt if nxt > 0 else 1


def _set_next_lrn_sequence(
    data_json: dict[str, Any],
    *,
    yy: str,
    user_code: str,
    next_seq: int,
) -> None:
    meta = _meta(data_json)
    meta["lrn_next_seq"] = {"yy": yy, "user_code": user_code, "next": int(next_seq)}


def generate_auto_lrn(
    data_json: dict[str, Any],
    *,
    now: datetime | None = None,
    company_code: str = DEFAULT_LRN_COMPANY_CODE,
    user_code: str = DEFAULT_LRN_USER_CODE,
    existing_lrns: set[str] | None = None,
) -> dict[str, Any]:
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

    used = set(existing_lrns or set())
    for attempt in _attempts(data_json):
        lrn = (attempt.get("lrn") or "").strip()
        if lrn:
            used.add(lrn)

    seq = _next_lrn_sequence(data_json, yy=yy, user_code=user_code)
    max_seq = (10**seq_len) - 1

    while seq <= max_seq:
        lrn = f"{prefix}{str(seq).zfill(seq_len)}"
        if lrn not in used:
            _set_next_lrn_sequence(data_json, yy=yy, user_code=user_code, next_seq=seq + 1)
            return {"lrn": lrn, "yy": yy, "user_code": user_code, "seq": seq}
        seq += 1

    raise ValueError("lrn_sequence_exhausted")


def ensure_lrn(
    data_json: dict[str, Any],
    *,
    current_lrn: str | None,
    now: datetime | None = None,
    company_code: str = DEFAULT_LRN_COMPANY_CODE,
    user_code: str = DEFAULT_LRN_USER_CODE,
    existing_lrns: set[str] | None = None,
) -> dict[str, Any]:
    clean = (current_lrn or "").strip()
    if clean:
        return {
            "lrn": clean,
            "generated": False,
            "yy": None,
            "user_code": user_code,
            "seq": None,
        }
    generated = generate_auto_lrn(
        data_json,
        now=now,
        company_code=company_code,
        user_code=user_code,
        existing_lrns=existing_lrns,
    )
    return {"generated": True, **generated}


def create_avilda_attempt(
    data_json: dict[str, Any],
    *,
    sha256: str,
    uploaded_at: str | None = None,
    lrn: str | None = None,
    mrn: str | None = None,
    date_hint: str | None = None,
) -> dict[str, Any]:
    attempts = _attempts(data_json)
    attempt = {
        "attempt_id": str(uuid4()),
        "transport": "avilda",
        "status": "submitted_pending_mrn",
        "uploaded_at": uploaded_at or datetime.now(timezone.utc).isoformat(),
        "sha256": str(sha256),
        "lrn": lrn,
        "mrn": mrn,
        "date_hint": date_hint,
        "last_poll_at": None,
        "last_poll_result": None,
    }
    attempts.append(attempt)
    return deepcopy(attempt)


def find_attempt(data_json: dict[str, Any], attempt_id: str) -> dict[str, Any] | None:
    for item in _attempts(data_json):
        if str(item.get("attempt_id")) == str(attempt_id):
            return item
    return None


def attach_mrn(
    data_json: dict[str, Any],
    *,
    attempt_id: str,
    mrn: str,
    date_hint: str | None = None,
) -> dict[str, Any]:
    attempt = find_attempt(data_json, attempt_id)
    if attempt is None:
        raise KeyError("attempt_not_found")
    clean = (mrn or "").strip()
    if not clean:
        raise ValueError("mrn_required")
    if len(clean) > 64:
        raise ValueError("mrn_too_long")
    attempt["mrn"] = clean
    attempt["date_hint"] = date_hint
    attempt["status"] = "mrn_attached"
    return deepcopy(attempt)


def attach_lrn(
    data_json: dict[str, Any],
    *,
    attempt_id: str,
    lrn: str,
    date_hint: str | None = None,
) -> dict[str, Any]:
    attempt = find_attempt(data_json, attempt_id)
    if attempt is None:
        raise KeyError("attempt_not_found")
    clean = (lrn or "").strip()
    if not clean:
        raise ValueError("lrn_required")
    if len(clean) > 64:
        raise ValueError("lrn_too_long")
    attempt["lrn"] = clean
    attempt["date_hint"] = date_hint
    if not attempt.get("mrn"):
        attempt["status"] = "lrn_attached"
    return deepcopy(attempt)


def apply_remote_poll_result(
    data_json: dict[str, Any],
    *,
    attempt_id: str,
    validation_found: bool,
    validation_ok: bool | None,
    errors_count: int = 0,
    tradlog2_found: bool = False,
) -> dict[str, Any]:
    attempt = find_attempt(data_json, attempt_id)
    if attempt is None:
        raise KeyError("attempt_not_found")
    now = datetime.now(timezone.utc).isoformat()
    attempt["last_poll_at"] = now
    if validation_found:
        attempt["status"] = "validated_remote_ok" if bool(validation_ok) else "validated_remote_failed"
    else:
        # keep existing state if nothing found remotely yet
        if attempt.get("status") not in ALLOWED_STATES:
            attempt["status"] = "lrn_attached" if attempt.get("lrn") else "mrn_attached"
    attempt["last_poll_result"] = {
        "validation_found": bool(validation_found),
        "validation_ok": (bool(validation_ok) if validation_ok is not None else None),
        "errors_count": int(errors_count),
        "tradlog2_found": bool(tradlog2_found),
    }
    return deepcopy(attempt)
