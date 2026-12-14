import re

from app.domain.extractors.base import ExtractResult, Extractor, _clean_value

_AMOUNT_RE = re.compile(
    r"\b(?:amount|paid|payment\s+amount)\b[^\d]{0,20}(\d{1,3}(?:[ ,]\d{3})*(?:[.,]\d{2})?)",
    re.IGNORECASE,
)
_CURRENCY_RE = re.compile(r"\b(EUR|USD|GBP|PLN|SEK|NOK|DKK|CHF|JPY)\b", re.IGNORECASE)
_PAYMENT_DATE_RE = re.compile(r"\b(?:payment\s+date|value\s+date|date)\b[^\d]{0,20}(\d{4}[-/.]\d{2}[-/.]\d{2}|\d{2}[-/.]\d{2}[-/.]\d{4})", re.IGNORECASE)
_PAYER_RE = re.compile(r"\b(?:payer|ordering\s+customer|debtor)\b\s*[:\-]\s*(.+)", re.IGNORECASE)
_PAYEE_RE = re.compile(r"\b(?:payee|beneficiary|creditor)\b\s*[:\-]\s*(.+)", re.IGNORECASE)


class PaymentProofExtractor(Extractor):
    def extract(self, text: str) -> ExtractResult:
        payload = text or ""
        warnings: list[str] = []

        amount = self._match_group(payload, _AMOUNT_RE, 1)
        currency = self._upper(self._match_group(payload, _CURRENCY_RE, 1))
        payment_date = self._match_group(payload, _PAYMENT_DATE_RE, 1)
        payer = self._match_group(payload, _PAYER_RE, 1)
        payee = self._match_group(payload, _PAYEE_RE, 1)

        fields = {
            "amount": amount,
            "currency": currency,
            "payment_date": payment_date,
            "payer": payer,
            "payee": payee,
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
    def _upper(value: str | None) -> str | None:
        return value.upper() if value else None
