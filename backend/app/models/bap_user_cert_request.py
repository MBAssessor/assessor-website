from datetime import datetime
from sqlalchemy import Integer, String, Text, JSON, TIMESTAMP, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.db.session import Base


class BapUserCertRequest(Base):
    __tablename__ = "bap_user_cert_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    client_id: Mapped[int] = mapped_column(Integer, nullable=False)
    created_by_user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    first_name: Mapped[str] = mapped_column(Text, nullable=False)
    last_name: Mapped[str] = mapped_column(Text, nullable=False)
    full_name: Mapped[str] = mapped_column(Text, nullable=False)
    email: Mapped[str] = mapped_column(Text, nullable=False)
    generator_mode: Mapped[str] = mapped_column(String(50), nullable=False, default="windows_inf")
    label: Mapped[str] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="draft")
    subject_cn: Mapped[str] = mapped_column(Text, nullable=True)
    subject_given_name: Mapped[str] = mapped_column(Text, nullable=True)
    subject_surname: Mapped[str] = mapped_column(Text, nullable=True)
    san_email: Mapped[str] = mapped_column(Text, nullable=True)
    generation_meta_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    crt_parse_meta_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    bundle_manifest_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    archived_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), nullable=False, default=func.now(), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(TIMESTAMP(timezone=True), nullable=False, default=func.now(), server_default=func.now(), onupdate=func.now())

    user = relationship("User", backref="bap_user_cert_requests")
