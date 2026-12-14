from pydantic import BaseModel, ConfigDict, Field


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    client_id: int
    email: str
    is_active: bool
    role_name: str


class AdminResetPasswordIn(BaseModel):
    new_password: str = Field(..., min_length=1, max_length=128)
