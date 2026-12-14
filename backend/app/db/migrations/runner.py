from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from contextlib import contextmanager
import re
import json

from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError


UP_PATTERN = re.compile(r"^(\d{4})_.*\.sql$")
DOWN_PATTERN = re.compile(r"^(\d{4})_.*(?:__rollback|\.rollback)\.sql$")
ROLLBACK_SUFFIXES = ("__rollback.sql", ".rollback.sql")
SQLITE_ONLY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bAUTOINCREMENT\b", re.IGNORECASE),
    re.compile(r"\bPRAGMA\b", re.IGNORECASE),
    re.compile(r"\bsqlite_master\b", re.IGNORECASE),
    re.compile(r"\bWITHOUT\s+ROWID\b", re.IGNORECASE),
)


@dataclass(frozen=True)
class MigrationFileSet:
    version: str
    up_path: Path
    down_path: Path | None = None


def _default_migrations_dir() -> Path:
    return Path(__file__).resolve().parent


def discover_migration_files(migrations_dir: Path | None = None) -> list[MigrationFileSet]:
    base = migrations_dir or _default_migrations_dir()
    grouped: dict[str, dict[str, Path | None]] = {}

    for path in sorted(base.glob("*.sql")):
        name = path.name
        if any(name.endswith(suffix) for suffix in ROLLBACK_SUFFIXES):
            match = DOWN_PATTERN.match(name)
            if match:
                version = match.group(1)
                entry = grouped.setdefault(version, {"up": None, "down": None})
                if entry["down"] is not None:
                    raise RuntimeError(f"duplicate rollback migration {version}: {entry['down'].name}, {name}")
                entry["down"] = path
            continue

        match = UP_PATTERN.match(name)
        if match:
            version = match.group(1)
            entry = grouped.setdefault(version, {"up": None, "down": None})
            if entry["up"] is not None:
                raise RuntimeError(f"duplicate migration {version}: {entry['up'].name}, {name}")
            entry["up"] = path

    migrations: list[MigrationFileSet] = []
    for version in sorted(grouped.keys()):
        up_path = grouped[version]["up"]
        if up_path is None:
            continue
        migrations.append(
            MigrationFileSet(
                version=version,
                up_path=up_path,
                down_path=grouped[version]["down"],
            )
        )
    return migrations


def compute_checksum(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def is_sqlite_only(sql_text: str) -> bool:
    return any(pattern.search(sql_text) for pattern in SQLITE_ONLY_PATTERNS)


class MigrationRunner:
    def __init__(
        self,
        dsn: str,
        migrations_dir: Path | None = None,
        *,
        skip_sqlite_only: bool | None = None,
        target_dialect: str | None = None,
    ) -> None:
        self.dsn = dsn
        self.engine = create_engine(dsn, future=True)
        self.dialect = self.engine.dialect.name
        self.target_dialect = (target_dialect or self.dialect).lower()
        default_dir = _default_migrations_dir()
        postgres_dir = default_dir / "postgresql"
        if migrations_dir is not None:
            self.migrations_dir = migrations_dir
        elif self.target_dialect.startswith("postgres") and postgres_dir.is_dir():
            self.migrations_dir = postgres_dir
        else:
            self.migrations_dir = default_dir
        default_skip = self.target_dialect.startswith("postgres")
        self.skip_sqlite_only = default_skip if skip_sqlite_only is None else skip_sqlite_only

    def close(self) -> None:
        self.engine.dispose()

    def _ensure_schema_migrations(self) -> None:
        sql = """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version TEXT PRIMARY KEY,
            checksum TEXT NOT NULL,
            applied_at TIMESTAMP NOT NULL
        )
        """
        with self.engine.begin() as conn:
            conn.exec_driver_sql(sql)
            if self.dialect == "postgresql" and (self.migrations_dir / "compatibility" / "manifest.json").is_file():
                conn.exec_driver_sql("""CREATE TABLE IF NOT EXISTS schema_migration_executions (
                    id BIGSERIAL PRIMARY KEY, version TEXT NOT NULL,
                    direction TEXT NOT NULL CHECK(direction IN ('up','down')),
                    original_checksum TEXT NOT NULL, execution_checksum TEXT NOT NULL,
                    execution_file TEXT NOT NULL, executed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )""")

    def _check_execution_history(self, migration: MigrationFileSet) -> None:
        execution = self._execution_file(migration)
        if execution == migration.up_path:
            return
        with self.engine.connect() as conn:
            exists = conn.execute(text("SELECT to_regclass('schema_migration_executions')")).scalar_one()
            if exists is None:
                return  # Historical ledger predates provenance; never invent/backfill it.
            row = conn.execute(text("""SELECT direction,original_checksum,execution_checksum
                FROM schema_migration_executions WHERE version=:v ORDER BY id DESC LIMIT 1"""), {"v": migration.version}).first()
        if row and row[0] == "up" and (row[1] != compute_checksum(migration.up_path) or row[2] != compute_checksum(execution)):
            raise RuntimeError(f"execution checksum mismatch for applied version {migration.version}")

    def _record_execution(self, migration: MigrationFileSet, execution: Path, *, down: bool = False) -> None:
        original = migration.down_path if down else migration.up_path
        if original == execution:
            return
        with self.engine.begin() as conn:
            conn.execute(text("""INSERT INTO schema_migration_executions
                (version,direction,original_checksum,execution_checksum,execution_file)
                VALUES(:v,:d,:o,:e,:f)"""), {"v": migration.version, "d": "down" if down else "up",
                    "o": compute_checksum(migration.up_path), "e": compute_checksum(execution), "f": execution.name})

    @staticmethod
    def _pg_lock_key() -> int:
        digest = sha256(b"assessor_migrations").digest()
        return int.from_bytes(digest[:8], byteorder="big", signed=True)

    @contextmanager
    def _migration_lock(self):
        if self.dialect != "postgresql":
            yield
            return

        lock_conn = self.engine.raw_connection()
        try:
            cursor = lock_conn.cursor()
            try:
                cursor.execute("SELECT pg_advisory_lock(%s)", (self._pg_lock_key(),))
                yield
            finally:
                cursor.execute("SELECT pg_advisory_unlock(%s)", (self._pg_lock_key(),))
                cursor.close()
                lock_conn.commit()
        finally:
            lock_conn.close()

    def _load_applied(self) -> dict[str, str]:
        try:
            with self.engine.connect() as conn:
                rows = conn.execute(
                    text("SELECT version, checksum FROM schema_migrations ORDER BY version")
                ).all()
            return {str(row[0]): str(row[1]) for row in rows}
        except SQLAlchemyError:
            return {}

    def _record_applied(self, version: str, checksum: str) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO schema_migrations (version, checksum, applied_at)
                    VALUES (:version, :checksum, :applied_at)
                    ON CONFLICT (version)
                    DO UPDATE SET
                        checksum = EXCLUDED.checksum,
                        applied_at = EXCLUDED.applied_at
                    """
                ),
                {
                    "version": version,
                    "checksum": checksum,
                    "applied_at": datetime.now(timezone.utc).replace(tzinfo=None),
                },
            )

    def _remove_applied(self, version: str) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                text("DELETE FROM schema_migrations WHERE version = :version"),
                {"version": version},
            )

    def _execute_sql_file(self, path: Path) -> None:
        sql_text = path.read_text(encoding="utf-8")
        raw_conn = self.engine.raw_connection()
        try:
            cursor = raw_conn.cursor()
            try:
                if self.dialect == "sqlite":
                    cursor.executescript(sql_text)
                else:
                    cursor.execute(sql_text)
                raw_conn.commit()
            finally:
                cursor.close()
        except Exception:
            raw_conn.rollback()
            raise
        finally:
            raw_conn.close()

    def _is_sqlite_only_file(self, path: Path) -> bool:
        return is_sqlite_only(path.read_text(encoding="utf-8"))

    def _execution_file(self, migration: MigrationFileSet, *, down: bool = False) -> Path:
        """Pinned PG implementations without rewriting historical source identities.

        schema_migrations.checksum continues identifying the original up file.
        A compatibility manifest pins both that immutable source and the actual
        dialect implementation. The returned action records both hashes; no
        legacy ledger checksum is accepted merely because a replacement exists.
        """
        original = migration.down_path if down else migration.up_path
        if original is None:
            raise RuntimeError(f"rollback SQL is missing for version {migration.version}")
        manifest_path = self.migrations_dir / "compatibility" / "manifest.json"
        if self.dialect != "postgresql" or not manifest_path.is_file():
            return original
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("formatVersion") != 1:
            raise RuntimeError("unsupported PostgreSQL compatibility manifest")
        entry = manifest["migrations"].get(migration.version)
        if entry is None:
            return original
        for label, path in (("up", migration.up_path), ("down", migration.down_path)):
            pin = entry["original"][label]
            if path is None or path.name != pin["file"] or compute_checksum(path) != pin["sha256"]:
                raise RuntimeError(f"compatibility original checksum mismatch for {migration.version} {label}")
        direction = "down" if down else "up"
        pin = entry["execution"][direction]
        path = (manifest_path.parent / pin["file"]).resolve()
        if path.parent != manifest_path.parent.resolve() or compute_checksum(path) != pin["sha256"]:
            raise RuntimeError(f"compatibility execution checksum mismatch for {migration.version} {direction}")
        return path

    @staticmethod
    def _execution_provenance(original: Path, execution: Path) -> str:
        if execution == original:
            return ""
        return f" pg_execution={execution.name} execution_checksum={compute_checksum(execution)}"

    def _should_skip_sqlite_only(self, path: Path) -> bool:
        return (
            self.skip_sqlite_only
            and self.target_dialect.startswith("postgres")
            and self._is_sqlite_only_file(path)
        )

    def apply_pending(self, apply: bool = False) -> list[str]:
        with self._migration_lock():
            migrations = discover_migration_files(self.migrations_dir)
            applied = self._load_applied()
            actions: list[str] = []
            pending: list[MigrationFileSet] = []

            for migration in migrations:
                self._execution_file(migration)
                checksum = compute_checksum(migration.up_path)
                existing = applied.get(migration.version)
                if existing is None:
                    pending.append(migration)
                    continue
                if existing != checksum:
                    raise RuntimeError(
                        f"checksum mismatch for version {migration.version}: "
                        f"db={existing} file={checksum}"
                    )
                self._check_execution_history(migration)

            if not pending:
                actions.append("No pending migrations.")
                return actions

            mode = "APPLY" if apply else "DRY_RUN"
            for migration in pending:
                execution = self._execution_file(migration)
                if self._should_skip_sqlite_only(execution):
                    actions.append(
                        f"[SKIP] sqlite-only migration {migration.version} "
                        f"-> {migration.up_path.name} (postgres mode)"
                    )
                    continue
                actions.append(
                    f"[{mode}] up {migration.version} -> {migration.up_path.name} "
                    f"checksum={compute_checksum(migration.up_path)}"
                    + self._execution_provenance(migration.up_path, execution)
                )

            if not apply:
                return actions

            self._ensure_schema_migrations()
            for migration in pending:
                execution = self._execution_file(migration)
                if self._should_skip_sqlite_only(execution):
                    continue
                checksum = compute_checksum(migration.up_path)
                self._execute_sql_file(execution)
                self._record_execution(migration, execution)
                self._record_applied(migration.version, checksum)

            return actions

    def rollback_to(self, target_version: str, apply: bool = False) -> list[str]:
        if not re.fullmatch(r"\d{4}", target_version):
            raise ValueError("target version must be a 4-digit string, e.g. 0150 or 0000")

        with self._migration_lock():
            migrations = discover_migration_files(self.migrations_dir)
            migration_by_version = {m.version: m for m in migrations}
            applied = self._load_applied()
            actions: list[str] = []

            to_rollback = sorted(
                [version for version in applied.keys() if version > target_version],
                reverse=True,
            )
            if not to_rollback:
                actions.append("No migrations to rollback.")
                return actions

            for version in to_rollback:
                migration = migration_by_version.get(version)
                if migration is None or migration.down_path is None:
                    raise RuntimeError(f"rollback SQL is missing for version {version}")
                if applied[version] != compute_checksum(migration.up_path):
                    raise RuntimeError(f"checksum mismatch for version {version}: db={applied[version]} file={compute_checksum(migration.up_path)}")
                self._check_execution_history(migration)
                execution = self._execution_file(migration, down=True)
                mode = "ROLLBACK" if apply else "DRY_RUN"
                if self._should_skip_sqlite_only(execution):
                    actions.append(
                        f"[SKIP] sqlite-only rollback {version} "
                        f"-> {migration.down_path.name} (postgres mode)"
                    )
                    continue
                actions.append(f"[{mode}] down {version} -> {migration.down_path.name}" + self._execution_provenance(migration.down_path, execution))

            if not apply:
                return actions

            self._ensure_schema_migrations()
            for version in to_rollback:
                migration = migration_by_version[version]
                assert migration.down_path is not None
                execution = self._execution_file(migration, down=True)
                if self._should_skip_sqlite_only(execution):
                    self._remove_applied(version)
                    continue
                self._execute_sql_file(execution)
                self._record_execution(migration, execution, down=True)
                self._remove_applied(version)

            return actions

    def baseline(
        self,
        baseline_from: str | None = None,
        baseline_versions: set[str] | None = None,
        apply: bool = False,
    ) -> list[str]:
        if bool(baseline_from) == bool(baseline_versions):
            raise ValueError("provide exactly one of baseline_from or baseline_versions")

        if baseline_from and not re.fullmatch(r"\d{4}", baseline_from):
            raise ValueError("baseline_from must be a 4-digit version, e.g. 0162")

        with self._migration_lock():
            migrations = discover_migration_files(self.migrations_dir)
            migration_by_version = {m.version: m for m in migrations}
            available_versions = set(migration_by_version.keys())
            applied = self._load_applied()

            if baseline_from:
                selected_versions = sorted(v for v in available_versions if v < baseline_from)
            else:
                assert baseline_versions is not None
                unknown = sorted(v for v in baseline_versions if v not in available_versions)
                if unknown:
                    raise RuntimeError(
                        f"baseline versions not found in migrations dir: {', '.join(unknown)}"
                    )
                selected_versions = sorted(baseline_versions)

            actions: list[str] = []
            to_mark: list[MigrationFileSet] = []
            for version in selected_versions:
                migration = migration_by_version[version]
                checksum = compute_checksum(migration.up_path)
                existing = applied.get(version)
                if existing is not None and existing != checksum:
                    raise RuntimeError(
                        f"checksum mismatch for version {version}: db={existing} file={checksum}"
                    )
                if existing is None:
                    to_mark.append(migration)

            if not to_mark:
                actions.append("No migrations to baseline.")
                return actions

            mode = "BASELINE" if apply else "DRY_RUN"
            for migration in to_mark:
                actions.append(
                    f"[{mode}] baseline {migration.version} -> {migration.up_path.name} "
                    f"checksum={compute_checksum(migration.up_path)}"
                )

            if not apply:
                return actions

            self._ensure_schema_migrations()
            for migration in to_mark:
                self._record_applied(migration.version, compute_checksum(migration.up_path))
            return actions
