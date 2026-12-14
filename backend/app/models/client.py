from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


class Client(Base):
    __tablename__ = "clients"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)

    # Company fields (MVP) - SQLite stores these as TEXT
    company_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    vat_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    eori_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # NEW: structured address fields for declarations
    city: Mapped[str | None] = mapped_column(String(128), nullable=True)
    country_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    postal_code: Mapped[str | None] = mapped_column(String(16), nullable=True)
    broker_contract_no: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # store as ISO string "YYYY-MM-DD" for MVP compatibility
    broker_contract_date: Mapped[str | None] = mapped_column(String(10), nullable=True)

    users = relationship("User", back_populates="client")
