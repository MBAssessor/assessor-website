from __future__ import annotations

import unittest
from datetime import datetime, timezone
from pathlib import Path
import sys

from sqlalchemy import Column, Integer, Table, create_engine, text
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.db.order_submissions_repo import create_submission, record_submission_attempt
from app.db.session import Base

if "orders" not in Base.metadata.tables:
    Table("orders", Base.metadata, Column("id", Integer, primary_key=True))


class TestOrderSubmissionAttemptsWritePath(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
        with cls.engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE orders (
                        id INTEGER PRIMARY KEY
                    )
                    """
                )
            )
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
        cls.SessionLocal = sessionmaker(bind=cls.engine, autocommit=False, autoflush=False, future=True)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.engine.dispose()

    def setUp(self) -> None:
        with self.engine.begin() as conn:
            conn.execute(text("DELETE FROM order_submission_events"))
            conn.execute(text("DELETE FROM order_submission_attempts"))
            conn.execute(text("DELETE FROM order_submissions"))
            conn.execute(text("DELETE FROM orders"))
            conn.execute(text("INSERT INTO orders(id) VALUES (1)"))

    def _create_submission(self):
        with self.SessionLocal() as db:
            row = create_submission(
                db,
                order_id=1,
                transport="direct_emvartai",
                status="ready_to_submit",
                sha256="0" * 64,
                uploaded_at=datetime.now(timezone.utc),
            )
            db.commit()
            return row.id

    def test_record_attempt_assigns_sequential_attempt_no(self) -> None:
        submission_id = self._create_submission()
        with self.SessionLocal() as db:
            first = record_submission_attempt(
                db,
                submission_id=submission_id,
                mode="dry_run",
                provider="direct_emvartai",
                provider_ok=False,
                provider_error_code="err_1",
            )
            second = record_submission_attempt(
                db,
                submission_id=submission_id,
                mode="dry_run",
                provider="direct_emvartai",
                provider_ok=False,
                provider_error_code="err_2",
            )
            db.commit()

            self.assertEqual(first["attempt_no"], 1)
            self.assertEqual(second["attempt_no"], 2)

    def test_record_attempt_updates_submission_snapshot(self) -> None:
        submission_id = self._create_submission()
        with self.SessionLocal() as db:
            record_submission_attempt(
                db,
                submission_id=submission_id,
                mode="dry_run",
                provider="direct_emvartai",
                provider_ok=False,
                provider_error_code="first_error",
            )
            result = record_submission_attempt(
                db,
                submission_id=submission_id,
                mode="dry_run",
                provider="direct_emvartai",
                provider_ok=True,
                provider_error_code=None,
            )
            db.commit()

            submission = result["submission"]
            self.assertEqual(submission.last_attempt_no, 2)
            self.assertIsNotNone(submission.last_attempt_at)
            self.assertTrue(submission.last_provider_ok)
            self.assertIsNone(submission.last_error_code)

    def test_record_attempt_writes_event(self) -> None:
        submission_id = self._create_submission()
        with self.SessionLocal() as db:
            record_submission_attempt(
                db,
                submission_id=submission_id,
                mode="dry_run",
                provider="direct_emvartai",
                provider_ok=False,
                provider_error_code="emvartai_disabled",
                event_status="blocked",
            )
            db.commit()

            row = db.execute(
                text(
                    """
                    SELECT event_type, event_status, provider
                    FROM order_submission_events
                    WHERE order_submission_id = :submission_id
                    ORDER BY id DESC
                    LIMIT 1
                    """
                ),
                {"submission_id": submission_id},
            ).first()
            self.assertIsNotNone(row)
            self.assertEqual(row[0], "attempt_recorded")
            self.assertEqual(row[1], "blocked")
            self.assertEqual(row[2], "direct_emvartai")

    def test_record_attempt_sets_last_error_code_and_updated_at(self) -> None:
        submission_id = self._create_submission()
        with self.SessionLocal() as db:
            result = record_submission_attempt(
                db,
                submission_id=submission_id,
                mode="dry_run",
                provider="direct_emvartai",
                provider_ok=False,
                provider_error_code="NETWORK_DISABLED",
                provider_response_raw="network is disabled",
                event_status="blocked",
            )
            db.commit()

            submission = result["submission"]
            self.assertEqual(submission.last_error_code, "NETWORK_DISABLED")
            self.assertIsNotNone(submission.last_attempt_at)
            self.assertIsNotNone(submission.updated_at)
            self.assertGreaterEqual(submission.updated_at, submission.last_attempt_at)


if __name__ == "__main__":
    unittest.main()
