from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.domain.submissions.providers.avilda_provider import RemoteValidationReport
from app.models.order_submission import OrderSubmission
from app.workers import remote_poll_scheduler as sched


class _FakeDB:
    def add(self, _obj) -> None:
        return None

    def flush(self) -> None:
        return None

    def refresh(self, _obj) -> None:
        return None

    def commit(self) -> None:
        return None


class _FakeSessionNoLock:
    def close(self) -> None:
        return None


class _ProviderNotFound:
    def poll_validate(self, _mrn, *, date_hint=None, audit=None):
        return None

    def poll_tradlog2(self, _mrn, *, date_hint=None, audit=None):
        return None


class _ProviderFoundOk:
    def poll_validate(self, _mrn, *, date_hint=None, audit=None):
        return RemoteValidationReport(
            ok=True,
            errors=[],
            status="OK",
            report_date="2026-03-01",
            source_file="x.validate.xml",
            file_sha256="abc",
        )

    def poll_tradlog2(self, _mrn, *, date_hint=None, audit=None):
        return None


class TestRemotePollScheduler(unittest.TestCase):
    def _mk_item(self, *, mrn: str | None, lrn: str | None, attempts: int = 0) -> OrderSubmission:
        return OrderSubmission(
            id=1,
            order_id=10,
            transport="avilda",
            status="mrn_attached" if mrn else "lrn_attached",
            lrn=lrn,
            mrn=mrn,
            sha256="a" * 64,
            poll_attempts=attempts,
            uploaded_at=datetime.now(timezone.utc),
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )

    def test_compute_backoff_seconds(self) -> None:
        self.assertEqual(
            sched.compute_backoff_seconds(poll_attempts=0, base_seconds=60, max_seconds=3600),
            60,
        )
        self.assertEqual(
            sched.compute_backoff_seconds(poll_attempts=3, base_seconds=60, max_seconds=3600),
            480,
        )
        self.assertEqual(
            sched.compute_backoff_seconds(poll_attempts=20, base_seconds=60, max_seconds=3600),
            3600,
        )

    def test_not_found_updates_attempts_and_next_poll(self) -> None:
        item = self._mk_item(mrn="26LTVA1000046631B0", lrn=None, attempts=0)
        db = _FakeDB()
        events: list[str] = []

        # Run with a fixed due list to avoid DB query dependency.
        with patch.object(sched, "list_due_for_poll", return_value=[item]), patch.object(
            sched, "_provider_for_transport", return_value=_ProviderNotFound()
        ):
            processed = sched.run_scheduler_tick(
                db=db,
                batch_size=50,
                backoff_base_seconds=60,
                backoff_max_seconds=3600,
                audit=lambda e, m: events.append(e),
            )

        self.assertEqual(processed, 1)
        self.assertEqual(item.poll_attempts, 1)
        self.assertIsNotNone(item.next_poll_at)
        self.assertEqual(item.status, "mrn_attached")
        self.assertIn("REMOTE_POLL_ITEM_NOT_FOUND", events)

    def test_found_ok_resets_attempts_and_clears_next_poll(self) -> None:
        item = self._mk_item(mrn="26LTVA1000046631B0", lrn=None, attempts=3)
        db = _FakeDB()

        with patch.object(sched, "list_due_for_poll", return_value=[item]), patch.object(
            sched, "_provider_for_transport", return_value=_ProviderFoundOk()
        ):
            processed = sched.run_scheduler_tick(
                db=db,
                batch_size=50,
                backoff_base_seconds=60,
                backoff_max_seconds=3600,
                audit=lambda _e, _m: None,
            )

        self.assertEqual(processed, 1)
        self.assertEqual(item.status, "validated_remote_ok")
        self.assertEqual(item.poll_attempts, 0)
        self.assertIsNone(item.next_poll_at)
        self.assertIsNone(item.last_poll_error)

    def test_scheduler_lock_false_does_not_run_tick(self) -> None:
        stop = threading.Event()
        calls = {"tick": 0, "audit": []}

        with patch.object(sched, "SessionLocal", return_value=_FakeSessionNoLock()), patch.object(
            sched, "try_advisory_lock", return_value=False
        ), patch.object(sched, "run_scheduler_tick", side_effect=lambda **_: calls.__setitem__("tick", calls["tick"] + 1)), patch.object(
            sched, "_audit_system", side_effect=lambda event_type, _meta: calls["audit"].append(event_type)
        ):
            sched._scheduler_loop(stop)

        self.assertEqual(calls["tick"], 0)
        self.assertIn("REMOTE_POLL_SCHEDULER_LOCK_FAILED", calls["audit"])


if __name__ == "__main__":
    unittest.main()
