"""Document worker shutdown tests; no actual DB, mail, scanner or documents."""
import os
import signal
import subprocess
import sys
import unittest
from contextlib import nullcontext
from unittest.mock import patch

from app.workers import document_processing as worker


class WorkerLifecycleTests(unittest.TestCase):
    def setUp(self):
        replacement = patch.object(worker, "_reconcile_completed")
        replacement.start()
        self.addCleanup(replacement.stop)

    def test_once_closes_session_and_restores_signal_handlers(self):
        before = {signum: signal.getsignal(signum) for signum in (signal.SIGINT, signal.SIGTERM)}
        with patch.object(worker, "configured_scanner", return_value="synthetic") as scanner, \
             patch.object(worker, "SessionLocal", side_effect=lambda: nullcontext("test-db")), \
             patch.object(worker, "run_one", return_value=False) as run, \
             patch.object(worker.time, "sleep") as sleep:
            worker.main(once=True)
        run.assert_called_once_with("test-db", "synthetic")
        sleep.assert_not_called()
        scanner.assert_called_once()
        self.assertEqual({signum: signal.getsignal(signum) for signum in before}, before)

    def test_termination_during_work_finishes_current_job_without_claiming_next(self):
        stages = []
        def run(db, scanner):
            stages.append("claimed")
            signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)
            stages.append("published")
            return True
        with patch.object(worker, "configured_scanner"), \
             patch.object(worker, "SessionLocal", side_effect=lambda: nullcontext("test-db")), \
             patch.object(worker, "run_one", side_effect=run) as mocked:
            worker.main()
        self.assertEqual(stages, ["claimed", "published"])
        self.assertEqual(mocked.call_count, 1)

    def test_idle_and_setup_failures_restore_handlers(self):
        before = signal.getsignal(signal.SIGTERM)
        def wake(*_): signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)
        with patch.object(worker, "configured_scanner"), \
             patch.object(worker, "SessionLocal", side_effect=lambda: nullcontext("test-db")), \
             patch.object(worker, "run_one", return_value=False) as run, \
             patch.object(worker.time, "sleep", side_effect=wake):
            worker.main()
        self.assertEqual(run.call_count, 1)
        self.assertEqual(signal.getsignal(signal.SIGTERM), before)
        with patch.object(worker, "configured_scanner", side_effect=RuntimeError("synthetic")):
            with self.assertRaises(RuntimeError): worker.main()
        self.assertEqual(signal.getsignal(signal.SIGTERM), before)

    @unittest.skipUnless(sys.platform == "linux", "real POSIX SIGTERM required")
    def test_real_sigterm_in_disposable_child_finishes_job(self):
        script = '''
import os, signal
from contextlib import nullcontext
from app.workers import document_processing as worker
calls = []
worker._reconcile_completed = lambda **kwargs: None
worker.configured_scanner = lambda: None
worker.SessionLocal = lambda: nullcontext(None)
def run(db, scanner):
    calls.append('claimed')
    os.kill(os.getpid(), signal.SIGTERM)
    calls.append('published')
    return True
worker.run_one = run
worker.main()
assert calls == ['claimed', 'published'], calls
print('graceful-stop-pass')
'''
        env = dict(os.environ, DATABASE_URL="sqlite:///:memory:")
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, env=env, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertIn(b"graceful-stop-pass", result.stdout)
