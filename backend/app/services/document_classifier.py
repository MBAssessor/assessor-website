from __future__ import annotations


def classify_document_type(
    filename: str,
    subject: str | None = None,
    content_type: str | None = None,
) -> str | None:
    """
    Deterministic MVP classifier (no OCR/AI):
    - primary signal: filename
    - secondary signal: subject
    - optional mime hint
    """
    source = " ".join(
        [
            (filename or "").strip().lower(),
            (subject or "").strip().lower(),
            (content_type or "").strip().lower(),
        ]
    )
    if not source:
        return None

    if any(token in source for token in (" invoice", "invoice", " inv", "sask", "sąsk", "sf", "fakt")):
        return "INV"
    if any(token in source for token in ("packing list", "packinglist", " packing", " pl", " pak", " paking")):
        return "PL"
    if "cmr" in source:
        return "CMR"
    if any(token in source for token in ("awb", "airwaybill", "air waybill")):
        return "AWB"
    if any(token in source for token in ("cert", "certificate", "sert")):
        return "CERT"

    return None
