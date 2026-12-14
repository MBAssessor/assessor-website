from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Connection, Engine


DEFAULT_SOURCE_SQLITE = (
    "/srv/assessor/assessor-website/backend/assessor.db"
)

# Deterministic table order for the first migration stage.
# Parent tables must appear before child tables so FK inserts succeed.
TABLE_ORDER: list[str] = [
    "roles",
    "clients",
    "users",
    "sessions",
    "client_emails",
    "client_contacts",
    "projects",
    "orders",
    "order_documents",
    "inbound_messages",
    "inbound_message_attachments",
    "order_status_events",
    "audit_log",
    "billing_events",
    "imap_mailboxes",
    "order_goods_items",
    "order_document_coverages",
    "order_draft_fields",
    "declarations",
    "order_submissions",
    "system_settings",
    "integration_modules",
    # These legacy SQLite tables may be absent in the current PG bootstrap chain.
    # The script handles that deterministically by reporting them as target-missing
    # and skipping them unless/until schema support is added.
    "order_drafts",
    "draft_documents",
    "declaration_submission_attempts",
]


@dataclass(frozen=True)
class TablePlan:
    table: str
    source_exists: bool
    target_exists: bool
    source_count: int
    target_count: int
    common_columns: list[str]
    source_only_columns: list[str]
    target_only_columns: list[str]
    pk_columns: list[str]
    identity_column: str | None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Copy data from SQLite to PostgreSQL (data only; schema must already exist). "
            "Dry-run/plan mode is the default."
        )
    )
    parser.add_argument(
        "--source-sqlite",
        default=DEFAULT_SOURCE_SQLITE,
        help=f"Path to source SQLite DB (default: {DEFAULT_SOURCE_SQLITE})",
    )
    parser.add_argument(
        "--target-dsn",
        required=True,
        help="Target PostgreSQL DSN, e.g. postgresql+psycopg2://assessor:.../assessor_migrations_test",
    )
    parser.add_argument(
        "--tables",
        default="",
        help="Optional comma-separated subset of tables to process in the configured canonical order.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=500,
        help="Insert batch size for apply mode (default: 500).",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually copy data. Without this flag the script only prints the migration plan.",
    )
    return parser


def _sqlite_dsn(path: str) -> str:
    return f"sqlite+pysqlite:///{Path(path).resolve()}"


def _quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _table_exists(engine: Engine, table: str) -> bool:
    return table in set(inspect(engine).get_table_names())


def _column_meta(engine: Engine, table: str) -> dict[str, dict[str, Any]]:
    return {str(col["name"]): col for col in inspect(engine).get_columns(table)}


def _pk_columns(engine: Engine, table: str) -> list[str]:
    payload = inspect(engine).get_pk_constraint(table)
    cols = payload.get("constrained_columns") or []
    return [str(col) for col in cols]


def _identity_column(target_columns: dict[str, dict[str, Any]], pk_columns: list[str]) -> str | None:
    if len(pk_columns) != 1:
        return None
    candidate = pk_columns[0]
    if candidate != "id":
        return None
    if candidate not in target_columns:
        return None
    return candidate


def _count_rows(engine: Engine, table: str) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text(f"SELECT COUNT(*) FROM {_quote_ident(table)}")).scalar_one())


def _normalize_value(value: Any, target_type_name: str) -> Any:
    if value is None:
        return None

    lowered = target_type_name.lower()
    if lowered in {"json", "jsonb"}:
        if isinstance(value, (dict, list)):
            # SQLAlchemy text() inserts do not automatically adapt Python dict/list
            # values for PostgreSQL JSON/JSONB columns, so serialize them to JSON
            # text before binding.
            return json.dumps(value, ensure_ascii=False)
        if isinstance(value, str):
            raw = value.strip()
            if not raw:
                return None
            parsed = json.loads(raw)
            return json.dumps(parsed, ensure_ascii=False)
    if lowered == "boolean":
        if isinstance(value, bool):
            return value
        if isinstance(value, int):
            return bool(value)
        if isinstance(value, str):
            raw = value.strip().lower()
            if raw in {"1", "true", "t", "yes"}:
                return True
            if raw in {"0", "false", "f", "no"}:
                return False
    return value


def _ordered_table_subset(raw_tables: str) -> list[str]:
    if not raw_tables.strip():
        return list(TABLE_ORDER)
    requested = {part.strip() for part in raw_tables.split(",") if part.strip()}
    return [table for table in TABLE_ORDER if table in requested]


def _build_table_plan(source_engine: Engine, target_engine: Engine, table: str) -> TablePlan:
    source_exists = _table_exists(source_engine, table)
    target_exists = _table_exists(target_engine, table)

    source_columns = _column_meta(source_engine, table) if source_exists else {}
    target_columns = _column_meta(target_engine, table) if target_exists else {}

    target_column_order = list(target_columns.keys())
    common_columns = [col for col in target_column_order if col in source_columns]
    source_only_columns = sorted(col for col in source_columns.keys() if col not in target_columns)
    target_only_columns = sorted(col for col in target_columns.keys() if col not in source_columns)

    pk_columns = _pk_columns(target_engine, table) if target_exists else []
    identity_column = _identity_column(target_columns, pk_columns)

    return TablePlan(
        table=table,
        source_exists=source_exists,
        target_exists=target_exists,
        source_count=_count_rows(source_engine, table) if source_exists else 0,
        target_count=_count_rows(target_engine, table) if target_exists else 0,
        common_columns=common_columns,
        source_only_columns=source_only_columns,
        target_only_columns=target_only_columns,
        pk_columns=pk_columns,
        identity_column=identity_column,
    )


def _fetch_source_rows(source_engine: Engine, plan: TablePlan) -> list[dict[str, Any]]:
    if not plan.common_columns:
        return []

    select_cols = ", ".join(_quote_ident(col) for col in plan.common_columns)
    order_clause = ""
    if plan.pk_columns and all(col in plan.common_columns for col in plan.pk_columns):
        order_clause = " ORDER BY " + ", ".join(_quote_ident(col) for col in plan.pk_columns)

    sql = f"SELECT {select_cols} FROM {_quote_ident(plan.table)}{order_clause}"
    with source_engine.connect() as conn:
        rows = conn.execute(text(sql)).mappings().all()
    return [dict(row) for row in rows]


def _delete_target_rows(target_conn: Connection, plans: list[TablePlan]) -> None:
    for plan in reversed(plans):
        if not plan.target_exists or not plan.source_exists:
            continue
        target_conn.execute(text(f"DELETE FROM {_quote_ident(plan.table)}"))


def _insert_target_rows(
    target_conn: Connection,
    target_engine: Engine,
    plan: TablePlan,
    rows: list[dict[str, Any]],
    batch_size: int,
) -> None:
    if not rows or not plan.common_columns:
        return

    target_columns = _column_meta(target_engine, plan.table)
    normalized_rows: list[dict[str, Any]] = []
    for row in rows:
        normalized: dict[str, Any] = {}
        for column in plan.common_columns:
            type_name = target_columns[column]["type"].__class__.__name__
            normalized[column] = _normalize_value(row.get(column), type_name)
        normalized_rows.append(normalized)

    columns_sql = ", ".join(_quote_ident(col) for col in plan.common_columns)
    values_sql = ", ".join(f":{col}" for col in plan.common_columns)
    sql = text(f"INSERT INTO {_quote_ident(plan.table)} ({columns_sql}) VALUES ({values_sql})")

    for i in range(0, len(normalized_rows), batch_size):
        target_conn.execute(sql, normalized_rows[i : i + batch_size])


def _sync_identity_sequences(target_conn: Connection, plans: list[TablePlan]) -> list[str]:
    statements: list[str] = []
    for plan in plans:
        if not plan.target_exists or not plan.identity_column:
            continue
        sql = text(
            f"""
            SELECT setval(
                pg_get_serial_sequence(:table_name, :column_name),
                COALESCE((SELECT MAX(id) FROM {_quote_ident(plan.table)}), 1),
                EXISTS (SELECT 1 FROM {_quote_ident(plan.table)})
            )
            """
        )
        target_conn.execute(
            sql,
            {
                "table_name": plan.table,
                "column_name": plan.identity_column,
            },
        )
        statements.append(f"setval({plan.table}.{plan.identity_column})")
    return statements


def print_plan(plans: list[TablePlan]) -> None:
    print("SQLite -> PostgreSQL migration plan")
    print("----------------------------------")
    for plan in plans:
        status_bits: list[str] = []
        if not plan.source_exists:
            status_bits.append("source-missing")
        if not plan.target_exists:
            status_bits.append("target-missing")
        if plan.source_exists and plan.target_exists and not plan.common_columns:
            status_bits.append("no-common-columns")
        status = ", ".join(status_bits) if status_bits else "copy-ready"

        print(f"- {plan.table}: {status}")
        print(f"  source_rows={plan.source_count} target_rows={plan.target_count}")
        print(f"  common_columns={','.join(plan.common_columns) if plan.common_columns else '-'}")
        if plan.source_only_columns:
            print(f"  source_only_columns={','.join(plan.source_only_columns)}")
        if plan.target_only_columns:
            print(f"  target_only_columns={','.join(plan.target_only_columns)}")


def apply_copy(source_engine: Engine, target_engine: Engine, plans: list[TablePlan], batch_size: int) -> None:
    actionable = [
        plan
        for plan in plans
        if plan.source_exists and plan.target_exists and plan.common_columns
    ]
    rows_by_table = {plan.table: _fetch_source_rows(source_engine, plan) for plan in actionable}
    with target_engine.begin() as target_conn:
        _delete_target_rows(target_conn, actionable)
        for plan in actionable:
            _insert_target_rows(target_conn, target_engine, plan, rows_by_table[plan.table], batch_size)
        sequence_updates = _sync_identity_sequences(target_conn, actionable)
    print("APPLY completed.")
    if sequence_updates:
        print("Sequence sync:")
        for entry in sequence_updates:
            print(f"- {entry}")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    source_engine = create_engine(_sqlite_dsn(args.source_sqlite), future=True)
    target_engine = create_engine(args.target_dsn, future=True)

    try:
        selected_tables = _ordered_table_subset(args.tables)
        plans = [_build_table_plan(source_engine, target_engine, table) for table in selected_tables]
        print_plan(plans)
        if args.apply:
            apply_copy(source_engine, target_engine, plans, batch_size=args.batch_size)
    finally:
        source_engine.dispose()
        target_engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
