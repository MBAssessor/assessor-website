from __future__ import annotations

import json
import sys
import unittest
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import HTTPException, Response
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from starlette.requests import Request

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.api.v1.endpoints.agent import (  # noqa: E402
    claim_next_agent_job,
    pair_agent,
    submit_agent_job_result,
)
from app.schemas.agent import AgentJobResultIn, AgentPairIn  # noqa: E402


@dataclass
class _Role:
    name: str


@dataclass
class _User:
    id: int
    client_id: int
    role: _Role
    is_active: bool = True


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


class TestAgentApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from app.models.client import Client

        cls.engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
        Client.__table__.create(cls.engine)
        with cls.engine.begin() as conn:
            conn.execute(text("INSERT INTO clients (id, name) VALUES (1, 'Test client')"))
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
            conn.execute(
                text(
                    """
                    CREATE TABLE sessions (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL,
                        token_hash TEXT NOT NULL,
                        created_at DATETIME NOT NULL,
                        expires_at DATETIME NOT NULL
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE TABLE agent_pairings (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        pairing_code TEXT NOT NULL,
                        user_id INTEGER NOT NULL,
                        client_id INTEGER NOT NULL,
                        expires_at DATETIME NOT NULL,
                        used_at DATETIME,
                        paired_device_id INTEGER,
                        created_at DATETIME NOT NULL
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE TABLE agent_devices (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL,
                        client_id INTEGER NOT NULL,
                        device_name TEXT NOT NULL,
                        is_active BOOLEAN NOT NULL,
                        last_seen_at DATETIME,
                        created_at DATETIME NOT NULL
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE TABLE records (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        client_id INTEGER NOT NULL,
                        record_type TEXT NOT NULL,
                        status TEXT NOT NULL,
                        is_archived BOOLEAN NOT NULL DEFAULT FALSE,
                        archived_at DATETIME,
                        created_at DATETIME NOT NULL,
                        updated_at DATETIME NOT NULL
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE TABLE record_datasets (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        record_id INTEGER NOT NULL,
                        version_no INTEGER NOT NULL,
                        dataset_json TEXT NOT NULL,
                        dataset_sha256 TEXT NOT NULL,
                        status TEXT NOT NULL,
                        created_at DATETIME NOT NULL,
                        created_by_user_id INTEGER
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE TABLE record_submissions (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        record_id INTEGER NOT NULL,
                        dataset_id INTEGER NOT NULL,
                        submit_mode TEXT NOT NULL,
                        status TEXT NOT NULL,
                        error_code TEXT,
                        error_message TEXT,
                        created_at DATETIME NOT NULL,
                        updated_at DATETIME NOT NULL,
                        created_by_user_id INTEGER
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE TABLE agent_jobs (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        record_id INTEGER NOT NULL,
                        submission_id INTEGER NOT NULL,
                        dataset_id INTEGER NOT NULL,
                        client_id INTEGER NOT NULL,
                        status TEXT NOT NULL,
                        payload_json TEXT NOT NULL,
                        payload_hash TEXT NOT NULL,
                        result_summary_json TEXT,
                        error_class TEXT,
                        claimed_by_device_id INTEGER,
                        claimed_at DATETIME,
                        completed_at DATETIME,
                        created_at DATETIME NOT NULL,
                        updated_at DATETIME NOT NULL
                    )
                    """
                )
            )
        cls.SessionLocal = sessionmaker(bind=cls.engine, autocommit=False, autoflush=False, future=True)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.engine.dispose()

    def setUp(self) -> None:
        now = datetime.utcnow()
        with self.engine.begin() as conn:
            for table in (
                "audit_log",
                "sessions",
                "agent_jobs",
                "agent_pairings",
                "agent_devices",
                "record_submissions",
                "record_datasets",
                "records",
            ):
                conn.execute(text(f"DELETE FROM {table}"))
            conn.execute(
                text(
                    """
                    INSERT INTO records (id, client_id, record_type, status, created_at, updated_at)
                    VALUES (1, 1, 'IM', 'draft', :now, :now)
                    """
                ),
                {"now": now},
            )
            conn.execute(
                text(
                    """
                    INSERT INTO record_datasets (id, record_id, version_no, dataset_json, dataset_sha256, status, created_at, created_by_user_id)
                    VALUES (10, 1, 1, :dataset_json, 'sha1', 'frozen', :now, 1)
                    """
                ),
                {"dataset_json": json.dumps({"schema_version": "v1"}), "now": now},
            )
            conn.execute(
                text(
                    """
                    INSERT INTO record_submissions (id, record_id, dataset_id, submit_mode, status, created_at, updated_at, created_by_user_id)
                    VALUES (20, 1, 10, 'real', 'armed', :now, :now, 1)
                    """
                ),
                {"now": now},
            )

    def test_pairing_code_expiry(self) -> None:
        with self.SessionLocal() as db:
            now = datetime.utcnow()
            db.execute(
                text(
                    """
                    INSERT INTO agent_pairings (pairing_code, user_id, client_id, expires_at, used_at, created_at)
                    VALUES ('EXPIRED1', 1, 1, :expires_at, NULL, :created_at)
                    """
                ),
                {"expires_at": now - timedelta(minutes=1), "created_at": now},
            )
            db.commit()
            with self.assertRaises(HTTPException) as ctx:
                pair_agent(
                    payload=AgentPairIn(pairing_code="EXPIRED1", device_name="agent-a"),
                    request=_request("/api/agent/pair"),
                    response=Response(),
                    db=db,
                )
            self.assertEqual(ctx.exception.status_code, 401)

    def test_pairing_success_sets_session(self) -> None:
        with self.SessionLocal() as db:
            now = datetime.utcnow()
            db.execute(
                text(
                    """
                    INSERT INTO agent_pairings (pairing_code, user_id, client_id, expires_at, used_at, created_at)
                    VALUES ('PAIR1234', 5, 1, :expires_at, NULL, :created_at)
                    """
                ),
                {"expires_at": now + timedelta(minutes=5), "created_at": now},
            )
            db.commit()
            response = Response()
            out = pair_agent(
                payload=AgentPairIn(pairing_code="PAIR1234", device_name="agent-win"),
                request=_request("/api/agent/pair"),
                response=response,
                db=db,
            )
            self.assertTrue(out.paired)
            self.assertEqual(out.client_id, 1)
            sessions_count = db.execute(text("SELECT COUNT(*) FROM sessions")).scalar_one()
            self.assertEqual(int(sessions_count), 1)

    def test_agent_job_claim_and_result_flow(self) -> None:
        with self.SessionLocal() as db:
            now = datetime.utcnow()
            db.execute(
                text(
                    """
                    INSERT INTO agent_devices (id, user_id, client_id, device_name, is_active, last_seen_at, created_at)
                    VALUES (30, 7, 1, 'agent-win', TRUE, :now, :now)
                    """
                ),
                {"now": now},
            )
            db.execute(
                text(
                    """
                    INSERT INTO agent_jobs (
                        id, record_id, submission_id, dataset_id, client_id, status, payload_json, payload_hash, created_at, updated_at
                    )
                    VALUES (
                        40, 1, 20, 10, 1, 'queued', :payload_json, 'hash40', :now, :now
                    )
                    """
                ),
                {"payload_json": json.dumps({"request_xml": "<xml/>"}), "now": now},
            )
            db.commit()

            job = claim_next_agent_job(
                device_id=30,
                request=_request("/api/agent/jobs/next", method="GET"),
                db=db,
                current_user=_User(id=7, client_id=1, role=_Role("client")),
            )
            self.assertIsNotNone(job)
            self.assertEqual(job.status, "claimed")

            out = submit_agent_job_result(
                job_id=40,
                payload=AgentJobResultIn(status="done", http_status=200, diag_excerpt="OK"),
                request=_request("/api/agent/jobs/40/result"),
                db=db,
                current_user=_User(id=7, client_id=1, role=_Role("client")),
            )
            self.assertEqual(out.status, "done")
            event = db.execute(
                text(
                    "SELECT event_type FROM audit_log WHERE event_type='agent.job_completed' ORDER BY id DESC LIMIT 1"
                )
            ).first()
            self.assertIsNotNone(event)
            summary = db.execute(
                text("SELECT result_summary_json FROM agent_jobs WHERE id=40")
            ).scalar_one()
            summary_d = json.loads(summary)
            self.assertIn("http_status", summary_d)
            self.assertIn("response_sha256", summary_d)
            self.assertIn("response_excerpt", summary_d)
            self.assertIn("error_class", summary_d)
            self.assertIn("duration_ms", summary_d)

    def test_agent_job_payload_normalization(self) -> None:
        with self.SessionLocal() as db:
            now = datetime.utcnow()
            db.execute(
                text(
                    """
                    INSERT INTO agent_devices (id, user_id, client_id, device_name, is_active, last_seen_at, created_at)
                    VALUES (32, 7, 1, 'agent-win', TRUE, :now, :now)
                    """
                ),
                {"now": now},
            )
            db.execute(
                text(
                    """
                    INSERT INTO agent_jobs (
                        id, record_id, submission_id, dataset_id, client_id, status, payload_json, payload_hash, created_at, updated_at
                    )
                    VALUES (
                        41, 1, 20, 10, 1, 'queued', :payload_json, 'hash41', :now, :now
                    )
                    """
                ),
                {
                    "payload_json": json.dumps(
                        {
                            "target_url": " https://example.test ",
                            "timeout_seconds": "invalid",
                            "headers": {"X-Req": 1},
                            "method": "bad",
                        }
                    ),
                    "now": now,
                },
            )
            db.commit()

            job = claim_next_agent_job(
                device_id=32,
                request=_request("/api/agent/jobs/next", method="GET"),
                db=db,
                current_user=_User(id=7, client_id=1, role=_Role("client")),
            )
            self.assertIsNotNone(job)
            self.assertEqual(job.payload_json.target_url, "https://example.test")
            self.assertEqual(job.payload_json.timeout_seconds, 30)
            self.assertEqual(job.payload_json.method, "POST")
            self.assertEqual(job.payload_json.headers.get("X-Req"), "1")

    def test_agent_job_scope_isolated(self) -> None:
        with self.SessionLocal() as db:
            now = datetime.utcnow()
            db.execute(
                text(
                    """
                    INSERT INTO agent_devices (id, user_id, client_id, device_name, is_active, last_seen_at, created_at)
                    VALUES (31, 8, 2, 'agent-other', TRUE, :now, :now)
                    """
                ),
                {"now": now},
            )
            db.commit()
            with self.assertRaises(HTTPException) as ctx:
                claim_next_agent_job(
                    device_id=31,
                    request=_request("/api/agent/jobs/next", method="GET"),
                    db=db,
                    current_user=_User(id=7, client_id=1, role=_Role("client")),
                )
            self.assertEqual(ctx.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
