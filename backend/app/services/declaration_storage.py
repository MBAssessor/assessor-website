from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class DeclarationStored:
    message_type: str
    data_json: dict[str, Any]
    updated_at: str | None
    updated_by: int | None


def _base_dir() -> Path:
    # backend/storage/declarations
    # this file: backend/app/services/declaration_storage.py
    backend_root = Path(__file__).resolve().parents[3]
    return backend_root / "storage" / "declarations"


def _path_for_order(order_id: int) -> Path:
    return _base_dir() / f"order_{order_id}.json"


def load_declaration(order_id: int) -> DeclarationStored | None:
    p = _path_for_order(order_id)
    if not p.exists():
        return None
    raw = json.loads(p.read_text(encoding="utf-8"))

    return DeclarationStored(
        message_type=raw.get("message_type") or raw.get("meta", {}).get("message_type") or "",
        data_json=raw.get("data_json") if "data_json" in raw else raw,
        updated_at=raw.get("updated_at"),
        updated_by=raw.get("updated_by"),
    )


def save_declaration(order_id: int, message_type: str, data_json: dict[str, Any], user_id: int) -> DeclarationStored:
    _base_dir().mkdir(parents=True, exist_ok=True)
    p = _path_for_order(order_id)

    updated_at = datetime.now(timezone.utc).isoformat()
    payload = {
        "message_type": message_type,
        "data_json": data_json,
        "updated_at": updated_at,
        "updated_by": user_id,
    }
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    return DeclarationStored(
        message_type=message_type,
        data_json=data_json,
        updated_at=updated_at,
        updated_by=user_id,
    )
