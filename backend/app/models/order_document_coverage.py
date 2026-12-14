from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class OrderDocumentCoverage(Base):
    __tablename__ = "order_document_coverages"
    __table_args__ = (
        UniqueConstraint("order_id", "doc_id", "covered_doc_type", name="uq_doc_coverage"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), nullable=False, index=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"), nullable=False, index=True)

    doc_id: Mapped[int] = mapped_column(ForeignKey("order_documents.id"), nullable=False, index=True)

    covered_doc_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)

    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)
