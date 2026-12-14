from __future__ import annotations

import sys
import unittest
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core import deps as core_deps
from app.main import app


@dataclass
class _Role:
    name: str


@dataclass
class _User:
    id: int
    client_id: int
    role: _Role


class TestAdminOrderSubmissionsMonitorApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.engine = create_engine(
            "sqlite+pysqlite:///:memory:",
            future=True,
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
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
        cls.SessionLocal = sessionmaker(bind=cls.engine, autocommit=False, autoflush=False, future=True)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.engine.dispose()

    def setUp(self) -> None:
        with self.engine.begin() as conn:
            for table in ("audit_log", "order_submissions", "orders"):
                conn.execute(text(f"DELETE FROM {table}"))
            conn.execute(text("INSERT INTO orders(id) VALUES (1), (2), (3)"))
            now = datetime.now(timezone.utc)
            conn.execute(
                text(
                    """
                    INSERT INTO order_submissions (
                        id, order_id, transport, status, sha256,
                        last_error_code, retry_count, max_retries, next_retry_at,
                        created_at, updated_at, last_attempt_at
                    ) VALUES
                    (
                        1, 1, 'direct_emvartai', 'queued', :sha,
                        'TIMEOUT', 1, 5, :next_retry,
                        :now, :now, :now
                    ),
                    (
                        2, 2, 'direct_emvartai', 'failed', :sha,
                        'NETWORK_DISABLED', 1, 5, NULL,
                        :now, :now, :now
                    ),
                    (
                        3, 3, 'direct_emvartai', 'submitted', :sha,
                        NULL, 0, 5, NULL,
                        :now, :now, :now
                    )
                    """
                ),
                {
                    "sha": "0" * 64,
                    "now": now,
                    "next_retry": now + timedelta(seconds=120),
                },
            )

        def _override_db():
            db = self.SessionLocal()
            try:
                yield db
            finally:
                db.close()

        def _override_user():
            return _User(id=10, client_id=1, role=_Role("admin"))

        app.dependency_overrides[core_deps.get_db] = _override_db
        app.dependency_overrides[core_deps.get_current_user] = _override_user
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.dependency_overrides.clear()

    def test_list_returns_expected_fields(self) -> None:
        res = self.client.get("/api/v1/admin/order_submissions")
        self.assertEqual(res.status_code, 200)
        payload = res.json()
        self.assertGreaterEqual(len(payload), 3)
        row = payload[0]
        self.assertIn("id", row)
        self.assertIn("order_id", row)
        self.assertIn("submission_status", row)
        self.assertIn("retry_count", row)
        self.assertIn("max_retries", row)
        self.assertIn("next_retry_at", row)
        self.assertIn("last_error_code", row)
        self.assertIn("last_error_retryable", row)
        self.assertIn("last_error_user_message", row)
        self.assertIn("updated_at", row)
        self.assertIn("last_attempt_at", row)

    def test_retryable_filter_works(self) -> None:
        res_true = self.client.get("/api/v1/admin/order_submissions?retryable=true")
        self.assertEqual(res_true.status_code, 200)
        data_true = res_true.json()
        self.assertTrue(any(str(item.get("last_error_code")) == "TIMEOUT" for item in data_true))
        self.assertFalse(any(str(item.get("last_error_code")) == "NETWORK_DISABLED" for item in data_true))

        res_false = self.client.get("/api/v1/admin/order_submissions?retryable=false")
        self.assertEqual(res_false.status_code, 200)
        data_false = res_false.json()
        self.assertTrue(any(str(item.get("last_error_code")) == "NETWORK_DISABLED" for item in data_false))


if __name__ == "__main__":
    unittest.main()
