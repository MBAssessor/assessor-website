from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _backend_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _runtime_dir() -> Path:
    d = _backend_root() / "storage" / "runtime"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _heartbeat_file() -> Path:
    return _runtime_dir() / "workers_heartbeat.json"


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def set_worker_heartbeat(worker_name: str, *, status: str = "ok", details: dict[str, Any] | None = None) -> None:
    now = datetime.now(timezone.utc).isoformat()
    path = _heartbeat_file()
    payload = _read_json(path)
    payload[worker_name] = {
        "worker_name": worker_name,
        "last_heartbeat": now,
        "status": status,
        "details": details or {},
    }
    _write_json(path, payload)


def get_workers_heartbeat() -> dict[str, Any]:
    return _read_json(_heartbeat_file())

