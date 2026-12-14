import re
from datetime import date
from decimal import Decimal, InvalidOperation

from app.domain.extractors.base import ExtractResult, Extractor, _clean_value

_INVOICE_NO_RE = re.compile(r"\b(?:invoice|inv)[\s#:.-]*(no\.?|number)?[\s#:.-]*([A-Z0-9\-\/]+)", re.IGNORECASE)
_PROFORMA_NO_RE = re.compile(r"\bpro[\s-]*forma[\s#:.-]*(no\.?|number)?[\s#:.-]*([A-Z0-9\-\/]+)", re.IGNORECASE)
_DATE_RE = re.compile(r"\b(\d{4}[-/.]\d{2}[-/.]\d{2}|\d{2}[-/.]\d{2}[-/.]\d{4})\b")
_CURRENCY_RE = re.compile(r"\b(EUR|USD|GBP|PLN|SEK|NOK|DKK|CHF|JPY)\b", re.IGNORECASE)
_TOTAL_RE = re.compile(
    r"\b(?:total(?:\s+amount)?|amount\s+due|grand\s+total)\b[^\d]{0,20}(\d{1,3}(?:[ ,]\d{3})*(?:[.,]\d{2})?)",
    re.IGNORECASE,
)
_INCOTERM_RE = re.compile(r"\b(EXW|FCA|CPT|CIP|DAP|DPU|DDP|FAS|FOB|CFR|CIF)\b", re.IGNORECASE)
_SELLER_RE = re.compile(r"\b(?:seller|exporter|supplier)\b\s*[:\-]\s*(.+)", re.IGNORECASE)
_BUYER_RE = re.compile(r"\b(?:buyer|importer|consignee)\b\s*[:\-]\s*(.+)", re.IGNORECASE)


def extract_pdf_invoice(text: str) -> ExtractResult:
    """Conservative four-field PDF adapter; legacy text extractors stay intact.

    Only explicitly labelled values are evidence. Conflicting/invalid candidates
    clear that field; no arithmetic, locale guesses or instruction execution.
    """
    labels = {
        "invoice_number": r"(?:invoice\s*(?:no\.?|number|#)|sąskaitos\s*(?:nr\.?|numeris)|(?:PVM\s+)?sąskaita\s+faktūra\s*(?:nr\.?|numeris))",
        "date": r"(?:(?:invoice\s+)?date|sąskaitos\s+data|data)",
        "currency": r"(?:currency|valiuta)",
        "total_amount": r"(?:grand\s+total|total(?:\s+amount)?|amount\s+due|bendra\s+suma|iš\s+viso)",
    }
    candidates = {key: [] for key in labels}
    # Preserve explicit column boundaries; never guess values from prose or
    # collapse different columns into an invoice number/amount.
    segments = [segment.strip() for line in (text or "").splitlines()
                for segment in re.split(r"\t| {2,}|\s*\|\s*", line.strip())]
    for index, line in enumerate(segments):
        for key, label in labels.items():
            if re.fullmatch(rf"{label}\s*[:#]?", line, re.I):
                following = segments[index + 1] if index + 1 < len(segments) else ""
                # A label without a value is incomplete evidence, including if
                # another copy elsewhere contains a plausible value.
                if any(re.match(rf"^{other}(?:\s|[:#]|$)", following, re.I) for other in labels.values()):
                    following = ""
                candidates[key].append(following)
            else:
                match = re.fullmatch(rf"\s*{label}(?:\s*[:#]\s*|\s+)(.+?)\s*", line, re.I)
                if match:
                    candidates[key].append(match.group(1))
    warnings = []
    fields = {}
    # Currency on a total line is also explicit evidence, including unknown codes.
    for total in candidates["total_amount"]:
        candidates["currency"].extend(re.findall(r"\b[A-Za-z]{3}\b", total))
    for key, raw_values in candidates.items():
        values = set()
        invalid = False
        for raw in raw_values:
            try:
                values.add(_pdf_scalar(key, raw))
            except (ValueError, InvalidOperation):
                invalid = True
        if invalid:
            fields[key] = None
            warnings.append(f"invalid_or_ambiguous:{key}: Reikšmę reikia patikrinti dokumente.")
        elif len(values) > 1:
            fields[key] = None
            warnings.append(f"multiple_candidates:{key}: Dokumente rasta skirtingų reikšmių.")
        elif values:
            fields[key] = values.pop()
        else:
            fields[key] = None
            warnings.append(f"missing:{key}: Dokumente nerasta aiški reikšmė.")
    return ExtractResult(fields=fields, warnings=warnings)


def _pdf_scalar(key: str, raw: str) -> str:
    if key == "invoice_number":
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9/._-]{0,79}", raw):
            raise ValueError()
        return raw
    if key == "currency":
        if raw.upper() not in {"EUR", "USD", "GBP", "PLN", "SEK", "NOK", "DKK", "CHF", "JPY"}:
            raise ValueError()
        return raw.upper()
    if key == "date":
        parts = re.split(r"[-/.]", raw)
        if len(parts) != 3 or not all(p.isdigit() for p in parts):
            raise ValueError()
        if len(parts[0]) == 4 and len(parts[1]) == len(parts[2]) == 2:
            year, month, day = map(int, parts)
        elif len(parts[2]) == 4 and len(parts[0]) == len(parts[1]) == 2:
            day, month, year = map(int, parts)
            if day <= 12 and month <= 12 and day != month:
                raise ValueError()  # dd/mm vs mm/dd cannot be inferred
        else:
            raise ValueError()
        return date(year, month, day).isoformat()
    raw = re.sub(r"\b[A-Za-z]{3}\b", "", raw).strip().replace("\u00a0", " ")
    # Require cents, consistent grouping and full-token consumption (no truncation).
    if re.fullmatch(r"(?:\d+|\d{1,3}(?: \d{3})+|\d{1,3}(?:,\d{3})+)\.\d{2}", raw):
        normalized = raw.replace(" ", "").replace(",", "")
    elif re.fullmatch(r"(?:\d+|\d{1,3}(?: \d{3})+|\d{1,3}(?:\.\d{3})+),\d{2}", raw):
        normalized = raw.replace(" ", "").replace(".", "").replace(",", ".")
    else:
        raise ValueError()
    value = Decimal(normalized)
    if value <= 0 or value > Decimal("999999999999.99"):
        raise ValueError()
    return format(value, ".2f")


class InvoiceExtractor(Extractor):
    def extract(self, text: str) -> ExtractResult:
        payload = text or ""
        warnings: list[str] = []

        invoice_no = self._match_group(payload, _INVOICE_NO_RE, 2)
        proforma_no = self._match_group(payload, _PROFORMA_NO_RE, 2)
        doc_date = self._match_group(payload, _DATE_RE, 1)
        currency = self._upper(self._match_group(payload, _CURRENCY_RE, 1))
        total_amount = self._match_group(payload, _TOTAL_RE, 1)
        incoterm = self._upper(self._match_group(payload, _INCOTERM_RE, 1))
        seller = self._match_group(payload, _SELLER_RE, 1)
        buyer = self._match_group(payload, _BUYER_RE, 1)

        fields = {
            "invoice_number": invoice_no,
            "proforma_number": proforma_no,
            "date": doc_date,
            "currency": currency,
            "total_amount": total_amount,
            "incoterm": incoterm,
            "seller": seller,
            "buyer": buyer,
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
