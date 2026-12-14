from datetime import datetime

from pydantic import BaseModel, Field


class InboundMessageOut(BaseModel):
    id: int
    provider: str
    provider_message_id: str
    from_email: str
    subject: str | None
    received_at: datetime | None
    client_id: int | None
    order_id: int | None
    status: str
    error_text: str | None
    raw_storage_path: str | None
    created_at: datetime
    suggested_contact: dict | None = None
    body_preview: str | None = None
    attachments_count: int | None = None
    has_suggested_contact: bool | None = None
    suggested_order: dict | None = None
    has_suggested_order: bool | None = None
    client_name: str | None = None
    draft_id: int | None = None

    model_config = {"from_attributes": True}


class InboundMessageAttachmentOut(BaseModel):
    id: int
    inbound_message_id: int
    filename: str
    content_type: str | None
    size: int
    sha256: str
    storage_path: str
    linked_document_id: int | None
    attached_order_id: int | None = None
    attached_at: datetime | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class InboundMessageDetailOut(BaseModel):
    message: InboundMessageOut
    attachments: list[InboundMessageAttachmentOut]
    body_text: str | None = None


class InboundMessageAssignIn(BaseModel):
    client_id: int | None = None
    order_id: int | None = None
    create_new_order: bool = Field(default=False)


class InboundAssignOrderRequest(BaseModel):
    order_id: int = Field(gt=0)


class InboundMessageStatusUpdateIn(BaseModel):
    status: str = Field(min_length=1, max_length=32)
