import re

from app.domain.extractors.base import ExtractResult, Extractor, _clean_value

_CMR_NO_RE = re.compile(r"\bcmr\b[^\w]{0,10}(?:no\.?|number)?[\s#:.-]*([A-Z0-9\-\/]+)", re.IGNORECASE)
_AWB_NO_RE = re.compile(r"\b(?:awb|air\s*waybill)\b[^\w]{0,10}(?:no\.?|number)?[\s#:.-]*([0-9\-]+)", re.IGNORECASE)
_N760_NO_RE = re.compile(r"\bn760\b[^\w]{0,10}(?:no\.?|number)?[\s#:.-]*([A-Z0-9\-\/]+)", re.IGNORECASE)
_SHIPPER_RE = re.compile(r"\bshipper\b\s*[:\-]\s*(.+)", re.IGNORECASE)
_CONSIGNEE_RE = re.compile(r"\bconsignee\b\s*[:\-]\s*(.+)", re.IGNORECASE)


class TransportExtractor(Extractor):
    def extract(self, text: str) -> ExtractResult:
        payload = text or ""
        warnings: list[str] = []

        transport_doc_number = (
            self._match_group(payload, _CMR_NO_RE, 1)
            or self._match_group(payload, _AWB_NO_RE, 1)
            or self._match_group(payload, _N760_NO_RE, 1)
        )
        shipper = self._match_group(payload, _SHIPPER_RE, 1)
        consignee = self._match_group(payload, _CONSIGNEE_RE, 1)

        fields = {
            "transport_doc_number": transport_doc_number,
            "shipper": shipper,
            "consignee": consignee,
        }

        for key, value in fields.items():
            if value is None:
                warnings.append(f"missing:{key}")

        return ExtractResult(fields=fields, warnings=warnings)

    @staticmethod
    def _match_group(text: str, pattern: re.Pattern[str], group: int) -> str | None:
        match = pattern.search(text)
        if not match:
            return None
        return _clean_value(match.group(group))
