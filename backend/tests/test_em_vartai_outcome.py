from __future__ import annotations

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.integrations.customs.em_vartai_outcome import apply_transport_result
from app.integrations.customs.em_vartai_transport import TransportResult


class TestEmVartaiOutcome(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
        with cls.engine.begin() as conn:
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
        cls.SessionLocal = sessionmaker(bind=cls.engine, autocommit=False, autoflush=False, future=True)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.engine.dispose()

    def setUp(self) -> None:
        with self.engine.begin() as conn:
            conn.execute(text("DELETE FROM order_submission_events"))
            conn.execute(text("DELETE FROM order_submission_attempts"))
            conn.execute(text("DELETE FROM order_submissions"))
            now = datetime.now(timezone.utc)
            conn.execute(
                text(
                    """
                    INSERT INTO order_submissions (
                        id, order_id, transport, status, lrn, mrn, sha256, created_at, updated_at
                    ) VALUES (
                        1, 1, 'direct_emvartai', 'submitted', 'LRN-1', 'MRN-1', :sha, :now, :now
                    ),
                    (
                        2, 2, 'direct_emvartai', 'submitted', 'LRN-2', 'MRN-2', :sha, :now, :now
                    )
                    """
                ),
                {"sha": "0" * 64, "now": now},
            )

    def test_success_ie599_transitions_to_accepted(self) -> None:
        with self.SessionLocal() as db:
            result = TransportResult(
                ok=True,
                http_status=200,
                error_code=None,
                response_xml="<Mock>ok</Mock>",
                remote_message_id="rm-1",
                message_type="IE599",
            )
            out = apply_transport_result(db, 1, result, provider="em_vartai_sync", mode="dry_run", sync_tick_id="tick-1")
            db.commit()
            self.assertTrue(out.ok)
            self.assertEqual(out.status, "accepted")

            status = db.execute(text("SELECT status FROM order_submissions WHERE id = 1")).scalar_one()
            self.assertEqual(str(status), "accepted")

    def test_soap_fault_transitions_to_rejected(self) -> None:
        with self.SessionLocal() as db:
            result = TransportResult(
                ok=False,
                http_status=200,
                error_code="SOAP_FAULT",
                response_xml="<Fault/>",
                remote_message_id=None,
                message_type=None,
            )
            out = apply_transport_result(db, 2, result, provider="em_vartai_sync", mode="dry_run", sync_tick_id="tick-2")
            db.commit()
            self.assertFalse(out.ok)
            self.assertEqual(out.status, "rejected")

            row = db.execute(
                text("SELECT status, last_error_code, next_retry_at FROM order_submissions WHERE id = 2")
            ).first()
            self.assertEqual(str(row[0]), "rejected")
            self.assertEqual(str(row[1]), "SOAP_FAULT")
            self.assertIsNone(row[2])


if __name__ == "__main__":
    unittest.main()

