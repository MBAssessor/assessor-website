from typing import Any

from pydantic import BaseModel, Field


class SubmissionCreateIn(BaseModel):
    provider: str = "file"
    provider_config: dict[str, Any] = {}
    payload: dict[str, Any] = {}


class SubmissionSummaryOut(BaseModel):
    id: int
    order_id: int
    provider: str
    status: str


class SubmissionOut(BaseModel):
    id: int
    order_id: int
    provider: str
    provider_config: dict[str, Any]
    provider_key: str | None = None
    idempotency_key: str | None = None
    status: str
    error_code: str | None
    error_message: str | None
    retry_count: int
    retry_allowed: bool
    created_at: str
    updated_at: str
    artifacts: list[str]
    orchestrator_state: str | None = None
    approval_status: str | None = None
    policy_gate_status: str | None = None
    policy_gate_reasons: list[str] = Field(default_factory=list)
    can_retry: bool | None = None
    can_export_now: bool | None = None
