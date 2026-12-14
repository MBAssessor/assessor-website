from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class OrderDraftUpdateRequest(BaseModel):
    data: dict[str, Any] = Field(default_factory=dict)


class OrderDraftResponse(BaseModel):
    order_id: int
    data: dict[str, Any] = Field(default_factory=dict)
    updated_at: datetime | None = None
    updated_by_user_id: int | None = None
