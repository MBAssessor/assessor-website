from datetime import datetime
from pydantic import BaseModel, ConfigDict, model_validator, field_serializer
from typing import Optional, Dict, Any, Literal


class BapUserCertRequestBase(BaseModel):
    first_name: str
    last_name: str
    full_name: str
    email: str
    generator_mode: str = "windows_inf"
    label: Optional[str] = None
    status: str = "draft"


class BapUserCertRequestCreate(BapUserCertRequestBase):
    generator_mode: Literal["windows_inf", "openssl_linux"] = "windows_inf"
    status: Literal["draft"] = "draft"

    @model_validator(mode="before")
    @classmethod
    def accept_legacy_pending(cls, values):
        if isinstance(values, dict) and values.get("status") == "pending":
            values = {**values, "status": "draft"}
        return values

    @model_validator(mode="after")
    def validate_identity(self):
        self.first_name = self.first_name.strip()
        self.last_name = self.last_name.strip()
        self.full_name = self.full_name.strip()
        self.email = self.email.strip()
        if not self.first_name or not self.last_name:
            raise ValueError("first_name and last_name must not be empty")
        if self.full_name != f"{self.first_name} {self.last_name}":
            raise ValueError("full_name must equal first_name + space + last_name")
        if self.email.count("@") != 1 or not all(self.email.split("@")) or any(c.isspace() for c in self.email):
            raise ValueError("email must contain a local part and domain")
        return self


class BapUserCertRequestOut(BapUserCertRequestBase):
    @field_serializer('generation_meta_json')
    def public_generation_meta(self, value):
        return {k:v for k,v in (value or {}).items() if not k.startswith('signer_') and k != 'test_login_challenge'}

    model_config = ConfigDict(from_attributes=True)

    id: int
    client_id: int
    created_by_user_id: int
    subject_cn: Optional[str]
    subject_given_name: Optional[str]
    subject_surname: Optional[str]
    san_email: Optional[str]
    generation_meta_json: Optional[Dict[str, Any]]
    crt_parse_meta_json: Optional[Dict[str, Any]]
    bundle_manifest_json: Optional[Dict[str, Any]]
    archived_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime


class BapUserCertRequestList(BaseModel):
    items: list[BapUserCertRequestOut]
    total: int


class BapUserCertGenerateRequest(BaseModel):
    generator_mode: str
    password_mode: Optional[str] = None


class BapUserCertGenerateResponse(BaseModel):
    request_id: int
    status: str
    generator_mode: str
    phase: str
    artifacts_planned: list[str]
    message: str


class BapUserCertUploadCrtRequest(BaseModel):
    filename: str
    content_type: Optional[str] = None


class BapUserCertUploadCrtResponse(BaseModel):
    request_id: int
    status: str
    phase: str
    filename: str
    content_type: Optional[str] = None
    message: str


class BapUserCertGeneratePfxRequest(BaseModel):
    password_mode: Optional[str] = None
    include_chain: bool = False


class BapUserCertGeneratePfxResponse(BaseModel):
    request_id: int
    status: str
    phase: str
    artifacts_planned: list[str]
    message: str


class BapUserCertArtifactResponse(BaseModel):
    request_id: int
    artifact_name: str
    status: str
    phase: str
    message: str


class BapUserCertBundleResponse(BaseModel):
    request_id: int
    status: str
    phase: str
    artifacts_planned: list[str]
    message: str


class BapUserCertWindowsInfResponse(BaseModel):
    request_id: int
    status: str
    phase: str
    generator_mode: str
    filename: str
    content_type: str
    inf_text: str
    message: str


class BapUserCertInstructionsResponse(BaseModel):
    request_id: int
    generator_mode: str
    filename: str
    steps: list[str]
    commands: list[str]
    message: str


class BapUserCertSetupWizardResponse(BaseModel):
    request_id: int
    step: str  # "generate_inf" | "upload_csr" | "upload_crt" | "ready"
    generator_mode: str
    files: dict  # {"inf_available": bool, "csr_uploaded": bool, "crt_uploaded": bool}
    next_action: str
    message: str
    last_event: str | None = None
    last_event_at: str | None = None
