from __future__ import annotations

import sys
import unittest
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
import shutil

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from fastapi.testclient import TestClient
from starlette.requests import Request

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.api.v1.endpoints.em_vartai_admin import admin_run_em_vartai_sync_once
from app.core.config import settings
from app.core import deps as core_deps
from app.main import app
from app.workers import em_vartai_sync_job


@dataclass
class _Role:
    name: str


@dataclass
class _User:
    id: int
    client_id: int
    role: _Role


def _request(path: str, method: str = "POST") -> Request:
    return Request(
        {
            "type": "http",
            "method": method,
            "path": path,
            "headers": [],
            "client": ("127.0.0.1", 12345),
        }
    )


class TestEmVartaiSyncJobDryRun(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
        with cls.engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE audit_log (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        ts_utc DATETIME NOT NULL,
                        client_id INTEGER,
                        user_id INTEGER,
                        event_type TEXT NOT NULL,
                        ip TEXT,
                        user_agent TEXT,
                        meta_json TEXT
                    )
                    """
                )
            )
            conn.execute(text("CREATE TABLE orders (id INTEGER PRIMARY KEY)"))
            conn.execute(
                text(
                    """
                    CREATE TABLE order_submissions (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        order_id INTEGER NOT NULL,
                        transport VARCHAR(32) NOT NULL,
                        status VARCHAR(64) NOT NULL,
                        lrn VARCHAR(64),
                        mrn VARCHAR(64),
                        provider_correlation_id TEXT,
                        idempotency_key TEXT,
                        sha256 VARCHAR(64) NOT NULL,
                        last_error_code TEXT,
                        last_error_detail TEXT,
                        last_attempt_no INTEGER,
                        last_attempt_at DATETIME,
                        last_provider_ok BOOLEAN,
                        retry_count INTEGER NOT NULL DEFAULT 0,
                        max_retries INTEGER NOT NULL DEFAULT 5,
                        next_retry_at DATETIME,
                        last_status_changed_at DATETIME,
                        uploaded_at DATETIME,
                        last_poll_at DATETIME,
                        next_poll_at DATETIME,
                        poll_attempts INTEGER NOT NULL DEFAULT 0,
                        last_poll_error TEXT,
                        last_result_json TEXT,
                        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE TABLE order_submission_attempts (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        order_submission_id INTEGER NOT NULL,
                        attempt_no INTEGER NOT NULL,
                        mode TEXT NOT NULL,
                        provider TEXT NOT NULL,
                        provider_ok BOOLEAN NOT NULL DEFAULT 0,
                        provider_error_code TEXT,
                        provider_response_raw TEXT,
                        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        UNIQUE(order_submission_id, attempt_no)
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE TABLE order_submission_events (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        order_submission_id INTEGER NOT NULL,
                        event_type TEXT NOT NULL,
                        event_status TEXT,
                        provider TEXT,
                        details_json TEXT NOT NULL DEFAULT '{}',
                        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE TABLE order_submission_messages (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        order_submission_id INTEGER NOT NULL,
                        direction TEXT NOT NULL,
                        system TEXT NOT NULL,
                        message_type TEXT,
                        lrn TEXT,
                        mrn TEXT,
                        remote_message_id TEXT,
                        payload_content_type TEXT NOT NULL DEFAULT 'application/xml',
                        payload_sha256 TEXT,
                        payload_size_bytes INTEGER,
                        payload_path TEXT,
                        summary_json TEXT,
                        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE TABLE integration_modules (
                        module_name TEXT PRIMARY KEY,
                        enabled BOOLEAN NOT NULL DEFAULT 0,
                        network_enabled BOOLEAN NOT NULL DEFAULT 0,
                        sync_enabled BOOLEAN NOT NULL DEFAULT 0,
                        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        updated_by TEXT,
                        comment TEXT
                    )
                    """
                )
            )
        cls.SessionLocal = sessionmaker(bind=cls.engine, autocommit=False, autoflush=False, future=True)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.engine.dispose()

    def setUp(self) -> None:
        self._orig_sync_enabled = settings.EM_VARTAI_SYNC_ENABLED
        self._orig_network_enabled = settings.EM_VARTAI_NETWORK_ENABLED
        self._orig_batch_size = settings.EM_VARTAI_SYNC_BATCH_SIZE
        self._orig_interval = settings.EM_VARTAI_SYNC_INTERVAL_SECONDS
        self._orig_lock_key = settings.EM_VARTAI_SYNC_ADVISORY_LOCK_KEY
        self._orig_session_local = em_vartai_sync_job.SessionLocal
        self._orig_try_lock = em_vartai_sync_job._try_lock
        self._orig_unlock = em_vartai_sync_job._unlock

        em_vartai_sync_job.SessionLocal = self.SessionLocal
        em_vartai_sync_job._try_lock = lambda db, key: True
        em_vartai_sync_job._unlock = lambda db, key: True

        settings.EM_VARTAI_SYNC_BATCH_SIZE = 50
        settings.EM_VARTAI_SYNC_INTERVAL_SECONDS = 30
        settings.EM_VARTAI_SYNC_ADVISORY_LOCK_KEY = -5182462739996206520

        with self.engine.begin() as conn:
            for table in (
                "order_submission_messages",
                "order_submission_events",
                "order_submission_attempts",
                "integration_modules",
                "order_submissions",
                "orders",
                "audit_log",
            ):
                conn.execute(text(f"DELETE FROM {table}"))
            conn.execute(text("INSERT INTO orders(id) VALUES (1)"))
            conn.execute(
                text(
                    """
                    INSERT INTO integration_modules (
                        module_name, enabled, network_enabled, sync_enabled, updated_at, updated_by, comment
                    ) VALUES (
                        'em_vartai', 1, 0, 1, :now, 'test', 'default enabled in tests'
                    )
                    """
                ),
                {"now": datetime.now(timezone.utc)},
            )

        messages_runtime_dir = BACKEND_DIR / "storage" / "runtime" / "submissions" / "messages"
        if messages_runtime_dir.exists():
            shutil.rmtree(messages_runtime_dir, ignore_errors=True)

    def tearDown(self) -> None:
        settings.EM_VARTAI_SYNC_ENABLED = self._orig_sync_enabled
        settings.EM_VARTAI_NETWORK_ENABLED = self._orig_network_enabled
        settings.EM_VARTAI_SYNC_BATCH_SIZE = self._orig_batch_size
        settings.EM_VARTAI_SYNC_INTERVAL_SECONDS = self._orig_interval
        settings.EM_VARTAI_SYNC_ADVISORY_LOCK_KEY = self._orig_lock_key
        em_vartai_sync_job.SessionLocal = self._orig_session_local
        em_vartai_sync_job._try_lock = self._orig_try_lock
        em_vartai_sync_job._unlock = self._orig_unlock

    def _insert_submission(self, *, status: str = "submitted", updated_at: datetime | None = None) -> int:
        now = datetime.now(timezone.utc)
        upd = updated_at or (now - timedelta(seconds=60))
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO order_submissions (
                        id, order_id, transport, status, lrn, mrn, sha256, created_at, updated_at
                    ) VALUES (
                        1, 1, 'direct_emvartai', :status, 'LRN-1', 'MRN-1', :sha, :now, :upd
                    )
                    """
                ),
                {"status": status, "sha": "0" * 64, "now": now, "upd": upd},
            )
        return 1

    def _set_module_state(self, *, enabled: bool, sync_enabled: bool, network_enabled: bool) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    """
                    UPDATE integration_modules
                    SET enabled = :enabled,
                        sync_enabled = :sync_enabled,
                        network_enabled = :network_enabled,
                        updated_at = :now
                    WHERE module_name = 'em_vartai'
                    """
                ),
                {
                    "enabled": int(enabled),
                    "sync_enabled": int(sync_enabled),
                    "network_enabled": int(network_enabled),
                    "now": datetime.now(timezone.utc),
                },
            )

    def test_run_once_disabled_returns_disabled(self) -> None:
        settings.EM_VARTAI_SYNC_ENABLED = False
        settings.EM_VARTAI_NETWORK_ENABLED = False

        out = em_vartai_sync_job.run_once()
        self.assertEqual(out["mode"], "disabled")
        self.assertEqual(int(out["processed_count"]), 0)

    def test_run_once_lock_not_acquired_skips(self) -> None:
        settings.EM_VARTAI_SYNC_ENABLED = True
        settings.EM_VARTAI_NETWORK_ENABLED = False
        em_vartai_sync_job._try_lock = lambda db, key: False

        out = em_vartai_sync_job.run_once()
        self.assertEqual(out["mode"], "skipped_locked")
        self.assertEqual(int(out["processed_count"]), 0)

    def test_run_once_dry_run_records_inbound_message_event_and_snapshot(self) -> None:
        settings.EM_VARTAI_SYNC_ENABLED = True
        settings.EM_VARTAI_NETWORK_ENABLED = False
        self._set_module_state(enabled=True, sync_enabled=True, network_enabled=False)
        self._insert_submission(status="submitted")

        out = em_vartai_sync_job.run_once()
        self.assertEqual(out["mode"], "dry_run")
        self.assertGreaterEqual(int(out["processed_count"]), 1)

        with self.SessionLocal() as db:
            inbound_count = int(
                db.execute(
                    text("SELECT COUNT(*) FROM order_submission_messages WHERE order_submission_id = 1 AND direction = 'inbound'")
                ).scalar_one()
            )
            self.assertGreaterEqual(inbound_count, 1)
            payload_path = db.execute(
                text("SELECT payload_path FROM order_submission_messages WHERE order_submission_id = 1 ORDER BY id DESC LIMIT 1")
            ).scalar_one()
            self.assertTrue(bool(payload_path))
            payload_file = (BACKEND_DIR / str(payload_path)).resolve()
            self.assertTrue(payload_file.exists())

            events_count = int(
                db.execute(
                    text(
                        """
                        SELECT COUNT(*)
                        FROM order_submission_events
                        WHERE order_submission_id = 1
                          AND event_type = 'sync_inbound_message_recorded'
                        """
                    )
                ).scalar_one()
            )
            self.assertGreaterEqual(events_count, 1)

            snap = db.execute(
                text(
                    """
                    SELECT status, last_provider_ok, last_attempt_at, updated_at
                    FROM order_submissions
                    WHERE id = 1
                    """
                )
            ).first()
            self.assertIsNotNone(snap)
            self.assertEqual(str(snap[0]), "accepted")
            self.assertIn(int(snap[1] or 0), (0, 1))
            self.assertIsNotNone(snap[2])
            self.assertIsNotNone(snap[3])

    def test_run_once_real_stub_no_network_call(self) -> None:
        settings.EM_VARTAI_SYNC_ENABLED = True
        settings.EM_VARTAI_NETWORK_ENABLED = True
        self._set_module_state(enabled=True, sync_enabled=True, network_enabled=True)
        self._insert_submission(status="submitted")

        out = em_vartai_sync_job.run_once()
        self.assertEqual(out["mode"], "real_stub")
        self.assertGreaterEqual(int(out["processed_count"]), 1)

    def test_run_once_disabled_db_when_module_off(self) -> None:
        settings.EM_VARTAI_SYNC_ENABLED = True
        settings.EM_VARTAI_NETWORK_ENABLED = True
        self._set_module_state(enabled=False, sync_enabled=True, network_enabled=True)

        out = em_vartai_sync_job.run_once()
        self.assertEqual(out["mode"], "disabled_db")
        self.assertEqual(int(out["processed_count"]), 0)

    def test_admin_endpoint_run_once_returns_200_for_admin(self) -> None:
        settings.EM_VARTAI_SYNC_ENABLED = False
        settings.EM_VARTAI_NETWORK_ENABLED = False
        with self.SessionLocal() as db:
            res = admin_run_em_vartai_sync_once(
                request=_request("/api/v1/admin/em_vartai/sync/run_once"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            self.assertEqual(res.mode, "disabled")
            self.assertEqual(res.processed_count, 0)

    def test_admin_endpoint_non_admin_forbidden(self) -> None:
        settings.EM_VARTAI_SYNC_ENABLED = False
        settings.EM_VARTAI_NETWORK_ENABLED = False

        def _override_db():
            db = self.SessionLocal()
            try:
                yield db
            finally:
                db.close()

        def _override_user():
            return _User(id=11, client_id=1, role=_Role("client"))

        app.dependency_overrides[core_deps.get_db] = _override_db
        app.dependency_overrides[core_deps.get_current_user] = _override_user
        try:
            client = TestClient(app)
            resp = client.post("/api/v1/admin/em_vartai/sync/run_once")
            self.assertEqual(resp.status_code, 403)
        finally:
            app.dependency_overrides.clear()


if __name__ == "__main__":
    unittest.main()
