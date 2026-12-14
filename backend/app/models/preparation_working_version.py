"""Explicit same-Order preparation lineage; never an inbound/Order duplicate."""
from datetime import datetime
import sqlalchemy as sa
from sqlalchemy.orm import Mapped,mapped_column
from app.db.session import Base

class PreparationWorkingVersion(Base):
    __tablename__='preparation_working_versions'
    working_draft_id:Mapped[int]=mapped_column(sa.ForeignKey('order_drafts.id'),primary_key=True)
    parent_draft_id:Mapped[int]=mapped_column(sa.ForeignKey('order_drafts.id'),nullable=False,unique=True)
    order_id:Mapped[int]=mapped_column(sa.ForeignKey('orders.id'),nullable=False,unique=True)
    client_id:Mapped[int]=mapped_column(sa.ForeignKey('clients.id'),nullable=False)
    request_id:Mapped[str]=mapped_column(sa.String(36),nullable=False,unique=True)
    parent_source_sha256:Mapped[str]=mapped_column(sa.String(64),nullable=False)
    document_map:Mapped[list]=mapped_column(sa.JSON,nullable=False)
    state:Mapped[str]=mapped_column(sa.String(32),nullable=False,default='active')
    result_revision:Mapped[int]=mapped_column(sa.Integer,nullable=False,default=0)
    published_result:Mapped[dict|None]=mapped_column(sa.JSON,nullable=True)
    created_by_user_id:Mapped[int]=mapped_column(sa.ForeignKey('users.id'),nullable=False)
    created_at:Mapped[datetime]=mapped_column(sa.DateTime,nullable=False,default=datetime.utcnow)
    __table_args__=(sa.CheckConstraint('working_draft_id <> parent_draft_id',name='ck_preparation_working_distinct'),sa.CheckConstraint("state IN ('active','parked_rollback')",name='ck_preparation_working_state'),sa.CheckConstraint('result_revision >= 0',name='ck_preparation_result_revision'))
