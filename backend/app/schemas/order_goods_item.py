from __future__ import annotations

from pydantic import BaseModel


class OrderGoodsItemCreate(BaseModel):
    line_no: int
    description: str
    hs_code: str | None = None
    net_weight_kg: float | None = None
    gross_weight_kg: float | None = None
    origin_country_code: str | None = None


class OrderGoodsItemOut(BaseModel):
    id: int
    order_id: int
    line_no: int
    description: str
    hs_code: str | None = None
    net_weight_kg: float | None = None
    gross_weight_kg: float | None = None
    origin_country_code: str | None = None
    created_at: str

    class Config:
        from_attributes = True
