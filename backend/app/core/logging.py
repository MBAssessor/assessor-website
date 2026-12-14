from __future__ import annotations

import json
import logging
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any


_request_context: ContextVar[dict[str, Any]] = ContextVar("request_context", default={})
_CONTEXT_FIELDS = (
    "request_id",
    "user_id",
    "path",
    "method",
    "status_code",
    "duration_ms",
    "order_id",
    "submission_id",
    "transport",
    "scheduler_tick_id",
    "poll_attempts",
    "next_poll_at",
)


def set_request_context(**kwargs: Any) -> None:
    ctx = dict(_request_context.get({}))
    ctx.update(kwargs)
    _request_context.set(ctx)


def clear_request_context() -> None:
    _request_context.set({})


class RequestContextFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        ctx = _request_context.get({})
        for field in _CONTEXT_FIELDS:
            current = getattr(record, field, None)
            if current is None:
                setattr(record, field, ctx.get(field))
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", None),
            "user_id": getattr(record, "user_id", None),
            "path": getattr(record, "path", None),
            "method": getattr(record, "method", None),
            "status_code": getattr(record, "status_code", None),
            "duration_ms": getattr(record, "duration_ms", None),
            "order_id": getattr(record, "order_id", None),
            "submission_id": getattr(record, "submission_id", None),
            "transport": getattr(record, "transport", None),
            "scheduler_tick_id": getattr(record, "scheduler_tick_id", None),
            "poll_attempts": getattr(record, "poll_attempts", None),
            "next_poll_at": getattr(record, "next_poll_at", None),
        }
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def setup_logging(*, level: str = "INFO", fmt: str = "json") -> None:
    log_level = getattr(logging, str(level).upper(), logging.INFO)
    root = logging.getLogger()
    root.setLevel(log_level)

    handler = logging.StreamHandler()
    handler.setLevel(log_level)
    handler.addFilter(RequestContextFilter())

    if str(fmt).lower() == "plain":
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s %(levelname)s %(name)s %(message)s "
                "[request_id=%(request_id)s user_id=%(user_id)s %(method)s %(path)s "
                "status=%(status_code)s duration_ms=%(duration_ms)s "
                "order_id=%(order_id)s submission_id=%(submission_id)s transport=%(transport)s "
                "scheduler_tick_id=%(scheduler_tick_id)s poll_attempts=%(poll_attempts)s next_poll_at=%(next_poll_at)s]"
            )
        )
    else:
        handler.setFormatter(JsonFormatter())

    root.handlers = [handler]
