from datetime import datetime

from pydantic import BaseModel


class ImapMailboxOut(BaseModel):
    id: int
    host: str
    port: int
    username: str
    mailbox: str
    is_enabled: bool
    last_uid: int | None
    last_sync_at: datetime | None
    created_at: datetime

    model_config = {"from_attributes": True}


class ImapMailboxPatch(BaseModel):
    is_enabled: bool | None = None
