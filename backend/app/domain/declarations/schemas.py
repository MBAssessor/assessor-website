from __future__ import annotations

from pydantic import BaseModel


class InvoiceSummary(BaseModel):
    invoice_number: str | None = None
    invoice_date: str | None = None
    total_amount: float | None = None
    currency: str | None = None
    incoterm: str | None = None


class PackingSummary(BaseModel):
    net_weight: float | None = None
    gross_weight: float | None = None
    package_count: int | None = None


class TransportSummary(BaseModel):
    cmr_number: str | None = None
    awb_number: str | None = None
    n760_number: str | None = None


class CertificatesSummary(BaseModel):
    eur1_number: str | None = None
    chedpp_number: str | None = None
    veterinary_cert_number: str | None = None
    phytosanitary_cert_number: str | None = None
    eu001_number: str | None = None
    x061_number: str | None = None
    arrival_decl_number: str | None = None


class DeclarationDataset(BaseModel):
    draft_id: int
    client_id: int | None = None
    invoice: InvoiceSummary
    packing: PackingSummary
    transport: TransportSummary
    certificates: CertificatesSummary
    warnings: list[str] = []
    missing: list[str] = []
