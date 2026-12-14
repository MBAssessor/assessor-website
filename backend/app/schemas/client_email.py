from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class ClientEmailBase(BaseModel):
    client_id: int = Field(..., ge=1)
    email: EmailStr


class ClientEmailCreate(ClientEmailBase):
    """
    POST payload for admin whitelist email creation.
    """
    pass


class ClientEmailPatch(BaseModel):
    """
    PATCH payload - minimal toggle.
    """
    is_active: bool


class ClientEmailOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    client_id: int
    email: EmailStr
    is_active: bool
    created_at: datetime
    updated_at: Optional[datetime] = None
