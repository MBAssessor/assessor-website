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
    create_record_profile,
    delete_record_profile,
    list_record_profiles,
    update_record_profile,
)
from app.schemas.record import RecordProfileCreateIn, RecordProfileUpdateIn  # noqa: E402


@dataclass
class _Role:
    name: str


@dataclass
class _User:
    id: int
    client_id: int
    role: _Role


def _request(path: str = "/api/records/profiles") -> Request:
    scope = {
        "type": "http",
        "method": "POST",
        "path": path,
        "headers": [],
        "client": ("127.0.0.1", 12345),
    }
    return Request(scope)


class TestRecordProfilesApi(unittest.TestCase):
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
                    CREATE TABLE list_profiles (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        client_id INTEGER NOT NULL,
                        owner_user_id INTEGER,
                        name TEXT NOT NULL,
                        is_shared BOOLEAN NOT NULL DEFAULT 0,
                        filters_json TEXT NOT NULL,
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
        with self.engine.begin() as conn:
            conn.execute(text("DELETE FROM audit_log"))
            conn.execute(text("DELETE FROM list_profiles"))

    def _insert_profile(
        self,
        *,
        client_id: int,
        owner_user_id: int,
        name: str,
        is_shared: bool,
        filters_json: dict | None = None,
    ) -> int:
        payload = filters_json or {"filters": {}, "columns": [], "sort": [], "group": []}
        with self.engine.begin() as conn:
            row = conn.execute(
                text(
                    """
                    INSERT INTO list_profiles (client_id, owner_user_id, name, is_shared, filters_json, created_at, updated_at)
                    VALUES (:client_id, :owner_user_id, :name, :is_shared, :filters_json, :created_at, :updated_at)
                    RETURNING id
                    """
                ),
                {
                    "client_id": client_id,
                    "owner_user_id": owner_user_id,
                    "name": name,
                    "is_shared": is_shared,
                    "filters_json": json.dumps(payload),
                    "created_at": datetime.utcnow(),
                    "updated_at": datetime.utcnow(),
                },
            ).first()
        return int(row[0])

    def test_create_profile_generates_audit(self) -> None:
        with self.SessionLocal() as db:
            out = create_record_profile(
                payload=RecordProfileCreateIn(
                    name="My profile",
                    filters_json={"status": "draft"},
                    columns_json=[{"key": "mrn", "visible": True}],
                    sort_json=[{"field": "created_at", "direction": "desc"}],
                    group_json=[],
                ),
                request=_request(),
                db=db,
                current_user=_User(id=1, client_id=1, role=_Role("admin")),
            )
            self.assertEqual(out.name, "My profile")
            self.assertEqual(out.filters_json.get("status"), "draft")
            audit = db.execute(
                text("SELECT event_type FROM audit_log WHERE event_type='profile.created' ORDER BY id DESC LIMIT 1")
            ).first()
            self.assertIsNotNone(audit)

    def test_list_profiles_rbac_client_private_only(self) -> None:
        self._insert_profile(client_id=1, owner_user_id=100, name="mine", is_shared=False)
        self._insert_profile(client_id=1, owner_user_id=200, name="other-shared", is_shared=True)
        with self.SessionLocal() as db:
            out = list_record_profiles(db=db, current_user=_User(id=100, client_id=1, role=_Role("client")))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].name, "mine")

    def test_list_profiles_rbac_manager_sees_shared_and_own_for_client(self) -> None:
        self._insert_profile(client_id=1, owner_user_id=10, name="mine", is_shared=False)
        self._insert_profile(client_id=1, owner_user_id=11, name="shared", is_shared=True)
        self._insert_profile(client_id=1, owner_user_id=12, name="private-other", is_shared=False)
        self._insert_profile(client_id=2, owner_user_id=20, name="other-client-shared", is_shared=True)
        with self.SessionLocal() as db:
            out = list_record_profiles(db=db, current_user=_User(id=10, client_id=1, role=_Role("manager")))
        names = {item.name for item in out}
        self.assertIn("mine", names)
        self.assertIn("shared", names)
        self.assertNotIn("private-other", names)
        self.assertNotIn("other-client-shared", names)

    def test_update_profile_hides_other_client_shared_profile(self) -> None:
        profile_id = self._insert_profile(client_id=2, owner_user_id=20, name="other-client", is_shared=True)
        with self.SessionLocal() as db:
            with self.assertRaises(HTTPException) as ctx:
                update_record_profile(
                    profile_id=profile_id,
                    payload=RecordProfileUpdateIn(name="disclosed"),
                    request=_request(f"/api/records/profiles/{profile_id}"),
                    db=db,
                    current_user=_User(id=10, client_id=1, role=_Role("manager")),
                )
            stored_name = db.execute(
                text("SELECT name FROM list_profiles WHERE id = :profile_id"), {"profile_id": profile_id}
            ).scalar_one()
        self.assertEqual(ctx.exception.status_code, 404)
        self.assertEqual(stored_name, "other-client")

    def test_update_profile_generates_audit(self) -> None:
        profile_id = self._insert_profile(client_id=1, owner_user_id=1, name="old", is_shared=False)
        with self.SessionLocal() as db:
            out = update_record_profile(
                profile_id=profile_id,
                payload=RecordProfileUpdateIn(
                    name="new",
                    filters_json={"record_type": "IM"},
                    columns_json=[{"key": "status", "visible": True}],
                    sort_json=[{"field": "created_at", "direction": "desc"}],
                    group_json=[],
                ),
                request=_request(f"/api/records/profiles/{profile_id}"),
                db=db,
                current_user=_User(id=1, client_id=1, role=_Role("manager")),
            )
            self.assertEqual(out.name, "new")
            self.assertEqual(out.filters_json.get("record_type"), "IM")
            audit = db.execute(
                text("SELECT event_type FROM audit_log WHERE event_type='profile.updated' ORDER BY id DESC LIMIT 1")
            ).first()
            self.assertIsNotNone(audit)

    def test_delete_profile_generates_audit(self) -> None:
        profile_id = self._insert_profile(client_id=1, owner_user_id=1, name="to-delete", is_shared=False)
        with self.SessionLocal() as db:
            delete_record_profile(
                profile_id=profile_id,
                request=_request(f"/api/records/profiles/{profile_id}"),
                db=db,
                current_user=_User(id=1, client_id=1, role=_Role("admin")),
            )
            remaining = db.execute(text("SELECT COUNT(*) FROM list_profiles WHERE id=:id"), {"id": profile_id}).first()
            self.assertEqual(int(remaining[0]), 0)
            audit = db.execute(
                text("SELECT event_type FROM audit_log WHERE event_type='profile.deleted' ORDER BY id DESC LIMIT 1")
            ).first()
            self.assertIsNotNone(audit)

    def test_client_cannot_create_shared_profile(self) -> None:
        with self.SessionLocal() as db:
            with self.assertRaises(HTTPException) as ctx:
                create_record_profile(
                    payload=RecordProfileCreateIn(name="x", is_shared=True),
                    request=_request(),
                    db=db,
                    current_user=_User(id=1, client_id=1, role=_Role("client")),
                )
        self.assertEqual(ctx.exception.status_code, 403)

    def test_invalid_filter_keys_rejected(self) -> None:
        with self.SessionLocal() as db:
            with self.assertRaises(HTTPException) as ctx:
                create_record_profile(
                    payload=RecordProfileCreateIn(name="x", filters_json={"__raw_sql": "DROP"}),
                    request=_request(),
                    db=db,
                    current_user=_User(id=1, client_id=1, role=_Role("admin")),
                )
        self.assertEqual(ctx.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()
