from __future__ import annotations

import json
import sys
import unittest
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from starlette.requests import Request

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.api.v1.endpoints.records import (  # noqa: E402
    archive_record,
    create_record,
    link_record_document,
    list_records,
)
from app.schemas.record import RecordCreateIn, RecordDocumentLinkIn  # noqa: E402


@dataclass
class _Role:
    name: str


@dataclass
class _User:
    id: int
    client_id: int
    role: _Role
    is_active: bool = True


def _request(path: str = "/api/records") -> Request:
    scope = {
        "type": "http",
        "method": "POST",
        "path": path,
        "headers": [],
        "client": ("127.0.0.1", 12345),
    }
    return Request(scope)


class TestRecordsApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from app.models.client import Client

        cls.engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
        Client.__table__.create(cls.engine)
        from app.models.order_submission import OrderSubmission
        OrderSubmission.__table__.create(cls.engine)
        with cls.engine.begin() as conn:
            conn.execute(text('''CREATE TABLE order_submission_attempts (
                id INTEGER PRIMARY KEY, order_submission_id INTEGER, attempt_no INTEGER,
                mode TEXT, provider TEXT, provider_ok BOOLEAN, provider_error_code TEXT,
                created_at DATETIME)'''))
            conn.execute(text("CREATE TABLE lrn_sequences (year_yy TEXT, user_code TEXT, last_seq INTEGER, PRIMARY KEY(year_yy,user_code))"))
            conn.execute(text("CREATE TABLE roles (id INTEGER PRIMARY KEY, name TEXT)"))
            conn.execute(
                text(
                    """
                    CREATE TABLE users (
                        id INTEGER PRIMARY KEY,
                        email TEXT,
                        password_hash TEXT,
                        is_active BOOLEAN,
                        client_id INTEGER,
                        role_id INTEGER
                    )
                    """
                )
            )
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
                    CREATE TABLE documents (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        client_id INTEGER NOT NULL,
                        filename_original TEXT NOT NULL,
                        mime TEXT NOT NULL,
                        size_bytes INTEGER NOT NULL,
                        sha256 TEXT NOT NULL,
                        storage_key TEXT NOT NULL,
                        source TEXT NOT NULL,
                        uploaded_by_user_id INTEGER,
                        uploaded_at DATETIME NOT NULL
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE TABLE record_documents (
                        record_id INTEGER NOT NULL,
                        document_id INTEGER NOT NULL,
                        link_type TEXT NOT NULL,
                        linked_at DATETIME NOT NULL,
                        PRIMARY KEY (record_id, document_id)
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE TABLE customs_messages (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        record_id INTEGER NOT NULL,
                        client_id INTEGER NOT NULL,
                        direction TEXT NOT NULL,
                        message_type TEXT NOT NULL,
                        received_at DATETIME,
                        storage_key TEXT,
                        summary_json TEXT,
                        raw_hash TEXT,
                        created_at DATETIME NOT NULL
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
                        created_by_user_id INTEGER
                    )
                    """
                )
            )
        # The real template save creates immutable per-version XML receipts.
        # Mirror the installed 0194 schema in this private SQLite fixture; do
        # not mock/bypass persist_for_save or touch a shared application DB.
        with cls.engine.begin() as conn:
            conn.execute(text("""
                CREATE TABLE record_dataset_xml_artifacts (
                    dataset_id INTEGER PRIMARY KEY REFERENCES record_datasets(id),
                    record_id INTEGER NOT NULL REFERENCES records(id),
                    dataset_version INTEGER NOT NULL CHECK(dataset_version>0),
                    dataset_sha256 TEXT NOT NULL,
                    source_snapshot_sha256 TEXT NOT NULL,
                    sender_role TEXT CHECK(sender_role IN ('declarant','representative')),
                    status TEXT NOT NULL, reason TEXT,
                    document_id INTEGER UNIQUE REFERENCES documents(id),
                    xml_sha256 TEXT, xml_size_bytes INTEGER, download_filename TEXT,
                    envelope_json JSON NOT NULL DEFAULT '{}', xsd_json JSON NOT NULL DEFAULT '{}',
                    created_by_user_id INTEGER NOT NULL, created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(record_id,dataset_version),
                    CHECK((document_id IS NULL AND xml_sha256 IS NULL AND xml_size_bytes IS NULL
                           AND status IN ('SENDER_ROLE_REQUIRED','GENERATION_FAILED','STORAGE_OR_GENERATION_FAILED'))
                       OR (document_id IS NOT NULL AND xml_sha256 IS NOT NULL
                           AND xml_size_bytes>0 AND xml_size_bytes<=4000000
                           AND sender_role IS NOT NULL AND download_filename IS NOT NULL
                           AND status IN ('STORED_XSD_VALID','STORED_XSD_INVALID','STORED_XSD_UNAVAILABLE')))
                )
            """))
        cls.SessionLocal = sessionmaker(bind=cls.engine, autocommit=False, autoflush=False, future=True)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.engine.dispose()

    def setUp(self) -> None:
        with self.engine.begin() as conn:
            for table in ("record_dataset_xml_artifacts", "clients", "lrn_sequences", "audit_log", "customs_messages", "record_documents", "documents", "record_submissions", "record_datasets", "records"):
                conn.execute(text(f"DELETE FROM {table}"))
            conn.execute(text("INSERT INTO clients (id,name) VALUES (1,'Client 1'),(2,'Client 2')"))

    def _insert_record(self, *, client_id: int, record_type: str, status: str, mrn: str | None = None) -> int:
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO records (
                        client_id, record_type, status, mrn, lrn, reference_no, created_at, updated_at
                    )
                    VALUES (:client_id, :record_type, :status, :mrn, NULL, NULL, :created_at, :updated_at)
                    """
                ),
                {
                    "client_id": client_id,
                    "record_type": record_type,
                    "status": status,
                    "mrn": mrn,
                    "created_at": datetime.utcnow(),
                    "updated_at": datetime.utcnow(),
                },
            )
            row = conn.execute(text("SELECT last_insert_rowid()")).first()
        return int(row[0])

    def _insert_record_dataset(self, *, record_id: int, version_no: int, status: str, commodity_code: str = "123456") -> int:
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO record_datasets (
                        record_id, version_no, dataset_json, dataset_sha256, status, created_at, created_by_user_id
                    )
                    VALUES (
                        :record_id, :version_no, :dataset_json, :dataset_sha256, :status, :created_at, :created_by_user_id
                    )
                    """
                ),
                {
                    "record_id": record_id,
                    "version_no": version_no,
                    "dataset_json": json.dumps(
                        {
                            "schema_version": "v1",
                            "record_type": "IM",
                            "goods_items": [{"line_no": 1, "commodity_code": commodity_code}],
                        }
                    ),
                    "dataset_sha256": f"sha-{record_id}-{version_no}",
                    "status": status,
                    "created_at": datetime.utcnow(),
                    "created_by_user_id": 1,
                },
            )
            row = conn.execute(text("SELECT last_insert_rowid()")).first()
        return int(row[0])

    def _insert_submission(self, *, record_id: int, dataset_id: int, submit_mode: str, status: str) -> int:
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO record_submissions (
                        record_id, dataset_id, submit_mode, status, error_code, error_message, created_at, updated_at, created_by_user_id
                    )
                    VALUES (
                        :record_id, :dataset_id, :submit_mode, :status, NULL, NULL, :created_at, :updated_at, :created_by_user_id
                    )
                    """
                ),
                {
                    "record_id": record_id,
                    "dataset_id": dataset_id,
                    "submit_mode": submit_mode,
                    "status": status,
                    "created_at": datetime.utcnow(),
                    "updated_at": datetime.utcnow(),
                    "created_by_user_id": 1,
                },
            )
            row = conn.execute(text("SELECT last_insert_rowid()")).first()
        return int(row[0])

    def test_list_records_basic(self) -> None:
        self._insert_record(client_id=1, record_type="IM", status="draft")
        self._insert_record(client_id=1, record_type="EX", status="ready")
        with self.SessionLocal() as db:
            out = list_records(db=db, current_user=_User(id=1, client_id=1, role=_Role("admin")))
        self.assertEqual(len(out), 2)

    def test_list_records_filter_record_type(self) -> None:
        self._insert_record(client_id=1, record_type="IM", status="draft")
        self._insert_record(client_id=1, record_type="EX", status="draft")
        with self.SessionLocal() as db:
            out = list_records(record_type="IM", db=db, current_user=_User(id=1, client_id=1, role=_Role("admin")))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].record_type, "IM")

    def test_list_records_filter_status(self) -> None:
        self._insert_record(client_id=1, record_type="IM", status="draft")
        self._insert_record(client_id=1, record_type="IM", status="ready")
        with self.SessionLocal() as db:
            out = list_records(status_filter="ready", db=db, current_user=_User(id=1, client_id=1, role=_Role("admin")))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].status, "ready")

    def test_list_records_includes_latest_dataset_status_and_version(self) -> None:
        record_id = self._insert_record(client_id=1, record_type="IM", status="draft")
        self._insert_record_dataset(record_id=record_id, version_no=1, status="draft")
        self._insert_record_dataset(record_id=record_id, version_no=2, status="validated")
        with self.SessionLocal() as db:
            out = list_records(db=db, current_user=_User(id=1, client_id=1, role=_Role("admin")))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].dataset_latest_version_no, 2)
        self.assertEqual(out[0].dataset_latest_status, "validated")
        self.assertIsNotNone(out[0].dataset_latest_at)

    def test_list_records_filter_dataset_status(self) -> None:
        r1 = self._insert_record(client_id=1, record_type="IM", status="draft")
        r2 = self._insert_record(client_id=1, record_type="IM", status="draft")
        self._insert_record_dataset(record_id=r1, version_no=1, status="draft")
        self._insert_record_dataset(record_id=r2, version_no=1, status="frozen")
        with self.SessionLocal() as db:
            out = list_records(dataset_status="frozen", db=db, current_user=_User(id=1, client_id=1, role=_Role("admin")))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].id, r2)

    def test_list_records_submission_fields_null_without_submissions(self) -> None:
        self._insert_record(client_id=1, record_type="IM", status="draft")
        with self.SessionLocal() as db:
            out = list_records(db=db, current_user=_User(id=1, client_id=1, role=_Role("admin")))
        self.assertEqual(len(out), 1)
        self.assertIsNone(out[0].submission_latest_status)
        self.assertIsNone(out[0].submission_latest_mode)
        self.assertIsNone(out[0].submission_latest_at)

    def test_list_records_includes_latest_submission_status_and_mode(self) -> None:
        record_id = self._insert_record(client_id=1, record_type="IM", status="draft")
        dataset_id = self._insert_record_dataset(record_id=record_id, version_no=1, status="frozen")
        self._insert_submission(record_id=record_id, dataset_id=dataset_id, submit_mode="mock", status="armed")
        self._insert_submission(record_id=record_id, dataset_id=dataset_id, submit_mode="mock", status="accepted")
        with self.SessionLocal() as db:
            out = list_records(db=db, current_user=_User(id=1, client_id=1, role=_Role("admin")))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].submission_latest_status, "accepted")
        self.assertEqual(out[0].submission_latest_mode, "mock")
        self.assertIsNotNone(out[0].submission_latest_at)

    def test_list_records_filter_submission_status(self) -> None:
        r1 = self._insert_record(client_id=1, record_type="IM", status="draft")
        r2 = self._insert_record(client_id=1, record_type="IM", status="draft")
        d1 = self._insert_record_dataset(record_id=r1, version_no=1, status="frozen")
        d2 = self._insert_record_dataset(record_id=r2, version_no=1, status="frozen")
        self._insert_submission(record_id=r1, dataset_id=d1, submit_mode="mock", status="armed")
        self._insert_submission(record_id=r2, dataset_id=d2, submit_mode="mock", status="accepted")
        with self.SessionLocal() as db:
            out = list_records(
                submission_status="accepted",
                db=db,
                current_user=_User(id=1, client_id=1, role=_Role("admin")),
            )
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].id, r2)

    def test_search_by_q(self) -> None:
        self._insert_record(client_id=1, record_type="IM", status="draft", mrn="MRN-ABC-1")
        self._insert_record(client_id=1, record_type="IM", status="draft", mrn="MRN-ZZZ-9")
        with self.SessionLocal() as db:
            out = list_records(q="abc", db=db, current_user=_User(id=1, client_id=1, role=_Role("admin")))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].mrn, "MRN-ABC-1")

    def test_rbac_client_isolated(self) -> None:
        self._insert_record(client_id=1, record_type="IM", status="draft")
        self._insert_record(client_id=2, record_type="IM", status="draft")
        with self.SessionLocal() as db:
            out = list_records(db=db, current_user=_User(id=10, client_id=1, role=_Role("client")))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].client_id, 1)

    def test_create_record_generates_audit(self) -> None:
        with self.SessionLocal() as db:
            out = create_record(
                payload=RecordCreateIn(record_type="IM", status="draft"),
                request=_request(),
                db=db,
                current_user=_User(id=1, client_id=1, role=_Role("admin")),
            )
            self.assertEqual(out.record_type, "IM")
            row = db.execute(
                text("SELECT event_type, meta_json FROM audit_log WHERE event_type='record.created' ORDER BY id DESC LIMIT 1")
            ).first()
            self.assertIsNotNone(row)
            self.assertEqual(str(row[0]), "record.created")
            meta = json.loads(str(row[1])) if row[1] else {}
            self.assertEqual(int(meta.get("record_id") or 0) > 0, True)

    def test_new_records_receive_distinct_system_lrns(self):
        with self.SessionLocal() as db:
            actor = _User(id=1, client_id=1, role=_Role("admin"))
            first = create_record(RecordCreateIn(record_type="EX"), _request(), db, actor)
            second = create_record(RecordCreateIn(record_type="EX"), _request(), db, actor)
            self.assertRegex(first.lrn, r"^\d{2}L30331764290\d{5}$")
            self.assertEqual(int(second.lrn[-5:]), int(first.lrn[-5:]) + 1)
            self.assertEqual(first.status, "draft")
            saved = db.execute(text("SELECT lrn FROM records WHERE id=:id"), {"id": first.id}).scalar_one()
            self.assertEqual(saved, first.lrn)

    def test_explicit_legacy_lrn_is_preserved(self):
        with self.SessionLocal() as db:
            out = create_record(RecordCreateIn(record_type="IM", lrn="EXTERNAL-ARCHIVE"), _request(), db,
                                _User(id=1, client_id=1, role=_Role("admin")))
            self.assertEqual(out.lrn, "EXTERNAL-ARCHIVE")

    def test_invalid_client_does_not_consume_lrn(self):
        from fastapi import HTTPException
        with self.SessionLocal() as db:
            before = db.execute(text("SELECT SUM(last_seq) FROM lrn_sequences")).scalar()
            with self.assertRaises(HTTPException):
                create_record(RecordCreateIn(record_type="EX", client_id=9999), _request(), db,
                              _User(id=1, client_id=1, role=_Role("admin")))
            self.assertEqual(before, db.execute(text("SELECT SUM(last_seq) FROM lrn_sequences")).scalar())

    def test_archive_record_success_for_active_record(self) -> None:
        record_id = self._insert_record(client_id=1, record_type="IM", status="draft")
        with self.SessionLocal() as db:
            out = archive_record(
                record_id=record_id,
                request=_request(f"/api/admin/records/{record_id}/archive"),
                db=db,
                current_user=_User(id=1, client_id=1, role=_Role("admin")),
            )
            self.assertEqual(out.id, record_id)
            self.assertTrue(out.is_archived)
            self.assertIsNotNone(out.archived_at)
            row = db.execute(text("SELECT is_archived, archived_at FROM records WHERE id = :id"), {"id": record_id}).first()
            self.assertIsNotNone(row)
            self.assertEqual(int(row[0]), 1)
            self.assertIsNotNone(row[1])

    def test_archive_record_idempotent_when_already_archived(self) -> None:
        record_id = self._insert_record(client_id=1, record_type="IM", status="draft")
        with self.SessionLocal() as db:
            first = archive_record(
                record_id=record_id,
                request=_request(f"/api/admin/records/{record_id}/archive"),
                db=db,
                current_user=_User(id=1, client_id=1, role=_Role("admin")),
            )
            second = archive_record(
                record_id=record_id,
                request=_request(f"/api/admin/records/{record_id}/archive"),
                db=db,
                current_user=_User(id=1, client_id=1, role=_Role("admin")),
            )
            self.assertTrue(first.is_archived)
            self.assertTrue(second.is_archived)
            self.assertEqual(first.archived_at, second.archived_at)
            count = db.execute(
                text("SELECT COUNT(*) FROM audit_log WHERE event_type = 'record.archived' AND client_id = :client_id"),
                {"client_id": 1},
            ).scalar_one()
            self.assertEqual(int(count), 1)

    def test_archive_record_client_role_forbidden(self) -> None:
        record_id = self._insert_record(client_id=1, record_type="IM", status="draft")
        with self.SessionLocal() as db:
            with self.assertRaises(Exception) as ctx:
                archive_record(
                    record_id=record_id,
                    request=_request(f"/api/admin/records/{record_id}/archive"),
                    db=db,
                    current_user=_User(id=10, client_id=1, role=_Role("client")),
                )
            self.assertEqual(getattr(ctx.exception, "status_code", None), 403)
            count = db.execute(text("SELECT COUNT(*) FROM audit_log WHERE event_type = 'record.archived'")).scalar_one()
            self.assertEqual(int(count), 0)

    def test_archive_record_missing_returns_404(self) -> None:
        with self.SessionLocal() as db:
            with self.assertRaises(Exception) as ctx:
                archive_record(
                    record_id=999,
                    request=_request("/api/admin/records/999/archive"),
                    db=db,
                    current_user=_User(id=1, client_id=1, role=_Role("manager")),
                )
            self.assertEqual(getattr(ctx.exception, "status_code", None), 404)

    def test_archive_record_audit_created_only_once(self) -> None:
        record_id = self._insert_record(client_id=1, record_type="EX", status="ready")
        with self.SessionLocal() as db:
            archive_record(
                record_id=record_id,
                request=_request(f"/api/admin/records/{record_id}/archive"),
                db=db,
                current_user=_User(id=7, client_id=1, role=_Role("manager")),
            )
            archive_record(
                record_id=record_id,
                request=_request(f"/api/admin/records/{record_id}/archive"),
                db=db,
                current_user=_User(id=7, client_id=1, role=_Role("manager")),
            )
            rows = db.execute(
                text("SELECT event_type, meta_json FROM audit_log WHERE event_type = 'record.archived' ORDER BY id ASC")
            ).all()
            self.assertEqual(len(rows), 1)
            meta = json.loads(str(rows[0][1])) if rows[0][1] else {}
            self.assertEqual(int(meta.get("record_id") or 0), record_id)

    def test_foreign_manager_cannot_archive_or_emit_success_audit(self) -> None:
        record_id = self._insert_record(client_id=2, record_type="EX", status="ready")
        with self.SessionLocal() as db:
            with self.assertRaises(Exception) as ctx:
                archive_record(record_id=record_id, request=_request(), db=db,
                               current_user=_User(id=7, client_id=1, role=_Role("manager")))
            self.assertEqual(ctx.exception.status_code, 404)
            self.assertFalse(db.execute(text("SELECT is_archived FROM records WHERE id=:id"), {'id':record_id}).scalar_one())
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM audit_log")).scalar_one(), 0)

    def test_link_document_generates_audit(self) -> None:
        record_id = self._insert_record(client_id=1, record_type="IM", status="draft")
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO documents (
                        client_id, filename_original, mime, size_bytes, sha256, storage_key, source, uploaded_at
                    )
                    VALUES (1, 'doc.pdf', 'application/pdf', 100, 'abc', 'k1', 'archive', :uploaded_at)
                    """
                ),
                {"uploaded_at": datetime.utcnow()},
            )
        with self.SessionLocal() as db:
            out = link_record_document(
                record_id=record_id,
                payload=RecordDocumentLinkIn(document_id=1, role="attachment"),
                request=_request(f"/api/records/{record_id}/documents:link"),
                db=db,
                current_user=_User(id=1, client_id=1, role=_Role("admin")),
            )
            self.assertTrue(out.linked)
            row = db.execute(
                text(
                    "SELECT event_type FROM audit_log WHERE event_type='record.document_linked' ORDER BY id DESC LIMIT 1"
                )
            ).first()
            self.assertIsNotNone(row)
            self.assertEqual(str(row[0]), "record.document_linked")


if __name__ == "__main__":
    unittest.main()

