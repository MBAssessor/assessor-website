from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class ImapMailbox(Base):
    """
    Stores IMAP mailbox sync cursor (last seen UID) for deterministic polling.
    """
    __tablename__ = "imap_mailboxes"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)

    host: Mapped[str] = mapped_column(String(255), nullable=False)
    port: Mapped[int] = mapped_column(Integer, nullable=False, default=993)
    username: Mapped[str] = mapped_column(String(255), nullable=False)
    mailbox: Mapped[str] = mapped_column(String(255), nullable=False, default="INBOX")

    last_uid: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    uid_validity: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    is_enabled: Mapped[int] = mapped_column(Integer, nullable=False, default=1)  # 1/0 for SQLite

    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)
