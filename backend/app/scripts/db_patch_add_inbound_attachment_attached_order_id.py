from sqlalchemy import text

from app.db.session import engine


def main() -> None:
    with engine.connect() as conn:
        rows = conn.execute(text("PRAGMA table_info(inbound_message_attachments)")).fetchall()
        columns = {row[1] for row in rows}  # row[1] is column name

        if "attached_order_id" not in columns:
            conn.execute(
                text(
                    "ALTER TABLE inbound_message_attachments "
                    "ADD COLUMN attached_order_id INTEGER NULL"
                )
            )

        if "attached_at" not in columns:
            conn.execute(
                text(
                    "ALTER TABLE inbound_message_attachments "
                    "ADD COLUMN attached_at DATETIME NULL"
                )
            )

        conn.commit()

    print("OK: inbound_message_attachments attached_order_id/attached_at ensured")


if __name__ == "__main__":
    main()
