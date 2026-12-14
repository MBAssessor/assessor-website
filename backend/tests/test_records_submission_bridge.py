from __future__ import annotations

import json
import sys
import unittest
from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.integrations.records_submission_bridge import build_submission_from_record  # noqa: E402


class TestRecordsSubmissionBridge(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
        with cls.engine.begin() as conn:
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
        cls.SessionLocal = sessionmaker(bind=cls.engine, autocommit=False, autoflush=False, future=True)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.engine.dispose()

    def setUp(self) -> None:
        with self.engine.begin() as conn:
            conn.execute(text("DELETE FROM record_datasets"))
            conn.execute(text("DELETE FROM records"))
            conn.execute(
                text(
                    """
                    INSERT INTO records (
                        id, client_id, record_type, status, mrn, lrn, reference_no, created_at, updated_at
                    )
                    VALUES (1, 1, 'EX', 'draft', 'MRN1', 'LRN1', 'REF1', :created_at, :updated_at)
                    """
                ),
                {"created_at": datetime.utcnow(), "updated_at": datetime.utcnow()},
            )
            conn.execute(
                text(
                    """
                    INSERT INTO record_datasets (
                        id, record_id, version_no, dataset_json, dataset_sha256, status, created_at, created_by_user_id
                    )
                    VALUES (
                        10, 1, 3, :dataset_json, 'sha-dataset', 'frozen', :created_at, 5
                    )
                    """
                ),
                {
                    "dataset_json": json.dumps(
                        {
                            "schema_version": "v1",
                            "record_type": "EX",
                            "goods_items": [{"line_no": 1, "commodity_code": "123456"}],
                        }
                    ),
                    "created_at": datetime.utcnow(),
                },
            )

    def test_build_submission_is_deterministic(self) -> None:
        with self.SessionLocal() as db:
            first = build_submission_from_record(db=db, record_id=1, dataset_id=10)
            second = build_submission_from_record(db=db, record_id=1, dataset_id=10)
        self.assertEqual(first["payload_hash"], second["payload_hash"])
        self.assertEqual(first["payload_size_bytes"], second["payload_size_bytes"])
        self.assertEqual(first["record"]["id"], 1)
        self.assertEqual(first["dataset"]["id"], 10)


if __name__ == "__main__":
    unittest.main()
