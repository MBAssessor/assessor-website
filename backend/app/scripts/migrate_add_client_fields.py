from sqlalchemy import text
from app.db.session import engine


FIELDS = [
    # name, sqlite_type, pg_type
    ("company_code", "TEXT", "VARCHAR(50)"),
    ("vat_code", "TEXT", "VARCHAR(50)"),
    ("eori_code", "TEXT", "VARCHAR(50)"),
    ("address", "TEXT", "VARCHAR(255)"),
    ("broker_contract_no", "TEXT", "VARCHAR(100)"),
    # ISO date stored as TEXT in sqlite; DATE in postgres
    ("broker_contract_date", "TEXT", "DATE"),
]


def _sqlite_has_column(conn, table: str, column: str) -> bool:
    rows = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
    # PRAGMA table_info: cid, name, type, notnull, dflt_value, pk
    return any(r[1] == column for r in rows)


def _pg_has_column(conn, table: str, column: str) -> bool:
    res = conn.execute(
        text(
            """
            SELECT 1
            FROM information_schema.columns
            WHERE table_name = :table AND column_name = :column
            """
        ),
        {"table": table, "column": column},
    ).first()
    return res is not None


def main() -> None:
    dialect = engine.dialect.name  # 'sqlite', 'postgresql', ...
    with engine.begin() as conn:
        for name, sqlite_type, pg_type in FIELDS:
            if dialect == "sqlite":
                exists = _sqlite_has_column(conn, "clients", name)
                if not exists:
                    conn.execute(text(f"ALTER TABLE clients ADD COLUMN {name} {sqlite_type}"))
                    print(f"[sqlite] added column clients.{name}")
                else:
                    print(f"[sqlite] exists clients.{name} (skip)")
            elif dialect == "postgresql":
                exists = _pg_has_column(conn, "clients", name)
                if not exists:
                    conn.execute(text(f'ALTER TABLE clients ADD COLUMN "{name}" {pg_type}'))
                    print(f"[postgresql] added column clients.{name}")
                else:
                    print(f"[postgresql] exists clients.{name} (skip)")
            else:
                raise RuntimeError(f"Unsupported dialect: {dialect}")

    print("Migration done.")


if __name__ == "__main__":
    main()
