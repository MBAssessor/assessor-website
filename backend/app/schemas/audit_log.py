from datetime import datetime

from pydantic import BaseModel, ConfigDict

class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ts_utc: datetime
    client_id: int | None
    user_id: int | None
    event_type: str
    ip: str | None
    user_agent: str | None
    meta_json: str | None
