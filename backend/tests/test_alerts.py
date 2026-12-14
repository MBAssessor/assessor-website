from __future__ import annotations

import unittest
from pathlib import Path
import sys
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import alerts


class _DummyResult:
    def __init__(self, ok: bool, error: str | None = None) -> None:
        self.ok = ok
        self.error = error


class TestAlerts(unittest.TestCase):
    def setUp(self) -> None:
        alerts._INCIDENT_CACHE.clear()

    def test_maybe_raise_incident_disabled_returns_false(self) -> None:
        with patch.object(alerts.settings, "ALERTS_ENABLED", False), patch.object(alerts, "raise_incident") as raised:
            ok = alerts.maybe_raise_incident(
                kind="validated_failed_threshold_exceeded",
                severity="high",
                payload={"failed_recent": 99},
                request_id="req-1",
            )
        self.assertFalse(ok)
        raised.assert_not_called()

    def test_maybe_raise_incident_enabled_calls_raise_once(self) -> None:
        with patch.object(alerts.settings, "ALERTS_ENABLED", True), patch.object(
            alerts.settings, "ALERT_DEDUP_WINDOW_MINUTES", 60
        ), patch.object(alerts, "raise_incident") as raised:
            first = alerts.maybe_raise_incident(
                kind="lrn_threshold_exceeded",
                severity="medium",
                payload={"last_seq": 95000},
                request_id="req-2",
            )
            second = alerts.maybe_raise_incident(
                kind="lrn_threshold_exceeded",
                severity="medium",
                payload={"last_seq": 95000},
                request_id="req-2",
            )
        self.assertTrue(first)
        self.assertFalse(second)
        self.assertEqual(raised.call_count, 1)

    def test_raise_incident_writes_audit(self) -> None:
        fake_db = object()

        class _Ctx:
            def __enter__(self):
                return fake_db

            def __exit__(self, exc_type, exc, tb):
                return False

        with patch.object(alerts, "SessionLocal", return_value=_Ctx()), patch.object(
            alerts, "log_event_system"
        ) as log_event_system, patch.object(alerts.settings, "ALERT_EMAIL_ENABLED", False):
            alerts.raise_incident(
                kind="remote_poll_repeated_error",
                severity="high",
                payload={"submission_id": 123},
                request_id="tick-1",
            )

        log_event_system.assert_called_once()
        args, kwargs = log_event_system.call_args
        self.assertEqual(kwargs.get("event_type"), "INCIDENT_RAISED")

    def test_maybe_send_email_enabled_without_recipient_raises(self) -> None:
        with patch.object(alerts.settings, "ALERT_EMAIL_ENABLED", True), patch.object(alerts.settings, "ALERT_EMAIL_TO", ""):
            with self.assertRaises(ValueError):
                alerts.maybe_send_email("subject", "body")

    def test_maybe_send_email_success(self) -> None:
        with patch.object(alerts.settings, "ALERT_EMAIL_ENABLED", True), patch.object(
            alerts.settings, "ALERT_EMAIL_TO", "ops@example.com"
        ), patch.object(alerts.settings, "SMTP_HOST", "smtp.example.com"), patch.object(
            alerts.settings, "SMTP_PORT", 587
        ), patch.object(alerts.settings, "SMTP_USER", "u"), patch.object(
            alerts.settings, "SMTP_PASSWORD", "p"
        ), patch.object(alerts.settings, "SMTP_FROM", "noreply@example.com"), patch.object(
            alerts, "send_email_smtp", return_value=_DummyResult(ok=True)
        ):
            ok = alerts.maybe_send_email("subject", "body")
        self.assertTrue(ok)


if __name__ == "__main__":
    unittest.main()
