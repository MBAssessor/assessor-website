from __future__ import annotations

from collections.abc import Callable

from sqlalchemy import inspect, text

from app.db.session import engine


def repair_sqlite_schema(print_fn: Callable[[str], None] | None = None) -> list[str]:
    changes: list[str] = []

    if str(engine.dialect.name).lower() != "sqlite":
        if print_fn:
            print_fn("SKIP: DATABASE_URL is not sqlite")
        return changes

    required_columns: dict[str, str] = {
        "provider_correlation_id": "TEXT",
        "idempotency_key": "TEXT",
        "last_error_code": "TEXT",
        "last_error_detail": "TEXT",
        "last_attempt_no": "INTEGER",
        "last_attempt_at": "DATETIME",
        "last_provider_ok": "BOOLEAN",
        "retry_count": "INTEGER NOT NULL DEFAULT 0",
        "max_retries": "INTEGER NOT NULL DEFAULT 5",
        "next_retry_at": "DATETIME",
        "last_status_changed_at": "DATETIME",
        "next_poll_at": "DATETIME",
        "poll_attempts": "INTEGER NOT NULL DEFAULT 0",
        "last_poll_error": "TEXT",
    }

    with engine.begin() as conn:
        insp = inspect(conn)
        table_names = set(insp.get_table_names())

        if "order_submissions" in table_names:
            existing = {str(c.get("name")) for c in insp.get_columns("order_submissions")}
            for col, ddl in required_columns.items():
                if col not in existing:
                    conn.execute(text(f"ALTER TABLE order_submissions ADD COLUMN {col} {ddl}"))
                    changes.append(f"ALTER order_submissions ADD COLUMN {col}")

        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS integration_modules (
                    module_name TEXT PRIMARY KEY,
                    enabled BOOLEAN NOT NULL DEFAULT 0,
                    network_enabled BOOLEAN NOT NULL DEFAULT 0,
                    sync_enabled BOOLEAN NOT NULL DEFAULT 0,
                    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_by TEXT NULL,
                    comment TEXT NULL
                )
                """
            )
        )
        changes.append("CREATE TABLE integration_modules IF NOT EXISTS")

        conn.execute(
            text(
                """
                INSERT OR IGNORE INTO integration_modules (
                    module_name,
                    enabled,
                    network_enabled,
                    sync_enabled,
                    updated_at,
                    updated_by,
                    comment
                ) VALUES (
                    'em_vartai',
                    0,
                    0,
                    0,
                    CURRENT_TIMESTAMP,
                    'sqlite-self-heal',
                    'default OFF seed'
                )
                """
            )
        )
        changes.append("SEED integration_modules em_vartai (INSERT OR IGNORE)")

    if print_fn:
        if changes:
            for item in changes:
                print_fn(f"APPLIED: {item}")
        else:
            print_fn("NOOP: no changes required")
    return changes


def main() -> int:
    changes = repair_sqlite_schema(print_fn=print)
    print(f"DONE: {len(changes)} change(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
