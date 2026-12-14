"""Protect PostgreSQL migration ownership without accessing a real database."""
import sys
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.db.startup_bootstrap import bootstrap_development_schema as bootstrap


class BootstrapTests(unittest.TestCase):
    def run_case(self, dialect, environment, self_heal=False):
        engine = SimpleNamespace(dialect=SimpleNamespace(name=dialect))
        metadata, columns = Mock(), Mock()
        settings = SimpleNamespace(ENV=environment, DEV_DB_SELF_HEAL=self_heal)
        result = bootstrap(engine, metadata, columns, settings)
        return engine, metadata, columns, result

    def test_postgresql_never_runs_orm_or_legacy_ddl(self):
        for environment in ("prod", "dev", "test"):
            _, metadata, columns, result = self.run_case("postgresql", environment)
            metadata.create_all.assert_not_called()
            columns.assert_not_called()
            self.assertEqual(result, [])

    def test_development_sqlite_bootstrap_preserved(self):
        for environment in ("dev", "test"):
            engine, metadata, columns, result = self.run_case("sqlite", environment)
            metadata.create_all.assert_called_once_with(bind=engine)
            columns.assert_called_once_with()
            self.assertEqual(result, [])

    def test_production_sqlite_does_not_implicitly_create_schema(self):
        _, metadata, columns, _ = self.run_case("sqlite", "prod")
        metadata.create_all.assert_not_called()
        columns.assert_not_called()

    def test_self_heal_outside_development_sqlite_fails_before_ddl(self):
        for dialect, environment in (("postgresql", "prod"), ("postgresql", "dev"), ("sqlite", "prod")):
            with self.assertRaisesRegex(RuntimeError, "requires_development_sqlite"):
                self.run_case(dialect, environment, self_heal=True)


if __name__ == "__main__":
    unittest.main()
