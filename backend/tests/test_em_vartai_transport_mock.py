from __future__ import annotations

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import httpx
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import settings
from app.integrations.customs.em_vartai_transport import EmVartaiTransportClient


class _StubResponse:
    def __init__(self, status_code: int, text: str) -> None:
        self.status_code = status_code
        self.text = text


class _StubClient:
    def __init__(self, response: _StubResponse | None = None, exc: Exception | None = None, **_: object) -> None:
        self._response = response
        self._exc = exc

    def __enter__(self) -> "_StubClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:  # type: ignore[no-untyped-def]
        return False

    def post(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        if self._exc is not None:
            raise self._exc
        if self._response is None:
            raise AssertionError("stub_response_missing")
        return self._response


class TestEmVartaiTransportMock(unittest.TestCase):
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
        self._orig_network_enabled = settings.EM_VARTAI_NETWORK_ENABLED
        with self.engine.begin() as conn:
            conn.execute(text("DELETE FROM order_submission_messages"))
            conn.execute(text("DELETE FROM order_submission_events"))
            conn.execute(text("DELETE FROM order_submissions"))
            conn.execute(text("DELETE FROM integration_modules"))
            conn.execute(
                text(
                    """
                    INSERT INTO integration_modules (
                        module_name, enabled, network_enabled, sync_enabled, updated_at, updated_by, comment
                    ) VALUES (
                        'em_vartai', 1, 0, 1, :now, 'test', 'mock mode'
                    )
                    """
                ),
                {"now": datetime.now(timezone.utc)},
            )

    def tearDown(self) -> None:
        settings.EM_VARTAI_NETWORK_ENABLED = self._orig_network_enabled

    def _insert_submission(self, submission_id: int) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO order_submissions (
                        id, order_id, transport, status, lrn, mrn, sha256, created_at, updated_at
                    ) VALUES (
                        :id, 1, 'direct_emvartai', 'submitted', 'LRN-1', 'MRN-1', :sha, :now, :now
                    )
                    """
                ),
                {"id": int(submission_id), "sha": "0" * 64, "now": datetime.now(timezone.utc)},
            )

    def _enable_real_path(self) -> None:
        settings.EM_VARTAI_NETWORK_ENABLED = True
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    """
                    UPDATE integration_modules
                    SET enabled = 1, sync_enabled = 1, network_enabled = 1, updated_at = :now
                    WHERE module_name = 'em_vartai'
                    """
                ),
                {"now": datetime.now(timezone.utc)},
            )

    def test_mock_success_records_outbound_and_inbound_messages(self) -> None:
        settings.EM_VARTAI_NETWORK_ENABLED = False
        self._insert_submission(1)

        with self.SessionLocal() as db:
            client = EmVartaiTransportClient(db)
            result = client.send(
                "pollStatus",
                "<MockBody>ok</MockBody>",
                correlation={"submission_id": 1, "submission_status": "submitted", "lrn": "LRN-1", "mrn": "MRN-1"},
            )
            db.commit()

        self.assertTrue(result.ok)
        self.assertEqual(result.message_type, "IE599")
        with self.SessionLocal() as db:
            out_cnt = int(
                db.execute(
                    text(
                        """
                        SELECT COUNT(*)
                        FROM order_submission_messages
                        WHERE order_submission_id = 1 AND direction = 'outbound'
                        """
                    )
                ).scalar_one()
            )
            in_cnt = int(
                db.execute(
                    text(
                        """
                        SELECT COUNT(*)
                        FROM order_submission_messages
                        WHERE order_submission_id = 1 AND direction = 'inbound'
                        """
                    )
                ).scalar_one()
            )
            evt_cnt = int(
                db.execute(
                    text(
                        """
                        SELECT COUNT(*)
                        FROM order_submission_events
                        WHERE order_submission_id = 1
                          AND event_type IN ('transport_request_sent', 'transport_response_received')
                        """
                    )
                ).scalar_one()
            )
        self.assertEqual(out_cnt, 1)
        self.assertEqual(in_cnt, 1)
        self.assertGreaterEqual(evt_cnt, 2)

    def test_mock_fault_returns_soap_fault_error_code(self) -> None:
        settings.EM_VARTAI_NETWORK_ENABLED = False
        self._insert_submission(2)

        with self.SessionLocal() as db:
            client = EmVartaiTransportClient(db)
            result = client.send(
                "pollStatus",
                "<MockBody>fault</MockBody>",
                correlation={"submission_id": 2, "submission_status": "submitted", "force_fault": True},
            )
            db.commit()

        self.assertFalse(result.ok)
        self.assertEqual(result.error_code, "SOAP_FAULT")

    def test_real_path_timeout_maps_to_timeout(self) -> None:
        self._insert_submission(3)
        self._enable_real_path()

        with self.SessionLocal() as db:
            client = EmVartaiTransportClient(db)
            with patch.object(client, "_resolve_endpoint_url", return_value="https://example.invalid/ws"), patch.object(
                client, "_resolve_tls_config", return_value=("cert.pem", "key.pem", True)
            ), patch(
                "app.integrations.customs.em_vartai_transport.httpx.Client",
                side_effect=lambda **kw: _StubClient(exc=httpx.TimeoutException("timeout"), **kw),
            ):
                result = client.send("pollStatus", "<MockBody/>", correlation={"submission_id": 3, "submission_status": "submitted"})
                db.commit()

        self.assertFalse(result.ok)
        self.assertEqual(result.error_code, "TIMEOUT")

    def test_real_path_503_maps_to_http_5xx(self) -> None:
        self._insert_submission(4)
        self._enable_real_path()

        with self.SessionLocal() as db:
            client = EmVartaiTransportClient(db)
            with patch.object(client, "_resolve_endpoint_url", return_value="https://example.invalid/ws"), patch.object(
                client, "_resolve_tls_config", return_value=("cert.pem", "key.pem", True)
            ), patch(
                "app.integrations.customs.em_vartai_transport.httpx.Client",
                side_effect=lambda **kw: _StubClient(
                    response=_StubResponse(
                        503,
                        '<?xml version="1.0"?><soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/"><soapenv:Body><Status>ERR</Status></soapenv:Body></soapenv:Envelope>',
                    ),
                    **kw,
                ),
            ):
                result = client.send("pollStatus", "<MockBody/>", correlation={"submission_id": 4, "submission_status": "submitted"})
                db.commit()

        self.assertFalse(result.ok)
        self.assertEqual(result.error_code, "HTTP_5XX")
        self.assertEqual(result.http_status, 503)

    def test_real_path_429_maps_to_http_429(self) -> None:
        self._insert_submission(5)
        self._enable_real_path()

        with self.SessionLocal() as db:
            client = EmVartaiTransportClient(db)
            with patch.object(client, "_resolve_endpoint_url", return_value="https://example.invalid/ws"), patch.object(
                client, "_resolve_tls_config", return_value=("cert.pem", "key.pem", True)
            ), patch(
                "app.integrations.customs.em_vartai_transport.httpx.Client",
                side_effect=lambda **kw: _StubClient(
                    response=_StubResponse(
                        429,
                        '<?xml version="1.0"?><soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/"><soapenv:Body><Status>RATE_LIMIT</Status></soapenv:Body></soapenv:Envelope>',
                    ),
                    **kw,
                ),
            ):
                result = client.send("pollStatus", "<MockBody/>", correlation={"submission_id": 5, "submission_status": "submitted"})
                db.commit()

        self.assertFalse(result.ok)
        self.assertEqual(result.error_code, "HTTP_429")
        self.assertEqual(result.http_status, 429)

    def test_real_path_tls_error_maps_to_tls_code(self) -> None:
        self._insert_submission(6)
        self._enable_real_path()

        with self.SessionLocal() as db:
            client = EmVartaiTransportClient(db)
            with patch.object(client, "_resolve_endpoint_url", return_value="https://example.invalid/ws"), patch.object(
                client, "_resolve_tls_config", return_value=("cert.pem", "key.pem", True)
            ), patch(
                "app.integrations.customs.em_vartai_transport.httpx.Client",
                side_effect=lambda **kw: _StubClient(exc=httpx.ConnectError("certificate unknown"), **kw),
            ):
                result = client.send("pollStatus", "<MockBody/>", correlation={"submission_id": 6, "submission_status": "submitted"})
                db.commit()

        self.assertFalse(result.ok)
        self.assertIn(result.error_code, {"TLS_CERT_UNKNOWN", "TLS_HANDSHAKE_FAILED"})


if __name__ == "__main__":
    unittest.main()
