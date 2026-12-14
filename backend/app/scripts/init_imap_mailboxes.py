from sqlalchemy import inspect
from sqlalchemy.orm import Session

from app.db.session import SessionLocal, Base, engine

# IMPORTANT: ensure model is imported so Base.metadata knows it
from app.models.imap_mailbox import ImapMailbox  # noqa: F401


def main() -> None:
    # Create table if missing
    inspector = inspect(engine)
    existing = set(inspector.get_table_names())

    if "imap_mailboxes" not in existing:
        Base.metadata.create_all(bind=engine, tables=[ImapMailbox.__table__])
        print("Created table: imap_mailboxes")
    else:
        print("Table already exists: imap_mailboxes")

    # Optional: ensure at least one row exists (disabled by default)
    # with SessionLocal() as db:
    #     ensure_default(db)


def ensure_default(db: Session) -> None:
    row = db.query(ImapMailbox).first()
    if row:
        print(f"imap_mailboxes already has row id={row.id}")
        return

    # NOTE: fill host/username/password later (we'll store password in env, not DB)
    created = ImapMailbox(host="imap.example.com", port=993, username="user@example.com", mailbox="INBOX", last_uid=None, is_enabled=0)
    db.add(created)
    db.commit()
    print(f"Inserted default imap_mailboxes row id={created.id}")


if __name__ == "__main__":
    main()
