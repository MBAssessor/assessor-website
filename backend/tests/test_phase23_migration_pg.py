from __future__ import annotations

import os
from pathlib import Path
import sys
import unittest
from uuid import uuid4

from sqlalchemy import create_engine, text

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


class TestPhase23MigrationPG(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        db_url = os.getenv("TEST_DATABASE_URL", "").strip()
        if not db_url:
            raise unittest.SkipTest("TEST_DATABASE_URL is not set")
        cls.engine = create_engine(db_url, future=True)
        cls.phase22_up_sql = (
            BACKEND_DIR / "app" / "db" / "migrations" / "0172_phase22_records_archive_core_v1.sql"
        ).read_text(encoding="utf-8")
        cls.up_sql = (
            BACKEND_DIR / "app" / "db" / "migrations" / "0173_phase23_record_datasets.sql"
        ).read_text(encoding="utf-8")
        cls.down_sql = (
            BACKEND_DIR / "app" / "db" / "migrations" / "0173_phase23_record_datasets__rollback.sql"
        ).read_text(encoding="utf-8")

    @classmethod
    def tearDownClass(cls) -> None:
        if hasattr(cls, "engine"):
            cls.engine.dispose()

    def setUp(self) -> None:
        self.schema = f"test_phase23_{uuid4().hex[:12]}"
        with self.engine.begin() as conn:
            conn.execute(text(f'CREATE SCHEMA "{self.schema}"'))
            conn.execute(text(f'SET search_path TO "{self.schema}"'))
            conn.exec_driver_sql(self.phase22_up_sql)

    def tearDown(self) -> None:
        with self.engine.begin() as conn:
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{self.schema}" CASCADE'))

    def _run_up(self) -> None:
        with self.engine.begin() as conn:
            conn.execute(text(f'SET search_path TO "{self.schema}"'))
            conn.exec_driver_sql(self.up_sql)

    def _run_down(self) -> None:
        with self.engine.begin() as conn:
            conn.execute(text(f'SET search_path TO "{self.schema}"'))
            conn.exec_driver_sql(self.down_sql)

    def test_migration_creates_record_datasets_table(self) -> None:
        self._run_up()
        with self.engine.begin() as conn:
            row = conn.execute(
                text(
                    """
                    SELECT 1
                    FROM information_schema.tables
                    WHERE table_schema = :schema AND table_name = 'record_datasets'
                    LIMIT 1
                    """
                ),
                {"schema": self.schema},
            ).first()
        self.assertIsNotNone(row)

    def test_record_datasets_unique_record_version_exists(self) -> None:
        self._run_up()
        with self.engine.begin() as conn:
            row = conn.execute(
                text(
                    """
                    SELECT i.relname
                    FROM pg_class t
                    JOIN pg_namespace n ON n.oid = t.relnamespace
                    JOIN pg_index ix ON ix.indrelid = t.oid
                    JOIN pg_class i ON i.oid = ix.indexrelid
                    WHERE n.nspname = :schema
                      AND t.relname = 'record_datasets'
                      AND ix.indisunique
                      AND ARRAY(
                          SELECT a.attname::text
                          FROM unnest(ix.indkey) WITH ORDINALITY AS k(attnum, ord)
                          JOIN pg_attribute a
                            ON a.attrelid = t.oid
                           AND a.attnum = k.attnum
                          ORDER BY k.ord
                      ) = ARRAY['record_id', 'version_no']
                    LIMIT 1
                    """
                ),
                {"schema": self.schema},
            ).first()
        self.assertIsNotNone(row)

    def test_rollback_drops_record_datasets_table(self) -> None:
        self._run_up()
        self._run_down()
        with self.engine.begin() as conn:
            row = conn.execute(
                text(
                    """
                    SELECT 1
                    FROM information_schema.tables
                    WHERE table_schema = :schema AND table_name = 'record_datasets'
                    LIMIT 1
                    """
                ),
                {"schema": self.schema},
            ).first()
        self.assertIsNone(row)


if __name__ == "__main__":
    unittest.main()
