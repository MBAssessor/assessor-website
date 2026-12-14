from sqlalchemy import text

from app.db.session import engine


def main() -> None:
    with engine.connect() as conn:
        rows = conn.execute(text("PRAGMA table_info(imap_mailboxes)")).fetchall()
        columns = {row[1] for row in rows}  # row[1] is column name

        if "is_enabled" not in columns:
            conn.execute(
                text("ALTER TABLE imap_mailboxes ADD COLUMN is_enabled INTEGER NOT NULL DEFAULT 1")
            )

        conn.execute(text("UPDATE imap_mailboxes SET is_enabled=0 WHERE id=2"))
        conn.commit()

    print("OK: imap_mailboxes.is_enabled ensured; mailbox_id=2 disabled")


if __name__ == "__main__":
    main()
