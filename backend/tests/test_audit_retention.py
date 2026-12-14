from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.workers import audit_retention_job as job


class _FakeDB:
    def __init__(self) -> None:
        self.rollback_called = False

    def rollback(self) -> None:
        self.rollback_called = True


class TestAuditRetentionJob(unittest.TestCase):
    def test_run_audit_retention_dry_run_does_not_delete(self) -> None:
        db = _FakeDB()
        events: list[str] = []

        with patch.object(job, "_count_old_rows", return_value=42), patch.object(
            job, "_archive_old_rows"
        ) as archive_rows, patch.object(job, "_delete_old_rows") as delete_rows:
            result = job.run_audit_retention(
                db=db,  # type: ignore[arg-type]
                now_utc=datetime(2026, 2, 19, 3, 0, tzinfo=timezone.utc),
                retention_days=365,
                dry_run=True,
                batch_size=5000,
                archive_dir="/tmp/audit",
                audit=lambda event_type, _meta: events.append(event_type),
            )

        self.assertEqual(result["mode"], "dry_run")
        self.assertIn("AUDIT_RETENTION_DRY_RUN", events)
        archive_rows.assert_not_called()
        delete_rows.assert_not_called()

    def test_run_audit_retention_delete_mode_archives_then_deletes(self) -> None:
        db = _FakeDB()
        events: list[str] = []

        with patch.object(job, "_count_old_rows", return_value=10), patch.object(
            job, "_archive_old_rows", return_value=(Path("/tmp/audit/audit_1.ndjson.gz"), 10)
        ) as archive_rows, patch.object(job, "_delete_old_rows", return_value=10) as delete_rows:
            result = job.run_audit_retention(
                db=db,  # type: ignore[arg-type]
                now_utc=datetime(2026, 2, 19, 3, 0, tzinfo=timezone.utc),
                retention_days=365,
                dry_run=False,
                batch_size=5000,
                archive_dir="/tmp/audit",
                audit=lambda event_type, _meta: events.append(event_type),
            )

        self.assertEqual(result["mode"], "delete")
        self.assertEqual(result["archived_count"], 10)
        self.assertEqual(result["deleted_count"], 10)
        archive_rows.assert_called_once()
        delete_rows.assert_called_once()
        self.assertIn("AUDIT_RETENTION_ARCHIVED", events)
        self.assertIn("AUDIT_RETENTION_DELETED", events)

    def test_maybe_run_audit_retention_disabled(self) -> None:
        db = _FakeDB()
        with patch.object(job.settings, "AUDIT_RETENTION_ENABLED", False):
            result = job.maybe_run_audit_retention(
                db=db,  # type: ignore[arg-type]
                now_utc=datetime(2026, 2, 19, 3, 0, tzinfo=timezone.utc),
                audit=lambda _event, _meta: None,
            )
        self.assertEqual(result.get("reason"), "disabled")

    def test_maybe_run_audit_retention_lock_not_acquired(self) -> None:
        db = _FakeDB()
        with patch.object(job.settings, "AUDIT_RETENTION_ENABLED", True), patch.object(
            job.settings, "AUDIT_RETENTION_RUN_HOUR", 3
        ), patch.object(job, "try_advisory_lock", return_value=False):
            result = job.maybe_run_audit_retention(
                db=db,  # type: ignore[arg-type]
                now_utc=datetime(2026, 2, 19, 3, 0, tzinfo=timezone.utc),
                audit=lambda _event, _meta: None,
            )
        self.assertEqual(result.get("reason"), "lock_not_acquired")

    def test_maybe_run_audit_retention_already_ran_today(self) -> None:
        db = _FakeDB()
        with patch.object(job.settings, "AUDIT_RETENTION_ENABLED", True), patch.object(
            job.settings, "AUDIT_RETENTION_RUN_HOUR", 3
        ), patch.object(job, "try_advisory_lock", return_value=True), patch.object(
            job, "_has_retention_run_today", return_value=True
        ), patch.object(job, "advisory_unlock", return_value=True):
            result = job.maybe_run_audit_retention(
                db=db,  # type: ignore[arg-type]
                now_utc=datetime(2026, 2, 19, 3, 0, tzinfo=timezone.utc),
                audit=lambda _event, _meta: None,
            )
        self.assertEqual(result.get("reason"), "already_ran_today")


if __name__ == "__main__":
    unittest.main()
