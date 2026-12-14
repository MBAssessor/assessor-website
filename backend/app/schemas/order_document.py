from datetime import datetime
from pydantic import BaseModel

DOC_TYPES = {
    "invoice",
    "packing_list",
    "cmr",
    "photo",
    "customs_request",
    "customs_reply",
    "ex1",
    "decision",
    "other",
}


class OrderDocumentOut(BaseModel):
    id: int
    order_id: int
    client_id: int
    doc_type: str
    doc_type_code: str | None = None
    filename_original: str
    mime: str
    size: int
    sha256: str
    uploaded_at: datetime
    uploaded_by: int

    model_config = {"from_attributes": True}
