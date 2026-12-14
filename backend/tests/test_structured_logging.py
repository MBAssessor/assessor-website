from __future__ import annotations

import json
import logging
import unittest
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.logging import JsonFormatter, RequestContextFilter, clear_request_context, set_request_context


class TestStructuredLogging(unittest.TestCase):
    def tearDown(self) -> None:
        clear_request_context()

    def test_request_context_filter_adds_context_fields(self) -> None:
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="hello",
            args=(),
            exc_info=None,
        )
        set_request_context(request_id="req-1", path="/api/health", method="GET", user_id=7)
        RequestContextFilter().filter(record)

        self.assertEqual(record.request_id, "req-1")
        self.assertEqual(record.path, "/api/health")
        self.assertEqual(record.method, "GET")
        self.assertEqual(record.user_id, 7)

    def test_json_formatter_includes_operational_fields(self) -> None:
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="http_request_completed",
            args=(),
            exc_info=None,
        )
        record.request_id = "req-2"
        record.user_id = 11
        record.path = "/api/orders/1/submission_attempts"
        record.method = "GET"
        record.status_code = 200
        record.duration_ms = 42
        record.order_id = 1
        record.submission_id = 99
        record.transport = "avilda"
        record.scheduler_tick_id = "tick-1"
        record.poll_attempts = 3
        record.next_poll_at = "2026-02-19T12:00:00+00:00"

        payload = json.loads(JsonFormatter().format(record))

        self.assertEqual(payload["request_id"], "req-2")
        self.assertEqual(payload["status_code"], 200)
        self.assertEqual(payload["duration_ms"], 42)
        self.assertEqual(payload["order_id"], 1)
        self.assertEqual(payload["submission_id"], 99)
        self.assertEqual(payload["transport"], "avilda")
        self.assertEqual(payload["scheduler_tick_id"], "tick-1")
        self.assertEqual(payload["poll_attempts"], 3)


if __name__ == "__main__":
    unittest.main()
