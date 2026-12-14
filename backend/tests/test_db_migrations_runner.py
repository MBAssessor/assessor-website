from __future__ import annotations

import sqlite3
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.db.migrations.runner import MigrationRunner, is_sqlite_only, discover_migration_files  # noqa: E402


class TestDbMigrationsRunner(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.tmp_path = Path(self._tmp.name)
        self.db_path = self.tmp_path / "test.db"
        self.migrations_dir = self.tmp_path / "migrations"
        self.migrations_dir.mkdir(parents=True, exist_ok=True)
        self.dsn = f"sqlite:///{self.db_path.as_posix()}"

        (self.migrations_dir / "0001_init.sql").write_text(
            "CREATE TABLE IF NOT EXISTS t1 (id INTEGER PRIMARY KEY);\n",
            encoding="utf-8",
        )
        (self.migrations_dir / "0001_init__rollback.sql").write_text(
            "DROP TABLE IF EXISTS t1;\n",
            encoding="utf-8",
        )
        (self.migrations_dir / "0002_more.sql").write_text(
            "CREATE TABLE IF NOT EXISTS t2 (id INTEGER PRIMARY KEY);\n",
            encoding="utf-8",
        )
        (self.migrations_dir / "0002_more__rollback.sql").write_text(
            "DROP TABLE IF EXISTS t2;\n",
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _table_exists(self, table_name: str) -> bool:
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name = ?",
                (table_name,),
            ).fetchone()
        return row is not None

    def _count_schema_migrations(self) -> int:
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()
            return int(row[0]) if row else 0

    def _versions(self) -> list[str]:
        with sqlite3.connect(self.db_path) as conn:
            rows = conn.execute(
                "SELECT version FROM schema_migrations ORDER BY version"
            ).fetchall()
            return [str(row[0]) for row in rows]

    def test_apply_and_rollback_flow(self) -> None:
        runner = MigrationRunner(self.dsn, migrations_dir=self.migrations_dir)
        try:
            dry_actions = runner.apply_pending(apply=False)
            self.assertTrue(any("0001" in line for line in dry_actions))
            self.assertFalse(self._table_exists("schema_migrations"))

            apply_actions = runner.apply_pending(apply=True)
            self.assertTrue(any("0002" in line for line in apply_actions))
            self.assertTrue(self._table_exists("schema_migrations"))
            self.assertTrue(self._table_exists("t1"))
            self.assertTrue(self._table_exists("t2"))
            self.assertEqual(["0001", "0002"], self._versions())

            rollback_to_0001 = runner.rollback_to("0001", apply=True)
            self.assertTrue(any("0002" in line for line in rollback_to_0001))
            self.assertTrue(self._table_exists("t1"))
            self.assertFalse(self._table_exists("t2"))
            self.assertEqual(["0001"], self._versions())

            rollback_to_0000 = runner.rollback_to("0000", apply=True)
            self.assertTrue(any("0001" in line for line in rollback_to_0000))
            self.assertFalse(self._table_exists("t1"))
            self.assertTrue(self._table_exists("schema_migrations"))
            self.assertEqual(0, self._count_schema_migrations())
        finally:
            runner.close()

    def test_duplicate_version_fails_before_database_write(self) -> None:
        (self.migrations_dir / "0001_conflict.sql").write_text("CREATE TABLE bad (id INTEGER);", encoding="utf-8")
        runner = MigrationRunner(self.dsn, migrations_dir=self.migrations_dir)
        try:
            with self.assertRaisesRegex(RuntimeError, "duplicate migration 0001"):
                runner.apply_pending(apply=True)
            self.assertFalse(self._table_exists("schema_migrations"))
            self.assertFalse(self._table_exists("bad"))
        finally:
            runner.close()

    def test_duplicate_rollback_is_rejected(self) -> None:
        (self.migrations_dir / "0001_other.rollback.sql").write_text("DROP TABLE bad;", encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "duplicate rollback migration 0001"):
            discover_migration_files(self.migrations_dir)

    def test_default_migration_directory_follows_target_dialect(self) -> None:
        pg_dir = self.migrations_dir / "postgresql"
        pg_dir.mkdir()
        with patch("app.db.migrations.runner._default_migrations_dir", return_value=self.migrations_dir):
            for dialect, expected in (("sqlite", self.migrations_dir), ("postgresql", pg_dir)):
                with self.subTest(dialect=dialect):
                    runner = MigrationRunner(self.dsn, target_dialect=dialect)
                    try:
                        self.assertEqual(runner.migrations_dir, expected)
                    finally:
                        runner.close()
            explicit = MigrationRunner(self.dsn, migrations_dir=self.migrations_dir, target_dialect="postgresql")
            try:
                self.assertEqual(explicit.migrations_dir, self.migrations_dir)
            finally:
                explicit.close()

    def test_baseline_from_marks_without_executing_sql(self) -> None:
        runner = MigrationRunner(self.dsn, migrations_dir=self.migrations_dir)
        try:
            dry_actions = runner.baseline(baseline_from="0002", apply=False)
            self.assertTrue(any("baseline 0001" in line for line in dry_actions))
            self.assertFalse(self._table_exists("schema_migrations"))

            apply_actions = runner.baseline(baseline_from="0002", apply=True)
            self.assertTrue(any("baseline 0001" in line for line in apply_actions))
            self.assertTrue(self._table_exists("schema_migrations"))
            self.assertEqual(["0001"], self._versions())
            self.assertFalse(self._table_exists("t1"))
            self.assertFalse(self._table_exists("t2"))

            pending_after_baseline = runner.apply_pending(apply=False)
            self.assertTrue(any("up 0002" in line for line in pending_after_baseline))
            self.assertFalse(any("up 0001" in line for line in pending_after_baseline))

            runner.apply_pending(apply=True)
            self.assertEqual(["0001", "0002"], self._versions())
            self.assertFalse(self._table_exists("t1"))
            self.assertTrue(self._table_exists("t2"))
        finally:
            runner.close()

    def test_postgres_mode_skips_sqlite_only_migration(self) -> None:
        (self.migrations_dir / "0003_sqlite_only.sql").write_text(
            "CREATE TABLE legacy_sqlite (id INTEGER PRIMARY KEY AUTOINCREMENT);\n",
            encoding="utf-8",
        )
        (self.migrations_dir / "0003_sqlite_only__rollback.sql").write_text(
            "DROP TABLE IF EXISTS legacy_sqlite;\n",
            encoding="utf-8",
        )

        self.assertTrue(
            is_sqlite_only(
                (self.migrations_dir / "0003_sqlite_only.sql").read_text(encoding="utf-8")
            )
        )

        runner = MigrationRunner(
            self.dsn,
            migrations_dir=self.migrations_dir,
            target_dialect="postgresql",
            skip_sqlite_only=True,
        )
        try:
            dry_actions = runner.apply_pending(apply=False)
            self.assertTrue(any("[SKIP] sqlite-only migration 0003" in line for line in dry_actions))

            apply_actions = runner.apply_pending(apply=True)
            self.assertTrue(any("[SKIP] sqlite-only migration 0003" in line for line in apply_actions))
            self.assertEqual(["0001", "0002"], self._versions())
            self.assertFalse(self._table_exists("legacy_sqlite"))
        finally:
            runner.close()


if __name__ == "__main__":
    unittest.main()
