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
    create_stock_event,
    export_stock_balances_csv,
    list_stock_balances,
    list_stock_ledger,
    list_temporary_storage_overdue,
    validate_record_dataset,
)
from app.schemas.record import RecordDatasetCreateIn, StockEventCreateIn  # noqa: E402


@dataclass
class _Role:
    name: str


@dataclass
class _User:
    id: int
    client_id: int
    role: _Role
    is_active: bool = True


def _request(path: str) -> Request:
    scope = {
        "type": "http",
        "method": "POST",
        "path": path,
        "headers": [],
        "client": ("127.0.0.1", 12345),
    }
    return Request(scope)


def _dataset() -> dict:
    return {
        "schema_version": "v1",
        "record_type": "EX",
        "goods_items": [
            {
                "line_no": 1,
                "commodity_code": "123456",
                "description": "Item A",
                "gross_mass": 20.0,
                "net_mass": 19.0,
            }
        ],
    }


class TestStockApi(unittest.TestCase):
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
                    CREATE TABLE goods_units (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        record_id INTEGER NOT NULL,
                        client_id INTEGER NOT NULL,
                        line_no INTEGER NOT NULL,
                        commodity_code TEXT,
                        description TEXT,
                        qty NUMERIC(18,3),
                        net_mass NUMERIC(18,3),
                        gross_mass NUMERIC(18,3),
                        created_at DATETIME NOT NULL,
                        UNIQUE (record_id, line_no)
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE TABLE stock_ledger (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        client_id INTEGER NOT NULL,
                        record_id INTEGER,
                        goods_unit_id INTEGER,
                        event_type TEXT NOT NULL,
                        qty_delta NUMERIC(18,3) NOT NULL,
                        balance_after NUMERIC(18,3),
                        reference_no TEXT,
                        event_at DATETIME NOT NULL,
                        created_at DATETIME NOT NULL,
                        location_type TEXT NOT NULL,
                        location_ref TEXT,
                        uom TEXT,
                        note TEXT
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
            conn.execute(text("DELETE FROM stock_ledger"))
            conn.execute(text("DELETE FROM goods_units"))
            conn.execute(text("DELETE FROM record_datasets"))
            conn.execute(text("DELETE FROM records"))
            conn.execute(
                text(
                    """
                    INSERT INTO records (
                        id, client_id, record_type, status, mrn, lrn, reference_no,
                        declarant_snapshot_json, consignor_snapshot_json, consignee_snapshot_json, carrier_snapshot_json,
                        customs_office_code, procedure_code, last_message_type, last_message_at, created_at, updated_at
                    )
                    VALUES
                    (1, 1, 'EX', 'draft', NULL, NULL, 'REF-1', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, :now, :now),
                    (2, 2, 'EX', 'draft', NULL, NULL, 'REF-2', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, :now, :now)
                    """
                ),
                {"now": datetime.utcnow()},
            )

    def test_create_stock_event_from_validated_dataset(self) -> None:
        with self.SessionLocal() as db:
            created = create_record_dataset(
                record_id=1,
                payload=RecordDatasetCreateIn(dataset_json=_dataset()),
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
            event = create_stock_event(
                record_id=1,
                payload=StockEventCreateIn(
                    event_type="in",
                    location_type="warehouse",
                    line_no=1,
                    qty_delta=5.0,
                    uom="kg",
                ),
                request=_request("/api/records/1/stock_events"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("manager")),
            )
            self.assertEqual(event.record_id, 1)
            self.assertEqual(event.location_type, "warehouse")
            self.assertEqual(event.qty_delta, 5.0)

    def test_stock_event_rbac_isolation(self) -> None:
        with self.SessionLocal() as db:
            with self.assertRaises(HTTPException) as ctx:
                create_stock_event(
                    record_id=2,
                    payload=StockEventCreateIn(
                        event_type="in",
                        location_type="warehouse",
                        line_no=1,
                        qty_delta=1.0,
                    ),
                    request=_request("/api/records/2/stock_events"),
                    db=db,
                    current_user=_User(id=7, client_id=1, role=_Role("client")),
                )
            self.assertEqual(ctx.exception.status_code, 404)

    def test_stock_balances_aggregation(self) -> None:
        with self.SessionLocal() as db:
            created = create_record_dataset(
                record_id=1,
                payload=RecordDatasetCreateIn(dataset_json=_dataset()),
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
            create_stock_event(
                record_id=1,
                payload=StockEventCreateIn(event_type="in", location_type="warehouse", line_no=1, qty_delta=10.0),
                request=_request("/api/records/1/stock_events"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            create_stock_event(
                record_id=1,
                payload=StockEventCreateIn(event_type="out", location_type="warehouse", line_no=1, qty_delta=3.0),
                request=_request("/api/records/1/stock_events"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            balances = list_stock_balances(
                location_type="warehouse",
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            self.assertEqual(len(balances), 1)
            self.assertEqual(balances[0].qty_balance, 7.0)

    def test_stock_balances_filters_and_csv(self) -> None:
        with self.SessionLocal() as db:
            created = create_record_dataset(
                record_id=1,
                payload=RecordDatasetCreateIn(dataset_json=_dataset()),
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
            create_stock_event(
                record_id=1,
                payload=StockEventCreateIn(event_type="in", location_type="warehouse", location_ref="WH-A", line_no=1, qty_delta=8.0),
                request=_request("/api/records/1/stock_events"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            filtered = list_stock_balances(
                location_type="warehouse",
                location_ref="WH-A",
                commodity_code="123456",
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            self.assertEqual(len(filtered), 1)
            csv_res = export_stock_balances_csv(
                location_type="warehouse",
                location_ref="WH-A",
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            self.assertIn("text/csv", str(csv_res.media_type))
            self.assertIn("client_id,location_type,location_ref,commodity_code,balance_qty", csv_res.body.decode("utf-8"))

    def test_stock_balances_rbac_client_other_client_404(self) -> None:
        with self.SessionLocal() as db:
            with self.assertRaises(HTTPException) as ctx:
                list_stock_balances(
                    client_id=2,
                    db=db,
                    current_user=_User(id=10, client_id=1, role=_Role("client")),
                )
            self.assertEqual(ctx.exception.status_code, 404)

    def test_stock_ledger_history_filter(self) -> None:
        with self.SessionLocal() as db:
            created = create_record_dataset(
                record_id=1,
                payload=RecordDatasetCreateIn(dataset_json=_dataset()),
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
            e1 = create_stock_event(
                record_id=1,
                payload=StockEventCreateIn(event_type="in", location_type="warehouse", line_no=1, qty_delta=4.0),
                request=_request("/api/records/1/stock_events"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            create_stock_event(
                record_id=1,
                payload=StockEventCreateIn(event_type="adjust", location_type="transit", goods_unit_id=e1.goods_unit_id, qty_delta=2.0),
                request=_request("/api/records/1/stock_events"),
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            rows = list_stock_ledger(
                location_type="warehouse",
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("manager")),
            )
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].location_type, "warehouse")

    def test_temporary_storage_overdue_returns_entry(self) -> None:
        old_date = datetime(2024, 1, 1, 10, 0, 0)
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO goods_units (
                        id, record_id, client_id, line_no, commodity_code, description, qty, net_mass, gross_mass, created_at
                    ) VALUES (11, 1, 1, 1, '123456', 'Old item', NULL, NULL, NULL, :created_at)
                    """
                ),
                {"created_at": old_date},
            )
            conn.execute(
                text(
                    """
                    INSERT INTO stock_ledger (
                        client_id, record_id, goods_unit_id, event_type, qty_delta, balance_after, reference_no, event_at, created_at,
                        location_type, location_ref, uom, note
                    ) VALUES (
                        1, 1, 11, 'in', 5.0, 5.0, 'REF-1', :event_at, :created_at,
                        'temporary_storage', 'TS-A', 'kg', 'old in'
                    )
                    """
                ),
                {"event_at": old_date, "created_at": old_date},
            )
        with self.SessionLocal() as db:
            out = list_temporary_storage_overdue(
                days=90,
                db=db,
                current_user=_User(id=10, client_id=1, role=_Role("admin")),
            )
            self.assertEqual(len(out), 1)
            self.assertEqual(out[0].goods_unit_id, 11)
            self.assertGreater(out[0].age_days, 90)

    def test_temporary_storage_overdue_client_scope_404(self) -> None:
        with self.SessionLocal() as db:
            with self.assertRaises(HTTPException) as ctx:
                list_temporary_storage_overdue(
                    client_id=2,
                    days=90,
                    db=db,
                    current_user=_User(id=10, client_id=1, role=_Role("client")),
                )
            self.assertEqual(ctx.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
