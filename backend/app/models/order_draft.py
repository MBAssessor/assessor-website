from datetime import datetime

import sqlalchemy as sa
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


class OrderDraft(Base):
    __tablename__ = "order_drafts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id"), nullable=True, index=True)
    inbound_message_id: Mapped[int | None] = mapped_column(
        "source_inbound_message_id",
        ForeignKey("inbound_messages.id"),
        nullable=True,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft", index=True)
    extracted_data: Mapped[dict] = mapped_column("declaration_data", sa.JSON, nullable=False, default=dict)
    reviewer_notes: Mapped[str | None] = mapped_column("notes", Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )

    documents: Mapped[list["DraftDocument"]] = relationship(
        "DraftDocument",
        back_populates="draft",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    order = relationship("Order", backref="draft", uselist=False)
