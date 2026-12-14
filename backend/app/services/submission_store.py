from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any


STATUSES = {
    "draft",
    "xml_generated",
    "bundle_ready",
    "exported",
    "failed",
    "cancelled",
}


@dataclass(frozen=True)
class SubmissionRecord:
    id: int
    order_id: int
    provider: str
    provider_config: dict[str, Any]
    payload: dict[str, Any]
    idempotency_key: str | None
    status: str
    error_code: str | None
    error_message: str | None
    retry_count: int
    retry_allowed: bool
    created_at: str
    updated_at: str
    artifacts: list[str]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _backend_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _base_dir() -> Path:
    return _backend_root() / "storage" / "submissions"


def _sequence_path() -> Path:
    return _base_dir() / "sequence.json"


def _submission_dir(submission_id: int) -> Path:
    return _base_dir() / f"submission_{submission_id}"


def _submission_path(submission_id: int) -> Path:
    return _submission_dir(submission_id) / "submission.json"


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _next_id() -> int:
    base = _base_dir()
    base.mkdir(parents=True, exist_ok=True)
    seq_path = _sequence_path()
    if seq_path.exists():
        data = _read_json(seq_path)
        last = int(data.get("last_id") or 0)
    else:
        last = 0
    new_id = last + 1
    _write_json(seq_path, {"last_id": new_id})
    return new_id


def create_submission(
    *,
    order_id: int,
    provider: str,
    provider_config: dict[str, Any],
    payload: dict[str, Any] | None,
    idempotency_key: str | None,
    user_id: int,
) -> SubmissionRecord:
    submission_id = _next_id()
    now = _now_iso()
    payload: dict[str, Any] = {
        "id": submission_id,
        "order_id": order_id,
        "provider": provider,
        "provider_config": provider_config,
        "payload": dict(payload or {}),
        "idempotency_key": idempotency_key,
        "status": "draft",
        "error_code": None,
        "error_message": None,
        "retry_count": 0,
        "retry_allowed": True,
        "created_at": now,
        "updated_at": now,
        "created_by": user_id,
        "artifacts": [],
    }
    _write_json(_submission_path(submission_id), payload)
    return _to_record(payload)


def get_submission(submission_id: int) -> SubmissionRecord | None:
    path = _submission_path(submission_id)
    if not path.exists():
        return None
    return _to_record(_read_json(path))


def list_submissions(order_id: int) -> list[SubmissionRecord]:
    base = _base_dir()
    if not base.exists():
        return []
    records: list[SubmissionRecord] = []
    for path in base.glob("submission_*/submission.json"):
        raw = _read_json(path)
        if int(raw.get("order_id") or 0) == order_id:
            records.append(_to_record(raw))
    return sorted(records, key=lambda r: r.id, reverse=True)


def find_submission_by_idempotency(order_id: int, idempotency_key: str) -> SubmissionRecord | None:
    if not idempotency_key:
        return None
    for rec in list_submissions(order_id):
        if rec.idempotency_key and rec.idempotency_key == idempotency_key:
            return rec
    return None


def update_submission(submission_id: int, **updates: Any) -> SubmissionRecord:
    path = _submission_path(submission_id)
    if not path.exists():
        raise FileNotFoundError(f"submission {submission_id} not found")
    raw = _read_json(path)
    raw.update(updates)
    raw["updated_at"] = _now_iso()
    _write_json(path, raw)
    return _to_record(raw)


def add_artifact(submission_id: int, artifact: str) -> SubmissionRecord:
    path = _submission_path(submission_id)
    if not path.exists():
        raise FileNotFoundError(f"submission {submission_id} not found")
    raw = _read_json(path)
    artifacts = list(raw.get("artifacts") or [])
    if artifact not in artifacts:
        artifacts.append(artifact)
    raw["artifacts"] = artifacts
    raw["updated_at"] = _now_iso()
    _write_json(path, raw)
    return _to_record(raw)


def artifact_path(submission_id: int, relative_path: str) -> Path:
    base = _submission_dir(submission_id).resolve()
    target = (base / relative_path).resolve()
    if base not in target.parents and target != base:
        raise ValueError("invalid artifact path")
    return target


def write_artifact_text(submission_id: int, relative_path: str, text: str) -> Path:
    target = artifact_path(submission_id, relative_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    return target


def write_artifact_bytes(submission_id: int, relative_path: str, data: bytes) -> Path:
    target = artifact_path(submission_id, relative_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return target


def _to_record(raw: dict[str, Any]) -> SubmissionRecord:
    return SubmissionRecord(
        id=int(raw["id"]),
        order_id=int(raw["order_id"]),
        provider=str(raw.get("provider") or ""),
        provider_config=dict(raw.get("provider_config") or {}),
        payload=dict(raw.get("payload") or {}),
        idempotency_key=(str(raw.get("idempotency_key")) if raw.get("idempotency_key") else None),
        status=str(raw.get("status") or ""),
        error_code=raw.get("error_code"),
        error_message=raw.get("error_message"),
        retry_count=int(raw.get("retry_count") or 0),
        retry_allowed=bool(raw.get("retry_allowed", True)),
        created_at=str(raw.get("created_at") or ""),
        updated_at=str(raw.get("updated_at") or ""),
        artifacts=list(raw.get("artifacts") or []),
    )
