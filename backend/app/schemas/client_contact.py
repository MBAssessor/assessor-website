from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class ClientContactBase(BaseModel):
    client_id: int = Field(..., ge=1)
    full_name: str = Field(..., min_length=1, max_length=255)
    email: EmailStr
    phone: Optional[str] = Field(default=None, max_length=64)
    role_title: Optional[str] = Field(default=None, max_length=128)


class ClientContactCreate(ClientContactBase):
    pass


class ClientContactPatch(BaseModel):
    # minimal patch: allow toggling and updating basic fields
    full_name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    email: Optional[EmailStr] = None
    phone: Optional[str] = Field(default=None, max_length=64)
    role_title: Optional[str] = Field(default=None, max_length=128)
    is_active: Optional[bool] = None


class ClientContactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    client_id: int
    full_name: str
    email: EmailStr
    phone: Optional[str] = None
    role_title: Optional[str] = None
    is_active: bool
    created_at: datetime
