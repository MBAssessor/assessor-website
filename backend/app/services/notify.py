import json
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import Request


_LOG_PATH = Path(__file__).resolve().parents[2] / "notifications.log"
# __file__ = backend/app/services/notify.py
# parents[0]=services, [1]=app, [2]=backend


def notify_created(
    *,
    event_key: str,
    client_id: int | None,
    order_id: int | None,
    order_no: str | None,
    request: Request,
    meta: dict[str, Any] | None = None,
) -> None:
    payload: dict[str, Any] = {
        "ts_utc": datetime.utcnow().isoformat(timespec="seconds") + "Z",
        "event_key": event_key,
        "client_id": client_id,
        "order_id": order_id,
        "order_no": order_no,
        "ip": request.client.host if request.client else None,
        "user_agent": request.headers.get("user-agent"),
        "meta": meta or {},
    }

    _LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(payload, ensure_ascii=False) + "\n")
