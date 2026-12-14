from pydantic import BaseModel, Field, field_validator


def _norm_country(v: str | None) -> str | None:
    if v is None:
        return None
    s = v.strip().upper()
    return s or None


def _norm_postal(v: str | None) -> str | None:
    if v is None:
        return None
    s = v.strip()
    return s or None


class ClientOut(BaseModel):
    id: int
    name: str
    company_code: str | None = None
    vat_code: str | None = None
    eori_code: str | None = None
    address: str | None = None
    city: str | None = None

    country_code: str | None = None
    postal_code: str | None = None

    broker_contract_no: str | None = None
    broker_contract_date: str | None = None  # ISO "YYYY-MM-DD" (SQLite MVP)

    class Config:
        from_attributes = True


class ClientCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    company_code: str | None = Field(default=None, max_length=50)
    vat_code: str | None = Field(default=None, max_length=50)
    eori_code: str | None = Field(default=None, max_length=50)
    address: str | None = Field(default=None, max_length=255)
    city: str = Field(..., min_length=1, max_length=128)

    # NEW (required for declarations)
    country_code: str = Field(..., min_length=2, max_length=2, description="ISO-2, e.g. LT")
    postal_code: str = Field(..., min_length=1, max_length=16, description="Postal code without country prefix/dash")

    broker_contract_no: str | None = Field(default=None, max_length=100)
    broker_contract_date: str | None = Field(default=None, max_length=10)  # "YYYY-MM-DD"

    @field_validator("country_code")
    @classmethod
    def validate_country_code(cls, v: str) -> str:
        cc = (v or "").strip().upper()
        if not cc or len(cc) != 2 or not cc.isalpha():
            raise ValueError("country_code must be 2 letters (ISO-2), e.g. LT")
        return cc

    @field_validator("postal_code")
    @classmethod
    def validate_postal_code(cls, v: str) -> str:
        pc = (v or "").strip()
        if not pc:
            raise ValueError("postal_code is required")
        # MVP: LT requirement (5 digits). If later needed, extend by country rules.
        if not pc.isdigit() or len(pc) != 5:
            raise ValueError("postal_code must be 5 digits (LT format), e.g. 13249")
        return pc


class ClientUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=255)
    company_code: str | None = Field(default=None, max_length=50)
    vat_code: str | None = Field(default=None, max_length=50)
    eori_code: str | None = Field(default=None, max_length=50)
    address: str | None = Field(default=None, max_length=255)
    city: str | None = Field(default=None, max_length=128)

    # NEW (optional in PATCH, but validated if provided)
    country_code: str | None = Field(default=None, min_length=2, max_length=2)
    postal_code: str | None = Field(default=None, min_length=1, max_length=16)

    broker_contract_no: str | None = Field(default=None, max_length=100)
    broker_contract_date: str | None = Field(default=None, max_length=10)  # "YYYY-MM-DD"

    @field_validator("country_code")
    @classmethod
    def validate_country_code(cls, v: str | None) -> str | None:
        cc = _norm_country(v)
        if cc is None:
            return None
        if len(cc) != 2 or not cc.isalpha():
            raise ValueError("country_code must be 2 letters (ISO-2), e.g. LT")
        return cc

    @field_validator("postal_code")
    @classmethod
    def validate_postal_code(cls, v: str | None) -> str | None:
        pc = _norm_postal(v)
        if pc is None:
            return None
        if not pc.isdigit() or len(pc) != 5:
            raise ValueError("postal_code must be 5 digits (LT format), e.g. 13249")
        return pc


class AdminCreateClientUser(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)
    is_active: bool = True
    # role is fixed to "client" for this endpoint (MVP)
