from datetime import datetime

import sqlalchemy as sa
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, CheckConstraint, Index
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class OrderSubmission(Base):
    __tablename__ = "order_submissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[int | None] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), nullable=True, index=True)
    record_submission_id: Mapped[int | None] = mapped_column(sa.BigInteger, nullable=True)
    manual_root_submission_id: Mapped[int | None] = mapped_column(ForeignKey("order_submissions.id", ondelete="RESTRICT"), nullable=True)
    manual_previous_submission_id: Mapped[int | None] = mapped_column(ForeignKey("order_submissions.id", ondelete="RESTRICT"), nullable=True)
    manual_sequence: Mapped[int | None] = mapped_column(Integer, nullable=True)
    __table_args__ = (
        CheckConstraint("(order_id IS NOT NULL AND record_submission_id IS NULL) OR (order_id IS NULL AND record_submission_id IS NOT NULL)", name="transport_exactly_one_owner"),
        CheckConstraint("record_submission_id IS NULL OR (max_retries=0 AND retry_count=0 AND next_retry_at IS NULL AND next_poll_at IS NULL)", name="transport_archive_no_retry"),
        CheckConstraint("(manual_root_submission_id IS NULL AND manual_previous_submission_id IS NULL AND manual_sequence IS NULL) OR (manual_root_submission_id IS NOT NULL AND manual_previous_submission_id IS NOT NULL AND manual_sequence IS NOT NULL AND manual_sequence>=2 AND manual_root_submission_id<>id AND manual_previous_submission_id<>id AND record_submission_id IS NOT NULL AND order_id IS NULL AND lrn IS NULL)", name="transport_manual_retry_shape"),
        Index("ix_transport_record_source", "record_submission_id"),
        Index("ux_transport_record_source", "record_submission_id", unique=True, postgresql_where=sa.text("record_submission_id IS NOT NULL AND manual_root_submission_id IS NULL"), sqlite_where=sa.text("record_submission_id IS NOT NULL AND manual_root_submission_id IS NULL")),
        Index("ux_transport_manual_previous", "manual_previous_submission_id", unique=True),
        Index("ux_transport_manual_sequence", "manual_root_submission_id", "manual_sequence", unique=True),
        Index("ux_transport_manual_request", "idempotency_key", unique=True, postgresql_where=sa.text("record_submission_id IS NOT NULL AND idempotency_key IS NOT NULL"), sqlite_where=sa.text("record_submission_id IS NOT NULL AND idempotency_key IS NOT NULL")),
    )
    transport: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    lrn: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    mrn: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    provider_correlation_id: Mapped[str | None] = mapped_column(String, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String, nullable=True)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    last_error_code: Mapped[str | None] = mapped_column(String, nullable=True)
    last_error_detail: Mapped[str | None] = mapped_column(String, nullable=True)
    last_attempt_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_provider_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_retries: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_status_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    uploaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_poll_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_poll_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    poll_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_poll_error: Mapped[str | None] = mapped_column(String, nullable=True)
    last_result_json: Mapped[dict | None] = mapped_column(sa.JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow
    )
