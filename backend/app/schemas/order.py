from datetime import datetime
from pydantic import BaseModel, Field


ALLOWED_STATUSES = {"new", "in_review", "waiting_client", "prepared", "submitted", "released", "done"}


class OrderCreate(BaseModel):
    title: str = Field(min_length=1, max_length=255)


class OrderOut(BaseModel):
    id: int
    client_id: int
    order_no: str
    title: str
    status: str
    created_at: datetime
    created_by: int

    model_config = {"from_attributes": True}
