from __future__ import annotations

import inspect as pyinspect
import sys
import unittest
from pathlib import Path

from sqlalchemy import create_engine, text

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import app.main as main_mod  # noqa: E402


class TestDbDialectStartupGuard(unittest.TestCase):
    def test_ensure_clients_columns_does_not_use_pragma(self) -> None:
        src = pyinspect.getsource(main_mod._ensure_clients_columns)
        self.assertNotIn("PRAGMA table_info(clients)", src)

    def test_ensure_clients_columns_no_crash_without_clients_table(self) -> None:
        original_engine = main_mod.engine
        try:
            temp_engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
            main_mod.engine = temp_engine
            main_mod._ensure_clients_columns()  # should not raise
        finally:
            main_mod.engine = original_engine

    def test_ensure_clients_columns_adds_missing_columns_on_sqlite(self) -> None:
        original_engine = main_mod.engine
        try:
            temp_engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
            with temp_engine.begin() as conn:
                conn.execute(text("CREATE TABLE clients (id INTEGER PRIMARY KEY, name TEXT)"))
            main_mod.engine = temp_engine
            main_mod._ensure_clients_columns()
            with temp_engine.begin() as conn:
                rows = conn.execute(text("PRAGMA table_info(clients)")).fetchall()
                names = {r[1] for r in rows}
            self.assertIn("country_code", names)
            self.assertIn("postal_code", names)
            self.assertIn("city", names)
        finally:
            main_mod.engine = original_engine


if __name__ == "__main__":
    unittest.main()

