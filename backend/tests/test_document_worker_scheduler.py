"""Bounded scheduler contract; no live database, files, scanner or mailbox."""
import sys
from pathlib import Path
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.workers import document_processing as worker


class DocumentSchedulerTests(unittest.TestCase):
    def setUp(self):
        # These are the legacy single-phase scheduler checks. Two-model phase
        # allocation is covered separately and must not depend on host ENV.
        flag = patch.object(worker.settings, 'D2_DOCUMENT_JOBS_ENABLED', False)
        flag.start()
        self.addCleanup(flag.stop)
        self.engine = MagicMock()
        self.engine.dialect.name = "postgresql"
        self.lock = self.engine.connect.return_value.__enter__.return_value
        self.lock.execute.return_value.scalar_one.return_value = True
        self.sessions = MagicMock()
        self.run_one = MagicMock(return_value=True)
        self.scanner = MagicMock()
        for name, value in (("engine", self.engine), ("SessionLocal", self.sessions),
                            ("run_one", self.run_one), ("configured_scanner", self.scanner),
                            ("_reconcile_completed", MagicMock())):
            replacement = patch.object(worker, name, value)
            replacement.start()
            self.addCleanup(replacement.stop)

    def test_busy_lock_cannot_claim_or_construct_scanner(self):
        self.lock.execute.return_value.scalar_one.return_value = False
        self.assertEqual(worker.run_scheduled(), 0)
        self.run_one.assert_not_called()
        self.scanner.assert_not_called()
        self.assertEqual(self.lock.execute.call_count, 1)

    def test_bounded_batch_releases_same_session_lock(self):
        self.assertEqual(worker.run_scheduled(batch_size=2), 2)
        self.assertEqual(self.run_one.call_count, 2)
        calls = self.lock.execute.call_args_list
        self.assertIn("pg_try_advisory_lock", str(calls[0].args[0]))
        self.assertIn("pg_advisory_unlock", str(calls[1].args[0]))
        self.assertEqual(calls[0].args[1], calls[1].args[1])
        self.assertEqual(self.lock.commit.call_count, 2)

    def test_empty_queue_and_deadline_stop_new_claims(self):
        self.run_one.return_value = False
        self.assertEqual(worker.run_scheduled(), 0)
        self.assertEqual(self.run_one.call_count, 1)
        self.run_one.reset_mock()
        with patch.object(worker.time, "monotonic", side_effect=[0, 301]):
            self.assertEqual(worker.run_scheduled(), 0)
        self.run_one.assert_not_called()

    def test_processing_exception_still_unlocks(self):
        self.run_one.side_effect = RuntimeError("synthetic_failure")
        with self.assertRaisesRegex(RuntimeError, "synthetic_failure"):
            worker.run_scheduled()
        self.assertIn("pg_advisory_unlock", str(self.lock.execute.call_args.args[0]))
        self.lock.invalidate.assert_not_called()

    def test_unlock_failure_discards_connection(self):
        self.lock.execute.return_value.scalar_one.side_effect = [True, False]
        with self.assertRaisesRegex(RuntimeError, "lock_lost"):
            worker.run_scheduled(batch_size=1)
        self.lock.invalidate.assert_called_once()

    def test_acquisition_failure_discards_connection(self):
        self.lock.commit.side_effect = OSError("synthetic_connection_failure")
        with self.assertRaises(OSError):
            worker.run_scheduled()
        self.lock.invalidate.assert_called_once()
        self.run_one.assert_not_called()

    def test_invalid_options_and_non_pg_fail_before_work(self):
        for options in ({"batch_size": 0}, {"batch_size": 21}, {"batch_size": True},
                        {"max_seconds": 0}, {"max_seconds": 301}):
            with self.assertRaises(ValueError):
                worker.run_scheduled(**options)
        self.engine.dialect.name = "sqlite"
        with self.assertRaisesRegex(ValueError, "requires_postgresql"):
            worker.run_scheduled()
        self.engine.connect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
