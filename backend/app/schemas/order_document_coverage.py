from datetime import datetime

from pydantic import BaseModel


class OrderDocumentCoverageCreate(BaseModel):
    covered_doc_types: list[str]


class OrderDocumentCoverageOut(BaseModel):
    id: int
    order_id: int
    client_id: int
    doc_id: int
    covered_doc_type: str
    created_by: int
    created_at: datetime

    model_config = {"from_attributes": True}
