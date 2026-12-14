from pydantic import BaseModel, Field

ALLOWED_STATUSES = {"new", "in_review", "waiting_client", "prepared", "submitted", "released", "done"}


class OrderStatusUpdate(BaseModel):
    status: str = Field(..., description="New status for order")
    reason: str | None = Field(default=None, description="Optional reason for status change")
