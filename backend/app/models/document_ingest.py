"""Durable TEMP/scan/CLEAN outbox; no document is trusted by filename or MIME."""
from datetime import datetime

from sqlalchemy import DateTime, Integer, String, JSON, CheckConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class DocumentIngest(Base):
    __tablename__ = "document_ingests"
    __table_args__ = (
        CheckConstraint("scan_status IN ('TEMP','CLEAN','INFECTED','FAILED')"),
        CheckConstraint("work_status IN ('QUEUED','RUNNING','COMPLETE','BLOCKED','FAILED')"),
        CheckConstraint("size_bytes > 0 AND size_bytes <= 26214400"),
        CheckConstraint("worker_slot IS NULL OR worker_slot IN (0,1)"),
        CheckConstraint("(work_status = 'RUNNING' AND worker_slot IS NOT NULL) OR (work_status <> 'RUNNING' AND worker_slot IS NULL)"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    client_id: Mapped[int | None] = mapped_column(Integer)
    actor_user_id: Mapped[int | None] = mapped_column(Integer)
    draft_document_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    inbound_attachment_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    order_id: Mapped[int | None] = mapped_column(Integer)
    order_document_id: Mapped[int | None] = mapped_column(Integer)
    doc_type: Mapped[str] = mapped_column(String(32), default="other", nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_path: Mapped[str] = mapped_column(String(1024), unique=True, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    scan_status: Mapped[str] = mapped_column(String(16), default="TEMP", nullable=False)
    work_status: Mapped[str] = mapped_column(String(16), default="QUEUED", nullable=False, index=True)
    claim_token: Mapped[str | None] = mapped_column(String(32))
    worker_slot: Mapped[int | None] = mapped_column(Integer, unique=True)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime)
    scanner_version: Mapped[str | None] = mapped_column(String(255))
    error_code: Mapped[str | None] = mapped_column(String(80))
    extraction: Mapped[dict | None] = mapped_column(JSON)
    upload_options: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
