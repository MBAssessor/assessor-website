import re

from app.domain.extractors.base import ExtractResult, Extractor, _clean_value

_PACKAGE_COUNT_RE = re.compile(r"\b(?:packages?|colli)\b[^\d]{0,20}(\d+)\b", re.IGNORECASE)
_GROSS_WEIGHT_RE = re.compile(r"\b(?:gross\s*weight|g\.?w\.?)\b[^\d]{0,20}(\d+(?:[.,]\d+)?)\s*(kg|kgs)?", re.IGNORECASE)
_NET_WEIGHT_RE = re.compile(r"\b(?:net\s*weight|n\.?w\.?)\b[^\d]{0,20}(\d+(?:[.,]\d+)?)\s*(kg|kgs)?", re.IGNORECASE)
_DIMENSIONS_RE = re.compile(r"\b(\d+(?:[.,]\d+)?)\s*[xX]\s*(\d+(?:[.,]\d+)?)\s*[xX]\s*(\d+(?:[.,]\d+)?)\s*(cm|mm|m)?\b")
_TOTAL_QTY_RE = re.compile(r"\b(?:total\s*(?:qty|quantity)|qty)\b[^\d]{0,20}(\d+(?:[.,]\d+)?)\b", re.IGNORECASE)


class PackingExtractor(Extractor):
    def extract(self, text: str) -> ExtractResult:
        payload = text or ""
        warnings: list[str] = []

        package_count = self._match_group(payload, _PACKAGE_COUNT_RE, 1)
        gross_weight = self._match_group(payload, _GROSS_WEIGHT_RE, 1)
        net_weight = self._match_group(payload, _NET_WEIGHT_RE, 1)
        dimensions = self._match_dimensions(payload)
        total_qty = self._match_group(payload, _TOTAL_QTY_RE, 1)

        fields = {
            "package_count": package_count,
            "gross_weight": gross_weight,
            "net_weight": net_weight,
            "dimensions": dimensions,
            "total_qty": total_qty,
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

    @staticmethod
    def _match_dimensions(text: str) -> str | None:
        match = _DIMENSIONS_RE.search(text)
        if not match:
            return None
        unit = match.group(4) or ""
        value = f"{match.group(1)}x{match.group(2)}x{match.group(3)}{unit}"
        return _clean_value(value)
