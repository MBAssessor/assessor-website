from datetime import datetime

from pydantic import BaseModel


class BillingEventOut(BaseModel):
    id: int
    client_id: int
    order_id: int
    service_code: str
    service_name: str
    qty: float
    unit_price: float | None
    amount: float | None
    vat_rate: float
    created_by_user_id: int | None
    created_at: datetime

    class Config:
        from_attributes = True


class AccountingExportRequest(BaseModel):
    # ISO date strings: "2026-01-01"
    period_from: str
    period_to: str
