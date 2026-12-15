from __future__ import annotations

import sys
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.api.v1.endpoints import bap_user_certificates as api  # noqa: E402
from app.schemas.bap_user_certificates import BapUserCertRequestCreate  # noqa: E402


class TestBapUserCertificatesService(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
        with cls.engine.begin() as conn:
            conn.execute(text("CREATE TABLE roles (id INTEGER PRIMARY KEY, name VARCHAR(50) NOT NULL UNIQUE)"))
            conn.execute(text("CREATE TABLE clients (id INTEGER PRIMARY KEY, name VARCHAR(255) NOT NULL)"))
            conn.execute(
                text(
                    """
                    CREATE TABLE users (
                        id INTEGER PRIMARY KEY,
                        email VARCHAR(255) NOT NULL UNIQUE,
                        password_hash VARCHAR(255) NOT NULL,
                        is_active BOOLEAN NOT NULL DEFAULT 1,
                        client_id INTEGER NOT NULL,
                        role_id INTEGER NOT NULL
                    )
                    """
                )
            )
            conn.execute(
                text(
                    """
                    CREATE TABLE bap_user_cert_requests (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        client_id INTEGER NOT NULL,
                        created_by_user_id INTEGER NOT NULL REFERENCES users(id),
                        first_name TEXT NOT NULL,
                        last_name TEXT NOT NULL,
                        full_name TEXT NOT NULL,
                        email TEXT NOT NULL,
                        generator_mode TEXT NOT NULL DEFAULT 'windows_inf',
                        label TEXT,
                        status TEXT NOT NULL DEFAULT 'pending',
                        subject_cn TEXT,
                        subject_given_name TEXT,
                        subject_surname TEXT,
                        san_email TEXT,
                        generation_meta_json TEXT,
                        crt_parse_meta_json TEXT,
                        bundle_manifest_json TEXT,
                        archived_at DATETIME,
                        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
            )
            conn.execute(text("INSERT INTO roles (id, name) VALUES (1, 'admin')"))
            conn.execute(text("INSERT INTO clients (id, name) VALUES (1, 'TestClient')"))
            conn.execute(
                text("INSERT INTO users (id, email, password_hash, is_active, client_id, role_id) VALUES (1, 'test@example.com', 'hash', 1, 1, 1)")
            )

        cls.SessionLocal = sessionmaker(bind=cls.engine, future=True)

    def setUp(self):
        self.db = self.SessionLocal()

    def tearDown(self):
        self.db.close()

    def test_create_bap_cert_request(self):
        """Test creating a BAP user certificate request via raw SQL."""
        req_data = {
            "client_id": 1,
            "created_by_user_id": 1,
            "first_name": "John",
            "last_name": "Doe",
            "full_name": "John Doe",
            "email": "john.doe@example.com",
            "generator_mode": "windows_inf",
            "label": "Test Request",
            "status": "pending",
            "subject_cn": "John Doe",
            "subject_given_name": "John",
            "subject_surname": "Doe",
            "san_email": "john.doe@example.com",
        }

        self.db.execute(
            text(
                """
                INSERT INTO bap_user_cert_requests (
                    client_id, created_by_user_id, first_name, last_name, full_name, email,
                    generator_mode, label, status, subject_cn, subject_given_name, subject_surname, san_email
                )
                VALUES (
                    :client_id, :created_by_user_id, :first_name, :last_name, :full_name, :email,
                    :generator_mode, :label, :status, :subject_cn, :subject_given_name, :subject_surname, :san_email
                )
                """
            ),
            req_data,
        )
        self.db.commit()

        # Verify it was created
        result = self.db.execute(
            text("SELECT id, client_id, created_by_user_id, first_name, last_name, full_name, email, status FROM bap_user_cert_requests WHERE full_name = 'John Doe'")
        ).fetchone()

        self.assertIsNotNone(result)
        self.assertEqual(result[1], 1)  # client_id
        self.assertEqual(result[2], 1)  # created_by_user_id
        self.assertEqual(result[3], "John")  # first_name
        self.assertEqual(result[4], "Doe")  # last_name
        self.assertEqual(result[5], "John Doe")  # full_name
        self.assertEqual(result[6], "john.doe@example.com")  # email
        self.assertEqual(result[7], "pending")  # status

    def test_get_bap_cert_request(self):
        """Test retrieving a BAP user certificate request via raw SQL."""
        req_data = {
            "client_id": 1,
            "created_by_user_id": 1,
            "first_name": "Jane",
            "last_name": "Smith",
            "full_name": "Jane Smith",
            "email": "jane.smith@example.com",
            "generator_mode": "openssl_linux",
            "label": "Test Get",
            "status": "pending",
            "subject_cn": "Jane Smith",
            "subject_given_name": "Jane",
            "subject_surname": "Smith",
            "san_email": "jane.smith@example.com",
        }

        self.db.execute(
            text(
                """
                INSERT INTO bap_user_cert_requests (
                    client_id, created_by_user_id, first_name, last_name, full_name, email,
                    generator_mode, label, status, subject_cn, subject_given_name, subject_surname, san_email
                )
                VALUES (
                    :client_id, :created_by_user_id, :first_name, :last_name, :full_name, :email,
                    :generator_mode, :label, :status, :subject_cn, :subject_given_name, :subject_surname, :san_email
                )
                """
            ),
            req_data,
        )
        self.db.commit()

        # Query it back
        result = self.db.execute(
            text(
                "SELECT id, client_id, created_by_user_id, subject_cn, subject_given_name, subject_surname, san_email FROM bap_user_cert_requests WHERE full_name = 'Jane Smith'"
            )
        ).fetchone()

        self.assertIsNotNone(result)
        self.assertEqual(result[3], "Jane Smith")  # subject_cn
        self.assertEqual(result[4], "Jane")  # subject_given_name
        self.assertEqual(result[5], "Smith")  # subject_surname
        self.assertEqual(result[6], "jane.smith@example.com")  # san_email

    def test_list_bap_cert_requests(self):
        """Test listing BAP user certificate requests via raw SQL."""
        # Insert multiple records
        for i in range(3):
            req_data = {
                "client_id": 1,
                "created_by_user_id": 1,
                "first_name": f"First{i}",
                "last_name": f"Last{i}",
                "full_name": f"First{i} Last{i}",
                "email": f"first{i}.last{i}@example.com",
                "generator_mode": "windows_inf",
                "label": f"Label {i}",
                "status": "pending",
                "subject_cn": f"First{i} Last{i}",
                "subject_given_name": f"First{i}",
                "subject_surname": f"Last{i}",
                "san_email": f"first{i}.last{i}@example.com",
            }
            self.db.execute(
                text(
                    """
                    INSERT INTO bap_user_cert_requests (
                        client_id, created_by_user_id, first_name, last_name, full_name, email,
                        generator_mode, label, status, subject_cn, subject_given_name, subject_surname, san_email
                    )
                    VALUES (
                        :client_id, :created_by_user_id, :first_name, :last_name, :full_name, :email,
                        :generator_mode, :label, :status, :subject_cn, :subject_given_name, :subject_surname, :san_email
                    )
                    """
                ),
                req_data,
            )

        self.db.commit()

        # List all
        all_reqs = self.db.execute(text("SELECT COUNT(*) FROM bap_user_cert_requests")).scalar()
        self.assertGreaterEqual(all_reqs, 3)

    def test_exact_identity_mapping(self):
        """Test that subject fields match the exact identity mapping."""
        req_data = {
            "client_id": 1,
            "created_by_user_id": 1,
            "first_name": "Alice",
            "last_name": "Wonder",
            "full_name": "Alice Wonder",
            "email": "alice.wonder@example.com",
            "generator_mode": "windows_inf",
            "label": "Identity Test",
            "status": "pending",
            "subject_cn": "Alice Wonder",
            "subject_given_name": "Alice",
            "subject_surname": "Wonder",
            "san_email": "alice.wonder@example.com",
        }

        self.db.execute(
            text(
                """
                INSERT INTO bap_user_cert_requests (
                    client_id, created_by_user_id, first_name, last_name, full_name, email,
                    generator_mode, label, status, subject_cn, subject_given_name, subject_surname, san_email
                )
                VALUES (
                    :client_id, :created_by_user_id, :first_name, :last_name, :full_name, :email,
                    :generator_mode, :label, :status, :subject_cn, :subject_given_name, :subject_surname, :san_email
                )
                """
            ),
            req_data,
        )
        self.db.commit()

        # Verify identity mapping
        result = self.db.execute(
            text("SELECT subject_cn, subject_given_name, subject_surname, san_email, full_name, first_name, last_name, email FROM bap_user_cert_requests WHERE full_name = 'Alice Wonder'")
        ).fetchone()

        self.assertIsNotNone(result)
        self.assertEqual(result[0], result[4])  # subject_cn == full_name
        self.assertEqual(result[1], result[5])  # subject_given_name == first_name
        self.assertEqual(result[2], result[6])  # subject_surname == last_name
        self.assertEqual(result[3], result[7])  # san_email == email


class TestBapCertificateTenantScope(unittest.TestCase):
    class FakeResult:
        def __init__(self, row=None):
            self.row = row

        def scalar_one_or_none(self):
            return self.row

        def scalars(self):
            return self

        def all(self):
            return []

    class FakeDb:
        def __init__(self, row=None):
            self.row = row
            self.query = None

        def execute(self, query):
            self.query = str(query)
            return TestBapCertificateTenantScope.FakeResult(self.row)

    def test_request_lookup_rejects_foreign_tenant(self):
        row = SimpleNamespace(client_id=99)
        db = self.FakeDb(row)
        user = SimpleNamespace(client_id=42)

        with patch.object(api, "can_access_client", return_value=False) as access:
            with self.assertRaises(HTTPException) as denied:
                api._get_bap_cert_request(db, user, 7)

        self.assertEqual(denied.exception.status_code, 404)
        access.assert_called_once_with(user, 99, staff_only=True, db=db)

    def test_request_lookup_preserves_authorized_access(self):
        row = SimpleNamespace(client_id=42)
        db = self.FakeDb(row)
        user = SimpleNamespace(client_id=42)

        with patch.object(api, "can_access_client", return_value=True):
            self.assertIs(api._get_bap_cert_request(db, user, 7), row)

    def test_list_scopes_ordinary_staff_to_client(self):
        db = self.FakeDb()
        user = SimpleNamespace(client_id=42)

        with (
            patch.object(api, "can_access_client", return_value=True),
            patch.object(api, "is_designated_global_mb_admin", return_value=False),
        ):
            result = api.list_bap_cert_requests(db=db, current_user=user)

        self.assertEqual(result.items, [])
        self.assertIn("bap_user_cert_requests.client_id =", db.query)

    def test_list_preserves_designated_global_access(self):
        db = self.FakeDb()
        user = SimpleNamespace(client_id=42)

        with (
            patch.object(api, "can_access_client", return_value=True),
            patch.object(api, "is_designated_global_mb_admin", return_value=True),
        ):
            result = api.list_bap_cert_requests(db=db, current_user=user)

        self.assertEqual(result.items, [])
        self.assertNotIn("WHERE", db.query)


if __name__ == "__main__":
    unittest.main()


if __name__ == "__main__":
    unittest.main()
