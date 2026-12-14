from dataclasses import dataclass
import re

from app.domain.documents.doc_codes import DocCode


@dataclass(frozen=True)
class ClassificationResult:
    doc_code: DocCode
    rule: str
    score: int


_FILENAME_RULES: list[tuple[re.Pattern[str], DocCode, str]] = [
    (re.compile(r"\bpro[\s._-]*forma\b", re.IGNORECASE), DocCode.PROFORMA, "filename:proforma"),
    (re.compile(r"\binvoice\b|\binv\b", re.IGNORECASE), DocCode.INV, "filename:invoice"),
    (re.compile(r"\bpacking[\s._-]*list\b|\bpacking\b", re.IGNORECASE), DocCode.PACKING, "filename:packing"),
    (re.compile(r"\bcmr\b", re.IGNORECASE), DocCode.CMR, "filename:cmr"),
    (re.compile(r"\bawb\b|\bair[\s._-]*waybill\b", re.IGNORECASE), DocCode.AWB, "filename:awb"),
    (re.compile(r"\bn760\b", re.IGNORECASE), DocCode.N760, "filename:n760"),
    (re.compile(r"\beur[\s._-]*1\b", re.IGNORECASE), DocCode.EUR1, "filename:eur1"),
    (re.compile(r"\barrival[\s._-]*decl(aration)?\b", re.IGNORECASE), DocCode.ARRIVAL_DECL, "filename:arrival_decl"),
    (re.compile(r"\beu[\s._-]*001\b", re.IGNORECASE), DocCode.EU001, "filename:eu001"),
    (re.compile(r"\bx[\s._-]*061\b", re.IGNORECASE), DocCode.X061, "filename:x061"),
    (
        re.compile(r"\bphyto(sanitary)?[\s._-]*(cert|certificate)\b", re.IGNORECASE),
        DocCode.PHYTOSANITARY_CERT,
        "filename:phytosanitary",
    ),
    (
        re.compile(r"\bveterinary[\s._-]*(cert|certificate)\b|\bvet[\s._-]*cert\b", re.IGNORECASE),
        DocCode.VETERINARY_CERT,
        "filename:veterinary",
    ),
    (re.compile(r"\bched[\s._-]*pp\b", re.IGNORECASE), DocCode.CHEDPP, "filename:chedpp"),
    (re.compile(r"\bshipper[\s._-]*letter\b", re.IGNORECASE), DocCode.SHIPPER_LETTER, "filename:shipper_letter"),
    (re.compile(r"\bweigh(ing)?[\s._-]*act\b", re.IGNORECASE), DocCode.WEIGHING_ACT, "filename:weighing_act"),
    (
        re.compile(r"\bcargo[\s._-]*acceptance[\s._-]*act\b", re.IGNORECASE),
        DocCode.CARGO_ACCEPTANCE_ACT,
        "filename:cargo_acceptance_act",
    ),
    (
        re.compile(r"\bpayment[\s._-]*(proof|confirmation|receipt)\b|\bswift\b", re.IGNORECASE),
        DocCode.PAYMENT_PROOF,
        "filename:payment_proof",
    ),
]

_TEXT_KEYWORD_RULES: list[tuple[str, DocCode, str]] = [
    ("pro forma invoice", DocCode.PROFORMA, "text:keyword:proforma_invoice"),
    ("commercial invoice", DocCode.INV, "text:keyword:commercial_invoice"),
    ("invoice", DocCode.INV, "text:keyword:invoice"),
    ("packing list", DocCode.PACKING, "text:keyword:packing_list"),
    ("consignment note", DocCode.CMR, "text:keyword:consignment_note"),
    ("air waybill", DocCode.AWB, "text:keyword:air_waybill"),
    ("phytosanitary certificate", DocCode.PHYTOSANITARY_CERT, "text:keyword:phytosanitary"),
    ("veterinary certificate", DocCode.VETERINARY_CERT, "text:keyword:veterinary"),
    ("shipper letter", DocCode.SHIPPER_LETTER, "text:keyword:shipper_letter"),
    ("cargo acceptance", DocCode.CARGO_ACCEPTANCE_ACT, "text:keyword:cargo_acceptance"),
    ("payment confirmation", DocCode.PAYMENT_PROOF, "text:keyword:payment_confirmation"),
]

_TEXT_REGEX_RULES: list[tuple[re.Pattern[str], DocCode, str]] = [
    (re.compile(r"\beur[\s-]*1\b", re.IGNORECASE), DocCode.EUR1, "text:regex:eur1"),
    (re.compile(r"\bched[\s-]*pp\b", re.IGNORECASE), DocCode.CHEDPP, "text:regex:chedpp"),
    (re.compile(r"\bn760\b", re.IGNORECASE), DocCode.N760, "text:regex:n760"),
    (re.compile(r"\beu[\s-]*001\b", re.IGNORECASE), DocCode.EU001, "text:regex:eu001"),
    (re.compile(r"\bx[\s-]*061\b", re.IGNORECASE), DocCode.X061, "text:regex:x061"),
]


def classify(filename: str | None, extracted_text: str | None) -> ClassificationResult:
    name = (filename or "").strip()
    text = (extracted_text or "").strip()

    if name:
        for pattern, code, rule in _FILENAME_RULES:
            if pattern.search(name):
                return ClassificationResult(doc_code=code, rule=rule, score=100)

    lowered = text.lower()
    if lowered:
        for keyword, code, rule in _TEXT_KEYWORD_RULES:
            if keyword in lowered:
                return ClassificationResult(doc_code=code, rule=rule, score=80)

        for pattern, code, rule in _TEXT_REGEX_RULES:
            if pattern.search(text):
                return ClassificationResult(doc_code=code, rule=rule, score=70)

    return ClassificationResult(doc_code=DocCode.OTHER, rule="fallback:other", score=0)
