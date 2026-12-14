from __future__ import annotations

import argparse
from pathlib import Path
import sys

from app.core.config import settings
from app.db.migrations.runner import MigrationRunner


def _parse_baseline_csv(raw: str) -> set[str]:
    versions = {part.strip() for part in raw.split(",") if part.strip()}
    if not versions:
        raise ValueError("--baseline requires at least one version, e.g. 0150,0151")
    return versions


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Apply or rollback SQL migrations (dry-run by default)."
    )
    parser.add_argument(
        "--dsn",
        default=settings.DATABASE_URL,
        help="Database DSN, e.g. sqlite:///... or postgresql+psycopg2://...",
    )
    parser.add_argument(
        "--rollback-to",
        default=None,
        help="Rollback target version, e.g. 0150 or 0000.",
    )
    parser.add_argument(
        "--baseline-from",
        default=None,
        help="Mark all migrations below this version as already applied, e.g. 0162.",
    )
    parser.add_argument(
        "--baseline",
        default=None,
        help="Mark explicit comma-separated versions as applied, e.g. 0150,0151,0160.",
    )
    parser.add_argument(
        "--migrations-dir",
        default=None,
        help="Optional custom migrations directory (for tests/debug).",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually execute changes. Without this flag, only prints dry-run plan.",
    )
    parser.add_argument(
        "--allow-sqlite-only",
        action="store_true",
        help=(
            "Allow executing sqlite-only SQL in postgres mode. "
            "Default behavior in postgres mode is to skip sqlite-only migrations."
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.rollback_to and (args.baseline_from or args.baseline):
        print("ERROR: --rollback-to cannot be combined with --baseline* options", file=sys.stderr)
        return 1
    if args.baseline_from and args.baseline:
        print("ERROR: use only one of --baseline-from or --baseline", file=sys.stderr)
        return 1

    migrations_dir = Path(args.migrations_dir).resolve() if args.migrations_dir else None
    dsn_lower = str(args.dsn).lower()
    postgres_mode = dsn_lower.startswith("postgresql")
    skip_sqlite_only = postgres_mode and not args.allow_sqlite_only

    runner = MigrationRunner(
        dsn=args.dsn,
        migrations_dir=migrations_dir,
        skip_sqlite_only=skip_sqlite_only,
    )
    try:
        if args.rollback_to:
            actions = runner.rollback_to(target_version=args.rollback_to, apply=args.apply)
        elif args.baseline_from:
            actions = runner.baseline(baseline_from=args.baseline_from, apply=args.apply)
        elif args.baseline:
            actions = runner.baseline(
                baseline_versions=_parse_baseline_csv(args.baseline), apply=args.apply
            )
        else:
            actions = runner.apply_pending(apply=args.apply)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    finally:
        runner.close()

    for line in actions:
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
