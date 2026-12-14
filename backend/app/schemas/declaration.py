from datetime import datetime
from typing import Any

from pydantic import BaseModel


class DeclarationCreateRequest(BaseModel):
    message_type: str = "IE513"


class DeclarationOut(BaseModel):
    id: int
    parent_declaration_id: int | None = None
    revision_no: int
    order_id: int
    status: str
    submission_status: str | None = None
    message_type: str
    created_at: datetime
    validation_ok: bool
    missing_fields_count: int


class DeclarationDetailOut(DeclarationOut):
    client_id: int
    dataset_json: dict[str, Any]
    dataset_missing_fields: list[str]
    validation_json: dict[str, Any]
    xml_text: str
    last_submit_at: datetime | None = None
    last_submit_mode: str | None = None
    last_submit_provider: str | None = None
    last_submit_result_json: dict[str, Any] | None = None


class DeclarationSubmitOut(BaseModel):
    declaration_id: int
    mode: str
    allowed: bool
    validation_ok: bool
    provider: str
    provider_ok: bool
    provider_message: str
    provider_error_code: str | None = None
    provider_details: dict[str, Any] | None = None


class DeclarationSubmitReadinessCheckOut(BaseModel):
    name: str
    ok: bool
    severity: str
    detail: str | None = None


class DeclarationSubmitPolicyOut(BaseModel):
    submit_armed: bool
    submit_armed_env: bool
    submit_armed_db: bool
    require_validation_ok: bool
    require_missing_fields_empty: bool
    require_latest_revision: bool


class DeclarationSubmitReadinessOut(BaseModel):
    declaration_id: int
    armed: bool
    ready: bool
    checks: list[DeclarationSubmitReadinessCheckOut]
    blockers: list[str]
    policy: DeclarationSubmitPolicyOut


class EmVartaiPayloadPreviewOut(BaseModel):
    declaration_id: int
    message_type: str
    operation: str
    soap_action: str
    endpoint_url: str
    http_headers: dict[str, str]
    soap_envelope: str
    xml_size_bytes: int
    soap_size_bytes: int
    generated_at: str


class SubmitArmStateOut(BaseModel):
    armed: bool
    env_master_lock: bool
    updated_at: datetime | None = None
    updated_by_user_id: int | None = None


class SubmitArmStateUpdateRequest(BaseModel):
    armed: bool


class DeclarationSubmissionAttemptOut(BaseModel):
    id: int
    declaration_id: int
    created_at: datetime
    mode: str
    provider: str
    armed_env: bool
    armed_db: bool
    ready: bool
    result_status: str
    result_json: dict[str, Any]
