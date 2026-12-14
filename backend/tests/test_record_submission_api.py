from __future__ import annotations

import json
import sys
import unittest
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from starlette.requests import Request

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.api.v1.endpoints.records import (  # noqa: E402
    arm_record_submission,
    create_record_dataset,
    enqueue_agent_http_job,
    freeze_record_dataset,
    list_record_submissions,
    submit_record_submission,
    validate_record_dataset,
)
from app.core.config import settings  # noqa: E402
from app.schemas.record import (  # noqa: E402
    RecordAgentHttpJobEnqueueIn,
    RecordDatasetCreateIn,
    RecordSubmissionArmIn,
)


@dataclass
class _Role:
    name: str


@dataclass
class _User:
    id: int
    client_id: int
    role: _Role


def _request(path: str) -> Request:
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": path,
            "headers": [],
            "client": ("127.0.0.1", 12345),
        }
    )


def _dataset(record_type: str = "EX") -> dict:
    return {
        "schema_version": "v1",
        "record_type": record_type,
        "goods_items": [
            {
                "line_no": 1,
                "commodity_code": "123456",
                "description": "Goods",
                "gross_mass": 10.5,
                "net_mass": 9.8,
            }
        ],
    }


class TestRecordSubmissionApi(unittest.TestCase):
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
                        mrn TEXT,
                        lrn TEXT,
                        reference_no TEXT,
                        declarant_snapshot_json TEXT,
                        consignor_snapshot_json TEXT,
                        consignee_snapshot_json TEXT,
                        carrier_snapshot_json TEXT,
                        customs_office_code TEXT,
                        procedure_code TEXT,
                        last_message_type TEXT,
                        last_message_at DATETIME,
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
                        created_by_user_id INTEGER,
                        UNIQUE (record_id, version_no)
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
                        created_by_user_id INTEGER,
                        UNIQUE (record_id, dataset_id)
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
        self._orig_network_enabled = bool(settings.EM_VARTAI_NETWORK_ENABLED)
        settings.EM_VARTAI_NETWORK_ENABLED = False
        with self.engine.begin() as conn:
            conn.execute(text("DELETE FROM audit_log"))
            conn.execute(text("DELETE FROM record_submissions"))
            conn.execute(text("DELETE FROM agent_jobs"))
            conn.execute(text("DELETE FROM record_datasets"))
            conn.execute(text("DELETE FROM records"))
            conn.execute(
                text(
                    """
                    INSERT INTO records (
                        id, client_id, record_type, status, created_at, updated_at
                    ) VALUES
                    (1, 1, 'EX', 'draft', :now, :now),
                    (2, 2, 'IM', 'draft', :now, :now)
                    """
                ),
                {"now": datetime.utcnow()},
            )

    def tearDown(self) -> None:
        settings.EM_VARTAI_NETWORK_ENABLED = self._orig_network_enabled

    def _create_dataset(self, db, *, record_id: int = 1, record_type: str = "EX") -> int:
        item = create_record_dataset(
            record_id=record_id,
            payload=RecordDatasetCreateIn(dataset_json=_dataset(record_type=record_type)),
            request=_request(f"/api/records/{record_id}/dataset"),
            db=db,
            current_user=_User(id=10, client_id=1, role=_Role("admin")),
        )
        return int(item.id)

    def test_arm_requires_frozen_dataset(self) -> None:
        with self.SessionLocal() as db:
            dataset_id = self._create_dataset(db)
            with self.assertRaises(HTTPException) as ctx:
                arm_record_submission(
                    record_id=1,
                    dataset_id=dataset_id,
                    payload=RecordSubmissionArmIn(submit_mode="mock"),
                    request=_request(f"/api/records/1/dataset/{dataset_id}/arm_submission"),
                    db=db,
                    current_user=_User(id=10, client_id=1, role=_Role("admin")),
                )
            self.assertEqual(ctx.exception.status_code, 409)
            self.assertEqual(str(ctx.exception.detail), "dataset_not_frozen")

    def test_arm_success_creates_submission(self) -> None:
        with self.SessionLocal() as db:
            dataset_id = self._create_dataset(db)
            validate_record_dataset(
                record_id=1,
                dataset_id=dataset_id,
                request=_request(f"/api/records/1/dataset/{dataset_id}/validate"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            freeze_record_dataset(
                record_id=1,
                dataset_id=dataset_id,
                request=_request(f"/api/records/1/dataset/{dataset_id}/freeze"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            out = arm_record_submission(
                record_id=1,
                dataset_id=dataset_id,
                payload=RecordSubmissionArmIn(submit_mode="mock"),
                request=_request(f"/api/records/1/dataset/{dataset_id}/arm_submission"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            self.assertEqual(out.record_id, 1)
            self.assertEqual(out.dataset_id, dataset_id)
            self.assertEqual(out.status, "armed")

    def test_arm_idempotent_same_record_dataset(self) -> None:
        with self.SessionLocal() as db:
            dataset_id = self._create_dataset(db)
            validate_record_dataset(
                record_id=1,
                dataset_id=dataset_id,
                request=_request(f"/api/records/1/dataset/{dataset_id}/validate"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            freeze_record_dataset(
                record_id=1,
                dataset_id=dataset_id,
                request=_request(f"/api/records/1/dataset/{dataset_id}/freeze"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            first = arm_record_submission(
                record_id=1,
                dataset_id=dataset_id,
                payload=RecordSubmissionArmIn(submit_mode="mock"),
                request=_request(f"/api/records/1/dataset/{dataset_id}/arm_submission"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            second = arm_record_submission(
                record_id=1,
                dataset_id=dataset_id,
                payload=RecordSubmissionArmIn(submit_mode="real"),
                request=_request(f"/api/records/1/dataset/{dataset_id}/arm_submission"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            self.assertEqual(first.id, second.id)
            self.assertEqual(second.submit_mode, "mock")

    def test_submit_mock_accepts(self) -> None:
        with self.SessionLocal() as db:
            dataset_id = self._create_dataset(db)
            validate_record_dataset(
                record_id=1,
                dataset_id=dataset_id,
                request=_request(f"/api/records/1/dataset/{dataset_id}/validate"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            freeze_record_dataset(
                record_id=1,
                dataset_id=dataset_id,
                request=_request(f"/api/records/1/dataset/{dataset_id}/freeze"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            armed = arm_record_submission(
                record_id=1,
                dataset_id=dataset_id,
                payload=RecordSubmissionArmIn(submit_mode="mock"),
                request=_request(f"/api/records/1/dataset/{dataset_id}/arm_submission"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            out = submit_record_submission(
                record_id=1,
                submission_id=armed.id,
                request=_request(f"/api/records/1/submission/{armed.id}/submit"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("manager")),
            )
            self.assertEqual(out.status, "accepted")
            self.assertEqual(out.submit_mode, "mock")

    def test_submit_real_blocked_network_disabled(self) -> None:
        with self.SessionLocal() as db:
            dataset_id = self._create_dataset(db)
            validate_record_dataset(
                record_id=1,
                dataset_id=dataset_id,
                request=_request(f"/api/records/1/dataset/{dataset_id}/validate"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            freeze_record_dataset(
                record_id=1,
                dataset_id=dataset_id,
                request=_request(f"/api/records/1/dataset/{dataset_id}/freeze"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            armed = arm_record_submission(
                record_id=1,
                dataset_id=dataset_id,
                payload=RecordSubmissionArmIn(submit_mode="real"),
                request=_request(f"/api/records/1/dataset/{dataset_id}/arm_submission"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            with self.assertRaises(HTTPException) as ctx:
                submit_record_submission(
                    record_id=1,
                    submission_id=armed.id,
                    request=_request(f"/api/records/1/submission/{armed.id}/submit"),
                    db=db,
                    current_user=_User(id=10, client_id=1, role=_Role("admin")),
                )
            self.assertEqual(ctx.exception.status_code, 409)
            self.assertEqual(str(ctx.exception.detail), "NETWORK_DISABLED")
            prepared = db.execute(
                text(
                    "SELECT event_type FROM audit_log WHERE event_type='submission.real_prepared' ORDER BY id DESC LIMIT 1"
                )
            ).first()
            self.assertIsNotNone(prepared)

    def test_list_submissions_history(self) -> None:
        with self.SessionLocal() as db:
            dataset_id = self._create_dataset(db)
            validate_record_dataset(
                record_id=1,
                dataset_id=dataset_id,
                request=_request(f"/api/records/1/dataset/{dataset_id}/validate"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            freeze_record_dataset(
                record_id=1,
                dataset_id=dataset_id,
                request=_request(f"/api/records/1/dataset/{dataset_id}/freeze"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            armed = arm_record_submission(
                record_id=1,
                dataset_id=dataset_id,
                payload=RecordSubmissionArmIn(submit_mode="mock"),
                request=_request(f"/api/records/1/dataset/{dataset_id}/arm_submission"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            submit_record_submission(
                record_id=1,
                submission_id=armed.id,
                request=_request(f"/api/records/1/submission/{armed.id}/submit"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            rows = list_record_submissions(
                record_id=1,
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("manager")),
            )
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].status, "accepted")

    def test_rbac_client_isolated_404(self) -> None:
        with self.SessionLocal() as db:
            with self.assertRaises(HTTPException) as ctx:
                list_record_submissions(
                    record_id=2,
                    db=db,
                    current_user=_User(id=7, client_id=1, role=_Role("client")),
                )
            self.assertEqual(ctx.exception.status_code, 404)

    def test_enqueue_agent_http_job_admin_only(self) -> None:
        with self.SessionLocal() as db:
            dataset_id = self._create_dataset(db)
            validate_record_dataset(
                record_id=1,
                dataset_id=dataset_id,
                request=_request(f"/api/records/1/dataset/{dataset_id}/validate"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            freeze_record_dataset(
                record_id=1,
                dataset_id=dataset_id,
                request=_request(f"/api/records/1/dataset/{dataset_id}/freeze"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            armed = arm_record_submission(
                record_id=1,
                dataset_id=dataset_id,
                payload=RecordSubmissionArmIn(submit_mode="real"),
                request=_request(f"/api/records/1/dataset/{dataset_id}/arm_submission"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            out = enqueue_agent_http_job(
                record_id=1,
                submission_id=armed.id,
                payload=RecordAgentHttpJobEnqueueIn(
                    target_url="http://127.0.0.1:8000/api/health",
                    method="POST",
                    headers={"Content-Type": "text/xml"},
                    body="<health/>",
                    timeout_seconds=10,
                    verify_server_tls=True,
                    allow_redirects=False,
                ),
                request=_request(f"/api/records/1/submission/{armed.id}/enqueue_agent_http_job"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            self.assertEqual(out.status, "queued")
            row = db.execute(
                text("SELECT status, payload_json, payload_hash FROM agent_jobs WHERE id=:id"),
                {"id": int(out.job_id)},
            ).mappings().first()
            self.assertIsNotNone(row)
            self.assertEqual(str(row["status"]), "queued")
            payload_json = json.loads(str(row["payload_json"]))
            self.assertEqual(payload_json["target_url"], "http://127.0.0.1:8000/api/health")
            self.assertEqual(payload_json["method"], "POST")
            self.assertTrue(str(row["payload_hash"]))


if __name__ == "__main__":
    unittest.main()
