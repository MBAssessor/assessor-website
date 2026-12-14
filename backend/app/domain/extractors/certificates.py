import re

from app.domain.documents.doc_codes import DocCode
from app.domain.extractors.base import ExtractResult, Extractor, _clean_value

_DATE_RE = re.compile(r"\b(\d{4}[-/.]\d{2}[-/.]\d{2}|\d{2}[-/.]\d{2}[-/.]\d{4})\b")

_DOC_NUMBER_PATTERNS: dict[DocCode, list[re.Pattern[str]]] = {
    DocCode.EUR1: [
        re.compile(r"\bEUR\.?\s*1\b.{0,80}?\b(?:No|Nr|Number)\.?\s*[:#-]?\s*([A-Z0-9][A-Z0-9\-\/]{3,})", re.IGNORECASE),
        re.compile(r"\b(?:No|Nr|Number)\.?\s*[:#-]?\s*([A-Z0-9][A-Z0-9\-\/]{3,})", re.IGNORECASE),
    ],
    DocCode.CHEDPP: [
        re.compile(r"\bCHED(?:-|\s*)PP\b.{0,100}?\b(?:Ref|Reference|No|Nr)\.?\s*[:#-]?\s*([A-Z0-9][A-Z0-9\-\/]{4,})", re.IGNORECASE),
    ],
    DocCode.X061: [
        re.compile(r"\bX061\b.{0,80}?\b(?:No|Nr|Number)\.?\s*[:#-]?\s*([A-Z0-9][A-Z0-9\-\/]{3,})", re.IGNORECASE),
    ],
    DocCode.EU001: [
        re.compile(r"\bEU001\b.{0,80}?\b(?:No|Nr|Number)\.?\s*[:#-]?\s*([A-Z0-9][A-Z0-9\-\/]{3,})", re.IGNORECASE),
    ],
    DocCode.PHYTOSANITARY_CERT: [
        re.compile(r"\b(?:phytosanitary|phyto)\b.{0,100}?\b(?:certificate|cert)\b.{0,60}?\b(?:No|Nr|Number)\.?\s*[:#-]?\s*([A-Z0-9][A-Z0-9\-\/]{3,})", re.IGNORECASE),
        re.compile(r"\b(?:certificate|cert)\b.{0,40}?\b(?:No|Nr|Number)\.?\s*[:#-]?\s*([A-Z0-9][A-Z0-9\-\/]{3,})", re.IGNORECASE),
    ],
    DocCode.VETERINARY_CERT: [
        re.compile(r"\b(?:veterinary|vet)\b.{0,100}?\b(?:certificate|cert)\b.{0,60}?\b(?:No|Nr|Number)\.?\s*[:#-]?\s*([A-Z0-9][A-Z0-9\-\/]{3,})", re.IGNORECASE),
        re.compile(r"\b(?:certificate|cert)\b.{0,40}?\b(?:No|Nr|Number)\.?\s*[:#-]?\s*([A-Z0-9][A-Z0-9\-\/]{3,})", re.IGNORECASE),
    ],
    DocCode.ARRIVAL_DECL: [
        re.compile(r"\barrival\s*decl(?:aration)?\b.{0,80}?\b(?:No|Nr|Number)\.?\s*[:#-]?\s*([A-Z0-9][A-Z0-9\-\/]{3,})", re.IGNORECASE),
    ],
    DocCode.SHIPPER_LETTER: [
        re.compile(r"\bshipper\s*letter\b.{0,80}?\b(?:No|Nr|Number)\.?\s*[:#-]?\s*([A-Z0-9][A-Z0-9\-\/]{3,})", re.IGNORECASE),
    ],
    DocCode.WEIGHING_ACT: [
        re.compile(r"\bweigh(?:ing)?\s*act\b.{0,80}?\b(?:No|Nr|Number)\.?\s*[:#-]?\s*([A-Z0-9][A-Z0-9\-\/]{3,})", re.IGNORECASE),
    ],
    DocCode.CARGO_ACCEPTANCE_ACT: [
        re.compile(r"\bcargo\s*acceptance\s*act\b.{0,80}?\b(?:No|Nr|Number)\.?\s*[:#-]?\s*([A-Z0-9][A-Z0-9\-\/]{3,})", re.IGNORECASE),
    ],
}


class CertificateExtractor(Extractor):
    def __init__(self, doc_code: DocCode):
        self._doc_code = doc_code

    def extract(self, text: str) -> ExtractResult:
        payload = text or ""
        warnings: list[str] = []

        candidates = self._extract_number_candidates(payload)
        document_number: str | None = None
        if len(candidates) == 1:
            document_number = candidates[0]
        elif len(candidates) > 1:
            warnings.append("multiple_candidates:document_number")
        else:
            warnings.append("missing:document_number")

        issue_date = self._extract_issue_date(payload, warnings)
        if issue_date is None:
            warnings.append("missing:issue_date")

        return ExtractResult(
            fields={
                "document_number": document_number,
                "issue_date": issue_date,
            },
            warnings=warnings,
        )

    def _extract_number_candidates(self, text: str) -> list[str]:
        patterns = _DOC_NUMBER_PATTERNS.get(self._doc_code, [])
        found: list[str] = []
        for pattern in patterns:
            for match in pattern.finditer(text):
                candidate = _clean_value(match.group(1))
                if candidate and candidate not in found:
                    found.append(candidate)
        return found

    @staticmethod
    def _extract_issue_date(text: str, warnings: list[str]) -> str | None:
        matches = [m.group(1) for m in _DATE_RE.finditer(text)]
        unique = []
        for item in matches:
            cleaned = _clean_value(item)
            if cleaned and cleaned not in unique:
                unique.append(cleaned)
        if len(unique) == 1:
            return unique[0]
        if len(unique) > 1:
            warnings.append("multiple_candidates:issue_date")
        return None
