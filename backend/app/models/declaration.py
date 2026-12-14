from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class Declaration(Base):
    __tablename__ = "declarations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    parent_declaration_id: Mapped[int | None] = mapped_column(
        ForeignKey("declarations.id"),
        nullable=True,
        index=True,
    )
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), nullable=False, index=True)
    message_type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    dataset_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    dataset_missing_fields_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    xml_text: Mapped[str] = mapped_column(Text, nullable=False)
    validation_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    submission_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_submit_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_submit_mode: Mapped[str | None] = mapped_column(String(16), nullable=True)
    last_submit_provider: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_submit_result_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)
    updated_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
