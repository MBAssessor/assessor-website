from __future__ import annotations

from datetime import datetime
from pydantic import BaseModel, Field


class AgentJobPayload(BaseModel):
    target_url: str | None = None
    method: str = "POST"
    headers: dict[str, str] = Field(default_factory=dict)
    body: str | None = None
    timeout_seconds: int = Field(default=30, ge=1, le=300)
    verify_server_tls: bool = True
    allow_redirects: bool = False


class AgentPairIn(BaseModel):
    pairing_code: str = Field(min_length=4, max_length=64)
    device_name: str | None = Field(default=None, max_length=255)


class AgentPairOut(BaseModel):
    paired: bool
    device_id: int
    user_id: int
    client_id: int
    expires_at: datetime


class AgentDeviceOut(BaseModel):
    id: int
    user_id: int
    client_id: int
    device_name: str
    is_active: bool
    last_seen_at: datetime | None = None
    created_at: datetime


class AgentJobOut(BaseModel):
    id: int
    record_id: int
    submission_id: int
    dataset_id: int
    client_id: int
    status: str
    payload_json: AgentJobPayload
    payload_hash: str
    created_at: datetime
    updated_at: datetime


class AgentJobResultIn(BaseModel):
    status: str = Field(pattern="^(done|failed)$")
    http_status: int | None = None
    response_xml: str | None = None
    response_sha256: str | None = None
    response_excerpt: str | None = Field(default=None, max_length=4096)
    error_class: str | None = None
    diag_excerpt: str | None = None
    duration_ms: int | None = Field(default=None, ge=0)


class AgentJobResultOut(BaseModel):
    job_id: int
    status: str
    error_class: str | None = None
    completed_at: datetime | None = None
