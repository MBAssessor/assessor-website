from __future__ import annotations

import unittest
from datetime import datetime, timezone
from pathlib import Path
import shutil
import sys

from sqlalchemy import Column, Integer, Table, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.db.session import Base
from app.core.config import settings
from app.db.order_submissions_repo import create_submission
from app.services.order_submission_lifecycle import change_status
from app.services.order_submission_orchestration import OrchestrationError, approve_submission, submit_dry_run

# Ensure FK target table exists in SQLAlchemy metadata for mapper dependency sorting.
if "orders" not in Base.metadata.tables:
    Table("orders", Base.metadata, Column("id", Integer, primary_key=True))


class TestOrderSubmissionOrchestrationDryRun(unittest.TestCase):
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
                    CREATE UNIQUE INDEX uq_order_submissions_order_id_idempotency_key
                    ON order_submissions(order_id, idempotency_key)
                    WHERE idempotency_key IS NOT NULL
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

        cls.SessionLocal = sessionmaker(bind=cls.engine, autocommit=False, autoflush=False, future=True)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.engine.dispose()

    def setUp(self) -> None:
        self._orig_emvartai_enabled = settings.EMVARTAI_SOAP_ENABLED
        messages_runtime_dir = BACKEND_DIR / "storage" / "runtime" / "submissions" / "messages"
        if messages_runtime_dir.exists():
            shutil.rmtree(messages_runtime_dir, ignore_errors=True)
        with self.engine.begin() as conn:
            conn.execute(text("DELETE FROM order_submission_messages"))
            conn.execute(text("DELETE FROM order_submission_events"))
            conn.execute(text("DELETE FROM order_submission_attempts"))
            conn.execute(text("DELETE FROM order_submissions"))
            conn.execute(text("DELETE FROM orders"))
            conn.execute(text("INSERT INTO orders(id) VALUES (1)"))

    def tearDown(self) -> None:
        settings.EMVARTAI_SOAP_ENABLED = self._orig_emvartai_enabled

    def _create_attempt(self, db: Session, *, transport: str, key: str | None = None):
        return create_submission(
            db,
            order_id=1,
            transport=transport,
            status="draft",
            sha256="0" * 64,
            idempotency_key=key,
            uploaded_at=datetime.now(timezone.utc),
        )

    def test_idempotent_create_reuses_same_submission(self) -> None:
        with self.SessionLocal() as db:
            first = self._create_attempt(db, transport="direct_emvartai", key="k1")
            second = self._create_attempt(db, transport="direct_emvartai", key="k1")
            db.commit()
            self.assertEqual(first.id, second.id)

    def test_approve_transition_guard(self) -> None:
        with self.SessionLocal() as db:
            row = self._create_attempt(db, transport="direct_emvartai")
            with self.assertRaises(OrchestrationError):
                approve_submission(db, submission_id=row.id, actor_user_id=1)

            change_status(row, "validated", reason="unit")
            db.flush()
            approved = approve_submission(db, submission_id=row.id, actor_user_id=1)
            db.commit()
            self.assertEqual(approved.status, "ready_to_submit")

    def test_submit_dry_run_disabled_sets_blocked(self) -> None:
        settings.EMVARTAI_SOAP_ENABLED = False
        with self.SessionLocal() as db:
            row = self._create_attempt(db, transport="direct_emvartai")
            change_status(row, "validated", reason="unit")
            change_status(row, "ready_to_submit", reason="unit")
            db.flush()

            updated = submit_dry_run(db, submission_id=row.id, actor_user_id=1)
            db.commit()
            self.assertEqual(updated.status, "blocked")
            self.assertEqual(updated.last_error_code, "emvartai_disabled")
            self.assertEqual(updated.last_attempt_no, 1)
            self.assertFalse(updated.last_provider_ok)
            attempts_count = db.execute(
                text("SELECT COUNT(*) FROM order_submission_attempts WHERE order_submission_id = :sid"),
                {"sid": row.id},
            ).scalar_one()
            events_count = db.execute(
                text("SELECT COUNT(*) FROM order_submission_events WHERE order_submission_id = :sid"),
                {"sid": row.id},
            ).scalar_one()
            outbound_count = db.execute(
                text(
                    """
                    SELECT COUNT(*)
                    FROM order_submission_messages
                    WHERE order_submission_id = :sid AND direction = 'outbound'
                    """
                ),
                {"sid": row.id},
            ).scalar_one()
            inbound_count = db.execute(
                text(
                    """
                    SELECT COUNT(*)
                    FROM order_submission_messages
                    WHERE order_submission_id = :sid AND direction = 'inbound'
                    """
                ),
                {"sid": row.id},
            ).scalar_one()
            payload_path = db.execute(
                text(
                    """
                    SELECT payload_path
                    FROM order_submission_messages
                    WHERE order_submission_id = :sid
                    ORDER BY id ASC
                    LIMIT 1
                    """
                ),
                {"sid": row.id},
            ).scalar_one()
            self.assertEqual(int(attempts_count), 1)
            self.assertEqual(int(events_count), 1)
            self.assertGreaterEqual(int(outbound_count), 1)
            self.assertGreaterEqual(int(inbound_count), 1)
            self.assertTrue(bool(payload_path))
            payload_file = (BACKEND_DIR / str(payload_path)).resolve()
            self.assertTrue(payload_file.exists())

    def test_submit_dry_run_enabled_not_implemented_sets_error(self) -> None:
        settings.EMVARTAI_SOAP_ENABLED = True
        with self.SessionLocal() as db:
            row = self._create_attempt(db, transport="direct_emvartai")
            change_status(row, "validated", reason="unit")
            change_status(row, "ready_to_submit", reason="unit")
            db.flush()

            updated = submit_dry_run(db, submission_id=row.id, actor_user_id=1)
            db.commit()
            self.assertEqual(updated.status, "error")
            self.assertEqual(updated.last_error_code, "emvartai_not_implemented")
            self.assertEqual(updated.last_attempt_no, 1)
            self.assertFalse(updated.last_provider_ok)
            direction_rows = db.execute(
                text(
                    """
                    SELECT direction, COUNT(*)
                    FROM order_submission_messages
                    WHERE order_submission_id = :sid
                    GROUP BY direction
                    """
                ),
                {"sid": row.id},
            ).all()
            counts = {str(r[0]): int(r[1]) for r in direction_rows}
            self.assertGreaterEqual(counts.get("outbound", 0), 1)
            self.assertGreaterEqual(counts.get("inbound", 0), 1)

    def test_submit_dry_run_network_disabled_maps_to_failed(self) -> None:
        settings.EMVARTAI_SOAP_ENABLED = False
        with self.SessionLocal() as db:
            row = self._create_attempt(db, transport="direct_emvartai")
            row.status = "queued"
            db.flush()

            updated = submit_dry_run(db, submission_id=row.id, actor_user_id=1)
            db.commit()
            self.assertEqual(updated.status, "failed")
            self.assertEqual(int(updated.retry_count or 0), 1)
            self.assertIsNone(updated.next_retry_at)
            self.assertEqual(updated.last_error_code, "NETWORK_DISABLED")


if __name__ == "__main__":
    unittest.main()
