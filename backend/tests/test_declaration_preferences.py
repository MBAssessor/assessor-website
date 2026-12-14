"""Isolated staff preferences contract checks against the installed EX code snapshot."""

import json
from pathlib import Path
import sys
import unittest
from dataclasses import dataclass
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from starlette.requests import Request

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.api.v1.endpoints.declaration_preferences import (  # noqa: E402
    my_declaration_preferences, update_my_declaration_preferences,
)
from app.services.declaration_preferences import (  # noqa: E402
    PreferencePut, PreferenceSettings, validate_settings,
)


@dataclass
class Role:
    name: str


@dataclass
class User:
    id: int
    client_id: int
    role: Role


def request():
    return Request({"type": "http", "method": "PUT", "path": "/api/declaration-preferences/me",
                    "headers": [], "client": ("127.0.0.1", 12345)})


def sample_entry(**key_updates):
    key = {"profile_id": "ex-ie515-3.10", "declaration_type": "EX",
           "additional_declaration_type": "A", "requested_procedure": "10",
           "previous_procedure": "00"}
    key.update(key_updates)
    return {"key": key, "bd_collection": "EK", "kind": "Bis",
            "flags": {"business_continuity": None, "eidr": False}}


def payload(version=0, entries=None, ask=None):
    return PreferencePut(version=version, settings={"ask_bd_type": ask,
                                            "entries": entries if entries is not None else [sample_entry()]})


class DeclarationPreferenceTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
        self.Session = sessionmaker(bind=self.engine, autoflush=False)
        migration = (BACKEND / "app/db/migrations/0190_staff_declaration_preferences.sql").read_text()
        with self.engine.begin() as conn:
            conn.execute(text("CREATE TABLE clients(id INTEGER PRIMARY KEY)"))
            conn.execute(text("CREATE TABLE users(id INTEGER PRIMARY KEY,client_id INTEGER)"))
            conn.execute(text("""CREATE TABLE audit_log(id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts_utc DATETIME NOT NULL,client_id INTEGER,user_id INTEGER,event_type TEXT NOT NULL,
                ip TEXT,user_agent TEXT,meta_json TEXT)"""))
            conn.execute(text("INSERT INTO clients VALUES (1),(2)"))
            conn.execute(text("INSERT INTO users VALUES (1,1),(2,1),(3,2)"))
            for command in migration.split(";"):
                if command.strip() and command.strip().upper() not in ("BEGIN", "COMMIT"):
                    conn.execute(text(command))
        self.staff1 = User(1, 1, Role("admin"))
        self.staff2 = User(2, 1, Role("manager"))
        self.other_tenant = User(3, 2, Role("admin"))

    def tearDown(self):
        self.engine.dispose()

    def test_absent_state_staff_tenant_isolation_and_audit(self):
        with self.Session() as db:
            self.assertEqual(my_declaration_preferences(db, self.staff1),
                             {"version": 0, "settings": {"ask_bd_type": None, "additional_declaration_type_default": None, "entries": []}})
            first = update_my_declaration_preferences(payload(), request(), db, self.staff1)
            self.assertEqual(first["version"], 1)
            self.assertEqual(first["settings"]["entries"][0]["key"]["previous_procedure"], "00")
            self.assertEqual(first["settings"]["entries"][0]["kind"], "Bis")
            self.assertEqual(my_declaration_preferences(db, self.staff2)["version"], 0)
            self.assertEqual(my_declaration_preferences(db, self.other_tenant)["version"], 0)
            audit = db.execute(text("SELECT client_id,user_id,meta_json FROM audit_log")).one()
            self.assertEqual((audit.client_id, audit.user_id), (1, 1))
            self.assertEqual(json.loads(audit.meta_json)["reference_snapshot"], "imdas-20260925.sqlite")
            changed = update_my_declaration_preferences(payload(1, ask=True), request(), db, self.staff1)
            self.assertEqual(changed["version"], 2)
            self.assertIs(changed["settings"]["ask_bd_type"], True)
            self.assertEqual(db.execute(text("SELECT count(*) FROM audit_log")).scalar_one(), 2)

    def test_stale_updates_and_first_create_conflict_preserve_data_and_audit(self):
        with self.Session() as db:
            update_my_declaration_preferences(payload(), request(), db, self.staff1)
            for version in (0, 9):
                with self.assertRaises(HTTPException) as ctx:
                    update_my_declaration_preferences(payload(version, ask=True), request(), db, self.staff1)
                self.assertEqual(ctx.exception.status_code, 409)
            self.assertEqual(my_declaration_preferences(db, self.staff1)["version"], 1)
            self.assertIsNone(my_declaration_preferences(db, self.staff1)["settings"]["ask_bd_type"])
            self.assertEqual(db.execute(text("SELECT count(*) FROM audit_log")).scalar_one(), 1)

    def test_partial_additional_type_default_preserves_other_preferences_and_is_staff_scoped(self):
        with self.Session() as db:
            first=update_my_declaration_preferences(payload(),request(),db,self.staff1)
            settings={**first['settings'],'additional_declaration_type_default':'A'}
            saved=update_my_declaration_preferences(PreferencePut(version=1,settings=settings),request(),db,self.staff1)
            self.assertEqual(saved['settings']['entries'],first['settings']['entries'])
            self.assertEqual(saved['settings']['additional_declaration_type_default'],'A')
            self.assertIsNone(my_declaration_preferences(db,self.staff2)['settings']['additional_declaration_type_default'])
            self.assertIsNone(my_declaration_preferences(db,self.other_tenant)['settings']['additional_declaration_type_default'])
            with self.assertRaises(HTTPException):
                update_my_declaration_preferences(PreferencePut(version=1,settings={**settings,'additional_declaration_type_default':'B'}),request(),db,self.staff1)
            self.assertEqual(my_declaration_preferences(db,self.staff1),saved)

    def test_partial_default_does_not_require_or_invent_procedure_but_rejects_invalid_code(self):
        self.assertEqual(validate_settings(PreferenceSettings(additional_declaration_type_default='A'),day='2026-10-16'),'2026-10-16')
        with self.assertRaises(HTTPException):
            validate_settings(PreferenceSettings(additional_declaration_type_default='9'),day='2026-10-16')
        with self.assertRaises(ValidationError):PreferenceSettings(additional_declaration_type_default='AA')

    def test_exact_dated_lists_and_duplicate_key_rejection(self):
        with self.assertRaises(HTTPException) as duplicate:
            validate_settings(PreferenceSettings(entries=[sample_entry(), sample_entry()]), day="2026-10-16")
        self.assertEqual(duplicate.exception.status_code, 422)
        for entry in (
            sample_entry(declaration_type="IM"),
            sample_entry(requested_procedure="78"),
            sample_entry(previous_procedure="79"),
            sample_entry(requested_procedure="10", previous_procedure="10"),
            sample_entry(declaration_type="CO", additional_declaration_type="A", requested_procedure="11"),
        ):
            with self.subTest(entry=entry):
                with self.assertRaises(HTTPException) as bad:
                    validate_settings(PreferenceSettings(entries=[entry]), day="2026-10-16")
                self.assertEqual(bad.exception.status_code, 422)
        with self.assertRaises(HTTPException):
            validate_settings(PreferenceSettings(entries=[sample_entry()]), day="2025-01-01")
        self.assertEqual(validate_settings(PreferenceSettings(entries=[sample_entry()]),
                                           day="2026-10-16"), "2026-10-16")

    def test_strict_schema_and_staff_only(self):
        with self.assertRaises(ValidationError):
            PreferencePut.model_validate({"version": 0, "settings": {"entries": [], "unknown": 1}})
        with self.assertRaises(ValidationError):
            PreferencePut.model_validate({"version": 0, "settings": {"entries": [sample_entry()],
                                                                  "ask_bd_type": "false"}})
        with self.assertRaises(ValidationError):
            PreferencePut.model_validate({"version": 0, "settings": {"entries": [
                {**sample_entry(), "flags": {"eidr": "yes"}}]}})
        with self.assertRaises(ValidationError):
            PreferencePut.model_validate({"version": 0, "settings": {"entries": [
                {**sample_entry(), "key": {**sample_entry()["key"], "extra": "x"}}]}})
        client = User(1, 1, Role("client"))
        with self.Session() as db:
            for action in (lambda: my_declaration_preferences(db, client),
                           lambda: update_my_declaration_preferences(payload(), request(), db, client)):
                with self.assertRaises(HTTPException) as denied:
                    action()
                self.assertEqual(denied.exception.status_code, 403)
            self.assertEqual(db.execute(text("SELECT count(*) FROM audit_log")).scalar_one(), 0)

    def test_audit_failure_rolls_back_preference_and_migration_down(self):
        with self.Session() as db, patch("app.services.declaration_preferences.log_event", side_effect=RuntimeError("audit unavailable")):
            with self.assertRaises(RuntimeError):
                update_my_declaration_preferences(payload(), request(), db, self.staff1)
            self.assertEqual(my_declaration_preferences(db, self.staff1)["version"], 0)
        rollback = (BACKEND / "app/db/migrations/0190_staff_declaration_preferences__rollback.sql").read_text()
        with self.engine.begin() as conn:
            for command in rollback.split(";"):
                if command.strip() and command.strip().upper() not in ("BEGIN", "COMMIT"):
                    conn.execute(text(command))
            present = conn.execute(text("SELECT count(*) FROM sqlite_master WHERE name='staff_declaration_preferences'")).scalar_one()
            self.assertEqual(present, 0)


if __name__ == "__main__":
    unittest.main()
