from datetime import datetime

from pydantic import BaseModel, ConfigDict

class ProjectCreate(BaseModel):
    title: str
    description: str | None = None
    status: str

class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    client_id: int
    title: str
    description: str | None
    status: str
    created_at: datetime
    created_by: int
