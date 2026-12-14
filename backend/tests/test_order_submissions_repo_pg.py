from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import os
from pathlib import Path
import sys
import unittest
from uuid import uuid4

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.db.order_submissions_repo import allocate_next_lrn


class TestOrderSubmissionsRepoPG(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        db_url = os.getenv("TEST_DATABASE_URL", "").strip()
        if not db_url:
            raise unittest.SkipTest("TEST_DATABASE_URL is not set")

        cls.engine = create_engine(db_url, future=True)
        cls.schema = f"test_lrn_{uuid4().hex[:12]}"
        with cls.engine.begin() as conn:
            conn.execute(text(f'CREATE SCHEMA "{cls.schema}"'))
            conn.execute(
                text(
                    f"""
                    CREATE TABLE "{cls.schema}".lrn_sequences (
                        year_yy CHAR(2) NOT NULL,
                        user_code CHAR(2) NOT NULL,
                        last_seq INTEGER NOT NULL,
                        PRIMARY KEY (year_yy, user_code)
                    )
                    """
                )
            )
        cls.SessionLocal = sessionmaker(bind=cls.engine, autocommit=False, autoflush=False, future=True)

    @classmethod
    def tearDownClass(cls) -> None:
        if hasattr(cls, "engine") and hasattr(cls, "schema"):
            with cls.engine.begin() as conn:
                conn.execute(text(f'DROP SCHEMA IF EXISTS "{cls.schema}" CASCADE'))
            cls.engine.dispose()

    def _allocate(self, dt: datetime) -> dict[str, str | int]:
        with self.SessionLocal() as db:
            db.execute(text(f'SET search_path TO "{self.schema}"'))
            result = allocate_next_lrn(db, now=dt)
            db.commit()
            return result

    def test_allocate_next_lrn_increments_sequence(self) -> None:
        now = datetime(2026, 3, 1, tzinfo=timezone.utc)
        first = self._allocate(now)
        second = self._allocate(now)

        self.assertNotEqual(first["lrn"], second["lrn"])
        self.assertEqual(first["seq"], 1)
        self.assertEqual(second["seq"], 2)

    def test_allocate_next_lrn_new_year_starts_new_counter(self) -> None:
        old_year = self._allocate(datetime(2026, 12, 31, tzinfo=timezone.utc))
        new_year = self._allocate(datetime(2027, 1, 1, tzinfo=timezone.utc))

        self.assertEqual(old_year["yy"], "26")
        self.assertEqual(new_year["yy"], "27")
        self.assertEqual(new_year["seq"], 1)

    def test_allocate_next_lrn_parallel_unique(self) -> None:
        now = datetime(2028, 5, 10, tzinfo=timezone.utc)

        def _worker() -> dict[str, str | int]:
            return self._allocate(now)

        with ThreadPoolExecutor(max_workers=5) as pool:
            results = list(pool.map(lambda _: _worker(), range(5)))

        lrns = [str(r["lrn"]) for r in results]
        seqs = [int(r["seq"]) for r in results]

        self.assertEqual(len(lrns), len(set(lrns)))
        self.assertEqual(len(seqs), len(set(seqs)))


if __name__ == "__main__":
    unittest.main()
