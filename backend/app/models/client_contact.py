from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class ClientContact(Base):
    """
    Client contacts (representatives).
    This is human-facing data (name/role/phone) and can be used by future AI suggestions.
    """

    __tablename__ = "client_contacts"
    __table_args__ = (
        UniqueConstraint("client_id", "email", name="uq_client_contacts_client_id_email"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)

    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), nullable=False, index=True)

    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)

    phone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    role_title: Mapped[str | None] = mapped_column(String(128), nullable=True)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)
