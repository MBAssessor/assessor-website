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
    create_record_dataset,
    create_record_dataset_xml_preview,
    freeze_record_dataset,
    get_record_dataset_by_id,
    get_record_dataset_diff,
    list_guarantees,
    list_record_guarantee_reservations,
    list_record_datasets,
    get_latest_record_dataset,
    release_record_guarantee,
    reserve_record_dataset_guarantee,
    validate_record_dataset,
)
from app.schemas.record import RecordDatasetCreateIn, RecordGuaranteeReserveIn  # noqa: E402


@dataclass
class _Role:
    name: str


@dataclass
class _User:
    id: int
    client_id: int
    role: _Role
    is_active: bool = True


def _request(path: str = "/api/records/1/dataset") -> Request:
    scope = {
        "type": "http",
        "method": "POST",
        "path": path,
        "headers": [],
        "client": ("127.0.0.1", 12345),
    }
    return Request(scope)


def _dataset(record_type: str = "EX", commodity_code: str = "123456") -> dict:
    return {
        "schema_version": "v1",
        "record_type": record_type,
        "parties": {
            "declarant": {"eori": "LT123", "name": "Declarant UAB", "country_code": "LT"},
            "consignor": {"name": "Consignor Ltd", "country_code": "PL"},
            "consignee": {"name": "Consignee GmbH", "country_code": "DE"},
        },
        "goods_items": [
            {
                "line_no": 1,
                "commodity_code": commodity_code,
                "description": "Goods",
                "gross_mass": 12.5,
                "net_mass": 10.2,
            }
        ],
        "transport": {"mode_code": "3", "identity": "TRUCK-1", "nationality_code": "LT"},
        "offices": {"customs_office_export": "LT000100"},
        "documents": [{"document_id": 1, "type_code": "N380", "reference_no": "DOC-1"}],
    }


class TestRecordDatasetApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from app.models.client import Client

        cls.engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
        Client.__table__.create(cls.engine)
        with cls.engine.begin() as conn:
            conn.execute(text("INSERT INTO clients (id, name) VALUES (1, 'Test client 1'), (2, 'Test client 2')"))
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
                    CREATE TABLE guarantees (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        client_id INTEGER NOT NULL,
                        guarantee_no TEXT NOT NULL,
                        currency TEXT NOT NULL DEFAULT 'EUR',
                        amount_total NUMERIC(18,2) NOT NULL DEFAULT 0,
                        amount_reserved NUMERIC(18,2) NOT NULL DEFAULT 0,
                        status TEXT NOT NULL DEFAULT 'active',
                        valid_from DATE,
                        valid_to DATE,
                        created_at DATETIME NOT NULL,
                        updated_at DATETIME NOT NULL,
                        UNIQUE (client_id, guarantee_no)
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE TABLE guarantee_reservations (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        client_id INTEGER NOT NULL,
                        guarantee_id INTEGER NOT NULL,
                        record_id INTEGER,
                        action TEXT NOT NULL,
                        amount NUMERIC(18,2) NOT NULL,
                        reference_no TEXT,
                        created_at DATETIME NOT NULL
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
            conn.execute(text("DELETE FROM audit_log"))
            conn.execute(text("DELETE FROM guarantee_reservations"))
            conn.execute(text("DELETE FROM guarantees"))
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
            conn.execute(
                text(
                    """
                    INSERT INTO guarantees (
                        id, client_id, guarantee_no, currency, amount_total, amount_reserved, status, created_at, updated_at
                    ) VALUES
                    (1, 1, 'G-001', 'EUR', 1000.00, 0.00, 'active', :now, :now),
                    (2, 2, 'G-002', 'EUR', 1000.00, 0.00, 'active', :now, :now)
                    """
                ),
                {"now": datetime.utcnow()},
            )

    def test_create_dataset_and_get_latest(self) -> None:
        with self.SessionLocal() as db:
            created = create_record_dataset(
                record_id=1,
                payload=RecordDatasetCreateIn(dataset_json=_dataset(record_type="EX")),
                request=_request("/api/records/1/dataset"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            self.assertEqual(created.record_id, 1)
            self.assertEqual(created.version_no, 1)
            latest = get_latest_record_dataset(
                record_id=1,
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            self.assertEqual(latest.id, created.id)

    def test_validate_fail_and_success(self) -> None:
        with self.SessionLocal() as db:
            bad = create_record_dataset(
                record_id=1,
                payload=RecordDatasetCreateIn(dataset_json=_dataset(record_type="EX", commodity_code="BAD")),
                request=_request("/api/records/1/dataset"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("manager")),
            )
            fail = validate_record_dataset(
                record_id=1,
                dataset_id=bad.id,
                request=_request(f"/api/records/1/dataset/{bad.id}/validate"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("manager")),
            )
            self.assertFalse(fail.ok)
            self.assertGreaterEqual(len(fail.errors), 1)

            good = create_record_dataset(
                record_id=1,
                payload=RecordDatasetCreateIn(dataset_json=_dataset(record_type="EX", commodity_code="123456")),
                request=_request("/api/records/1/dataset"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("manager")),
            )
            ok = validate_record_dataset(
                record_id=1,
                dataset_id=good.id,
                request=_request(f"/api/records/1/dataset/{good.id}/validate"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("manager")),
            )
            self.assertTrue(ok.ok)
            self.assertEqual(ok.status, "validated")

    def test_xml_preview_returns_non_empty(self) -> None:
        with self.SessionLocal() as db:
            created = create_record_dataset(
                record_id=1,
                payload=RecordDatasetCreateIn(dataset_json=_dataset(record_type="EX")),
                request=_request("/api/records/1/dataset"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            out = create_record_dataset_xml_preview(
                record_id=1,
                dataset_id=created.id,
                request=_request(f"/api/records/1/dataset/{created.id}/xml_preview"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            self.assertTrue(len(out.xml_text) > 0)
            self.assertIn("<DeclarationPreview>", out.xml_text)

    def test_rbac_client_isolated(self) -> None:
        with self.SessionLocal() as db:
            with self.assertRaises(HTTPException) as ctx:
                create_record_dataset(
                    record_id=2,
                    payload=RecordDatasetCreateIn(dataset_json=_dataset(record_type="IM")),
                    request=_request("/api/records/2/dataset"),
                    db=db,
                    current_user=_User(id=7, client_id=1, role=_Role("client")),
                )
        self.assertEqual(ctx.exception.status_code, 404)

    def test_audit_events_written(self) -> None:
        with self.SessionLocal() as db:
            created = create_record_dataset(
                record_id=1,
                payload=RecordDatasetCreateIn(dataset_json=_dataset(record_type="EX")),
                request=_request("/api/records/1/dataset"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            validate_record_dataset(
                record_id=1,
                dataset_id=created.id,
                request=_request(f"/api/records/1/dataset/{created.id}/validate"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            create_record_dataset_xml_preview(
                record_id=1,
                dataset_id=created.id,
                request=_request(f"/api/records/1/dataset/{created.id}/xml_preview"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            rows = db.execute(
                text(
                    """
                    SELECT event_type
                    FROM audit_log
                    WHERE event_type IN (
                        'dataset.created',
                        'dataset.validated',
                        'dataset.xml_preview_generated'
                    )
                    """
                )
            ).fetchall()
            events = {str(r[0]) for r in rows}
            self.assertEqual(
                events,
                {"dataset.created", "dataset.validated", "dataset.xml_preview_generated"},
            )

    def test_freeze_from_draft_returns_409(self) -> None:
        with self.SessionLocal() as db:
            created = create_record_dataset(
                record_id=1,
                payload=RecordDatasetCreateIn(dataset_json=_dataset(record_type="EX")),
                request=_request("/api/records/1/dataset"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            with self.assertRaises(HTTPException) as ctx:
                freeze_record_dataset(
                    record_id=1,
                    dataset_id=created.id,
                    request=_request(f"/api/records/1/dataset/{created.id}/freeze"),
                    db=db,
                    current_user=_User(id=10, client_id=1, role=_Role("admin")),
                )
            self.assertEqual(ctx.exception.status_code, 409)

    def test_freeze_from_validated_returns_200_and_frozen(self) -> None:
        with self.SessionLocal() as db:
            # This tests the freeze state transition, not EX exporter approval.
            db.execute(text("UPDATE records SET record_type='IM' WHERE id=1"))
            created = create_record_dataset(
                record_id=1,
                payload=RecordDatasetCreateIn(dataset_json=_dataset(record_type="IM")),
                request=_request("/api/records/1/dataset"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("manager")),
            )
            validate_record_dataset(
                record_id=1,
                dataset_id=created.id,
                request=_request(f"/api/records/1/dataset/{created.id}/validate"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("manager")),
            )
            frozen = freeze_record_dataset(
                record_id=1,
                dataset_id=created.id,
                request=_request(f"/api/records/1/dataset/{created.id}/freeze"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("manager")),
            )
            self.assertEqual(frozen.status, "frozen")

    def test_ex_freeze_still_requires_verified_exporter(self) -> None:
        with self.SessionLocal() as db:
            actor = _User(id=10, client_id=1, role=_Role("manager"))
            created = create_record_dataset(record_id=1,
                payload=RecordDatasetCreateIn(dataset_json=_dataset(record_type="EX")),
                request=_request(), db=db, current_user=actor)
            validate_record_dataset(record_id=1, dataset_id=created.id,
                request=_request(), db=db, current_user=actor)
            with self.assertRaises(HTTPException) as ctx:
                freeze_record_dataset(record_id=1, dataset_id=created.id,
                    request=_request(), db=db, current_user=actor)
            self.assertEqual(ctx.exception.status_code, 409)
            self.assertIn('exporter_not_identified', ctx.exception.detail['blockers'])
            self.assertEqual(db.execute(text('SELECT status FROM record_datasets WHERE id=:id'),
                                       {'id':created.id}).scalar_one(), 'validated')

    def test_freeze_idempotent_returns_200(self) -> None:
        with self.SessionLocal() as db:
            db.execute(text("UPDATE records SET record_type='IM' WHERE id=1"))
            created = create_record_dataset(
                record_id=1,
                payload=RecordDatasetCreateIn(dataset_json=_dataset(record_type="IM")),
                request=_request("/api/records/1/dataset"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            validate_record_dataset(
                record_id=1,
                dataset_id=created.id,
                request=_request(f"/api/records/1/dataset/{created.id}/validate"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            first = freeze_record_dataset(
                record_id=1,
                dataset_id=created.id,
                request=_request(f"/api/records/1/dataset/{created.id}/freeze"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            second = freeze_record_dataset(
                record_id=1,
                dataset_id=created.id,
                request=_request(f"/api/records/1/dataset/{created.id}/freeze"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            self.assertEqual(first.status, "frozen")
            self.assertEqual(second.status, "frozen")

    def test_freeze_rbac_client_cannot_other_client_record(self) -> None:
        with self.SessionLocal() as db:
            with self.assertRaises(HTTPException) as ctx:
                freeze_record_dataset(
                    record_id=2,
                    dataset_id=999,
                    request=_request("/api/records/2/dataset/999/freeze"),
                    db=db,
                    current_user=_User(id=7, client_id=1, role=_Role("client")),
                )
            self.assertEqual(ctx.exception.status_code, 404)

    def test_reservations_list_returns_reserve_and_release(self) -> None:
        with self.SessionLocal() as db:
            created = create_record_dataset(
                record_id=1,
                payload=RecordDatasetCreateIn(dataset_json=_dataset(record_type="EX")),
                request=_request("/api/records/1/dataset"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            validate_record_dataset(
                record_id=1,
                dataset_id=created.id,
                request=_request(f"/api/records/1/dataset/{created.id}/validate"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            reserve_record_dataset_guarantee(
                record_id=1,
                dataset_id=created.id,
                payload=RecordGuaranteeReserveIn(amount=120.0),
                request=_request(f"/api/records/1/dataset/{created.id}/reserve_guarantee"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            release_record_guarantee(
                record_id=1,
                request=_request("/api/records/1/release_guarantee"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            rows = list_record_guarantee_reservations(
                record_id=1,
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("manager")),
            )
            self.assertEqual(len(rows), 2)
            self.assertEqual({rows[0].action, rows[1].action}, {"reserve", "release"})

    def test_reservations_rbac_other_client_returns_404(self) -> None:
        with self.SessionLocal() as db:
            with self.assertRaises(HTTPException) as ctx:
                list_record_guarantee_reservations(
                    record_id=2,
                    db=db,
                    current_user=_User(id=77, client_id=1, role=_Role("client")),
                )
            self.assertEqual(ctx.exception.status_code, 404)

    def test_guarantees_list_rbac(self) -> None:
        with self.SessionLocal() as db:
            client_rows = list_guarantees(
                db=db,
                current_user=_User(id=1, client_id=1, role=_Role("client")),
            )
            self.assertEqual(len(client_rows), 1)
            self.assertEqual(client_rows[0].client_id, 1)

            with self.assertRaises(HTTPException) as ctx:
                list_guarantees(
                    client_id=2,
                    db=db,
                    current_user=_User(id=1, client_id=1, role=_Role("client")),
                )
            self.assertEqual(ctx.exception.status_code, 404)

            admin_rows = list_guarantees(
                db=db,
                current_user=_User(id=99, client_id=1, role=_Role("admin")),
            )
            self.assertEqual([row.client_id for row in admin_rows], [1])

    def test_list_history_returns_versions(self) -> None:
        with self.SessionLocal() as db:
            create_record_dataset(
                record_id=1,
                payload=RecordDatasetCreateIn(dataset_json=_dataset(record_type="EX", commodity_code="123456")),
                request=_request("/api/records/1/dataset"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            create_record_dataset(
                record_id=1,
                payload=RecordDatasetCreateIn(dataset_json=_dataset(record_type="EX", commodity_code="123457")),
                request=_request("/api/records/1/dataset"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            history = list_record_datasets(
                record_id=1,
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("manager")),
            )
            self.assertEqual([item.version_no for item in history], [2, 1])

    def test_get_dataset_by_id(self) -> None:
        with self.SessionLocal() as db:
            created = create_record_dataset(
                record_id=1,
                payload=RecordDatasetCreateIn(dataset_json=_dataset(record_type="EX")),
                request=_request("/api/records/1/dataset"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            item = get_record_dataset_by_id(
                record_id=1,
                dataset_id=created.id,
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            self.assertEqual(item.id, created.id)
            self.assertEqual(item.dataset_json.get("schema_version"), "v1")

    def test_diff_between_versions(self) -> None:
        with self.SessionLocal() as db:
            v1 = create_record_dataset(
                record_id=1,
                payload=RecordDatasetCreateIn(dataset_json=_dataset(record_type="EX", commodity_code="123456")),
                request=_request("/api/records/1/dataset"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            changed = _dataset(record_type="EX", commodity_code="999999")
            changed["goods_items"][0]["description"] = "Changed goods"
            v2 = create_record_dataset(
                record_id=1,
                payload=RecordDatasetCreateIn(dataset_json=changed),
                request=_request("/api/records/1/dataset"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            diff = get_record_dataset_diff(
                record_id=1,
                request=_request(f"/api/records/1/dataset/diff?from_id={v1.id}&to_id={v2.id}"),
                from_id=v1.id,
                to_id=v2.id,
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("manager")),
            )
            changed_paths = {item.path for item in diff.changed_paths}
            self.assertIn("goods_items[0].commodity_code", changed_paths)
            self.assertIn("goods_items[0].description", changed_paths)

    def test_diff_rbac_other_client_returns_404(self) -> None:
        with self.SessionLocal() as db:
            with self.assertRaises(HTTPException) as ctx:
                get_record_dataset_diff(
                    record_id=2,
                    request=_request("/api/records/2/dataset/diff?from_id=1&to_id=2"),
                    from_id=1,
                    to_id=2,
                    db=db,
                    current_user=_User(id=7, client_id=1, role=_Role("client")),
                )
            self.assertEqual(ctx.exception.status_code, 404)

    def test_reserve_from_draft_returns_409(self) -> None:
        with self.SessionLocal() as db:
            created = create_record_dataset(
                record_id=1,
                payload=RecordDatasetCreateIn(dataset_json=_dataset(record_type="EX")),
                request=_request("/api/records/1/dataset"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            with self.assertRaises(HTTPException) as ctx:
                reserve_record_dataset_guarantee(
                    record_id=1,
                    dataset_id=created.id,
                    payload=RecordGuaranteeReserveIn(),
                    request=_request(f"/api/records/1/dataset/{created.id}/reserve_guarantee"),
                    db=db,
                    current_user=_User(id=10, client_id=1, role=_Role("admin")),
                )
            self.assertEqual(ctx.exception.status_code, 409)
            self.assertEqual(str(ctx.exception.detail), "dataset_not_validated")

    def test_reserve_without_active_guarantee_returns_409(self) -> None:
        with self.engine.begin() as conn:
            conn.execute(text("UPDATE guarantees SET status='inactive' WHERE client_id=1"))
        with self.SessionLocal() as db:
            created = create_record_dataset(
                record_id=1,
                payload=RecordDatasetCreateIn(dataset_json=_dataset(record_type="EX")),
                request=_request("/api/records/1/dataset"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            validate_record_dataset(
                record_id=1,
                dataset_id=created.id,
                request=_request(f"/api/records/1/dataset/{created.id}/validate"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            with self.assertRaises(HTTPException) as ctx:
                reserve_record_dataset_guarantee(
                    record_id=1,
                    dataset_id=created.id,
                    payload=RecordGuaranteeReserveIn(amount=100.0),
                    request=_request(f"/api/records/1/dataset/{created.id}/reserve_guarantee"),
                    db=db,
                    current_user=_User(id=10, client_id=1, role=_Role("admin")),
                )
            self.assertEqual(ctx.exception.status_code, 409)
            self.assertEqual(str(ctx.exception.detail), "active_guarantee_not_found")

    def test_reserve_success_updates_balance(self) -> None:
        with self.SessionLocal() as db:
            created = create_record_dataset(
                record_id=1,
                payload=RecordDatasetCreateIn(dataset_json=_dataset(record_type="EX")),
                request=_request("/api/records/1/dataset"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("manager")),
            )
            validate_record_dataset(
                record_id=1,
                dataset_id=created.id,
                request=_request(f"/api/records/1/dataset/{created.id}/validate"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("manager")),
            )
            out = reserve_record_dataset_guarantee(
                record_id=1,
                dataset_id=created.id,
                payload=RecordGuaranteeReserveIn(amount=250.0),
                request=_request(f"/api/records/1/dataset/{created.id}/reserve_guarantee"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("manager")),
            )
            self.assertEqual(out.action, "reserve")
            self.assertEqual(out.amount, 250.0)
            reserved = db.execute(text("SELECT amount_reserved FROM guarantees WHERE id=1")).scalar_one()
            self.assertEqual(float(reserved), 250.0)

    def test_release_restores_balance(self) -> None:
        with self.SessionLocal() as db:
            created = create_record_dataset(
                record_id=1,
                payload=RecordDatasetCreateIn(dataset_json=_dataset(record_type="EX")),
                request=_request("/api/records/1/dataset"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            validate_record_dataset(
                record_id=1,
                dataset_id=created.id,
                request=_request(f"/api/records/1/dataset/{created.id}/validate"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            reserve_record_dataset_guarantee(
                record_id=1,
                dataset_id=created.id,
                payload=RecordGuaranteeReserveIn(amount=150.0),
                request=_request(f"/api/records/1/dataset/{created.id}/reserve_guarantee"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            released = release_record_guarantee(
                record_id=1,
                request=_request("/api/records/1/release_guarantee"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            self.assertEqual(released.record_id, 1)
            self.assertEqual(released.released_total, 150.0)
            self.assertEqual(len(released.released_items), 1)
            reserved = db.execute(text("SELECT amount_reserved FROM guarantees WHERE id=1")).scalar_one()
            self.assertEqual(float(reserved), 0.0)

    def test_reserve_rbac_client_other_client_record_404(self) -> None:
        with self.SessionLocal() as db:
            with self.assertRaises(HTTPException) as ctx:
                reserve_record_dataset_guarantee(
                    record_id=2,
                    dataset_id=999,
                    payload=RecordGuaranteeReserveIn(amount=50.0),
                    request=_request("/api/records/2/dataset/999/reserve_guarantee"),
                    db=db,
                    current_user=_User(id=7, client_id=1, role=_Role("client")),
                )
            self.assertEqual(ctx.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
