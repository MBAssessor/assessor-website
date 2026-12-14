from __future__ import annotations

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import Column, Integer, Table, create_engine, text
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.db.order_submissions_repo import create_submission
from app.db.session import Base
from app.domain.submissions.error_policy import map_error
from app.services.order_submission_orchestration import _apply_failed_attempt_policy

if "orders" not in Base.metadata.tables:
    Table("orders", Base.metadata, Column("id", Integer, primary_key=True))


class TestSubmissionErrorPolicy(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
        with cls.engine.begin() as conn:
            conn.execute(text("CREATE TABLE orders (id INTEGER PRIMARY KEY)"))
            conn.execute(
                text(
                    """
                    CREATE TABLE order_submissions (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        order_id INTEGER NOT NULL,
                        transport VARCHAR(32) NOT NULL,
                        status VARCHAR(64) NOT NULL,
                        lrn VARCHAR(64) UNIQUE,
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
        cls.SessionLocal = sessionmaker(bind=cls.engine, autocommit=False, autoflush=False, future=True)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.engine.dispose()

    def setUp(self) -> None:
        with self.engine.begin() as conn:
            conn.execute(text("DELETE FROM order_submission_events"))
            conn.execute(text("DELETE FROM order_submissions"))
            conn.execute(text("DELETE FROM orders"))
            conn.execute(text("INSERT INTO orders(id) VALUES (1)"))

    def _create_submission(self, *, status: str = "sending") -> int:
        with self.SessionLocal() as db:
            row = create_submission(
                db,
                order_id=1,
                transport="direct_emvartai",
                status=status,
                sha256="0" * 64,
                uploaded_at=datetime.now(timezone.utc),
            )
            db.commit()
            return int(row.id)

    def test_network_disabled_non_retryable_failed(self) -> None:
        policy = map_error(provider="direct_emvartai", error_code="NETWORK_DISABLED")
        self.assertFalse(policy.retryable)
        self.assertEqual(policy.transition_to, "failed")

    def test_unknown_retryable_queued_warn(self) -> None:
        policy = map_error(provider="direct_emvartai", error_code="SOMETHING_NEW")
        self.assertTrue(policy.retryable)
        self.assertEqual(policy.transition_to, "queued")
        self.assertEqual(policy.severity, "warn")

    def test_http_429_retryable_with_override(self) -> None:
        policy = map_error(provider="direct_emvartai", error_code="HTTP_429", http_status=429)
        self.assertTrue(policy.retryable)
        self.assertEqual(policy.transition_to, "queued")
        self.assertEqual(policy.backoff_override_seconds, 120)

    def test_timeout_maps_to_retry_and_sets_next_retry_at(self) -> None:
        submission_id = self._create_submission(status="sending")
        with self.SessionLocal() as db:
            from app.models.order_submission import OrderSubmission

            model = db.get(OrderSubmission, submission_id)
            assert model is not None
            updated = _apply_failed_attempt_policy(
                db,
                row=model,
                provider_error_code="TIMEOUT",
                provider_response_raw="request timeout",
            )
            db.commit()

            self.assertEqual(updated.status, "queued")
            self.assertIsNotNone(updated.next_retry_at)
            self.assertEqual(updated.last_error_code, "TIMEOUT")
            self.assertEqual(int(updated.retry_count or 0), 1)
            mapped_events = db.execute(
                text(
                    """
                    SELECT COUNT(*)
                    FROM order_submission_events
                    WHERE order_submission_id = :sid
                      AND event_type = 'error_mapped'
                    """
                ),
                {"sid": submission_id},
            ).scalar_one()
            self.assertGreaterEqual(int(mapped_events), 1)


if __name__ == "__main__":
    unittest.main()
