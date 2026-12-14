from datetime import datetime
from pydantic import BaseModel, Field

ALLOWED_STATUSES = {"new", "in_review", "waiting_client", "prepared", "submitted", "released", "done"}
ALLOWED_EVENT_TYPES = {"comment", "status_change", "system"}


class OrderTimelineEventOut(BaseModel):
    id: int
    order_id: int
    ts_utc: datetime
    actor_user_id: int
    event_type: str
    from_status: str | None
    to_status: str | None
    comment: str | None

    model_config = {"from_attributes": True}


class OrderCommentCreate(BaseModel):
    comment: str = Field(min_length=1, max_length=2000)
