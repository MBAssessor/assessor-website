"""Bounded, read-only source candidates for staff review.

This module parses only labelled email lines and existing extraction metadata. It
does not promote a candidate to core data or decide which conflicting source wins.
Document locations are the extraction's existing locations, not field-level spans.
"""

from __future__ import annotations

import re
from collections import defaultdict
from app.domain.extractors.invoice import extract_pdf_invoice
from app.domain.preparation.carrier_fields import CARRIER_FIELDS, normalize_carrier_field

MAX_BODY_CHARS = 32_000
MAX_BODY_LINES = 512
MAX_LINE_CHARS = 500
MAX_DOCUMENTS = 64
MAX_CANDIDATES = 256
MAX_LOCATIONS = 20
MAX_VALUE_CHARS = 300
MAX_REQUIREMENTS = 64

DOCUMENT_FIELDS = frozenset({
    "invoice_number", "proforma_number", "date", "currency", "total_amount",
    "incoterm", "seller", "buyer", "package_count", "gross_weight",
    "net_weight", "dimensions", "total_qty", "transport_doc_number",
    "shipper", "consignee",
})
EMAIL_FIELDS = frozenset({
    "vehicle", "incoterm", "incoterm_place", "temperature",
    "delivery_address", "permit_reference",
})
DOCUMENT_FIELDS = DOCUMENT_FIELDS | CARRIER_FIELDS
EMAIL_FIELDS = EMAIL_FIELDS | CARRIER_FIELDS
KNOWN_FIELDS = DOCUMENT_FIELDS | EMAIL_FIELDS

_LABELS = (
    ("carrier_name", re.compile(r"(?:carrier(?:\s+name)?|carrier_name|vežėjas|vezejas|vežėjo\s+pavadinimas|vezejo\s+pavadinimas)", re.I)),
    ("carrier_address", re.compile(r"(?:carrier\s+address|carrier_address|vežėjo\s+adresas|vezejo\s+adresas)", re.I)),
    ("carrier_eori", re.compile(r"(?:carrier\s+EORI(?:\s+(?:number|code))?|carrier_eori|vežėjo\s+EORI(?:\s+(?:kodas|numeris))?|vezejo\s+EORI(?:\s+(?:kodas|numeris))?)", re.I)),
    ("vehicle", re.compile(r"(?:vehicle(?:\s+(?:registration|plate|number))?|truck(?:\s+(?:registration|plate|number))?|vilkikas|transporto\s+priemon(?:ė|es)(?:\s+(?:nr\.?|numeris))?|automobilio\s+(?:valstybinis\s+)?numeris|auto\s+nr\.?|valst\.?\s*nr\.?)", re.I)),
    ("incoterm", re.compile(r"(?:incoterms?(?:\s+place)?|delivery\s+terms?|pristatymo\s+sąlygos|pristatymo\s+sal\w+gos)", re.I)),
    ("temperature", re.compile(r"(?:temperature|temperatūra|temperatura|temp\.?)", re.I)),
    ("delivery_address", re.compile(r"(?:delivery\s+address|delivery\s+location|pristatymo\s+adresas|pristatymo\s+vieta|iškrovimo\s+adresas)", re.I)),
    ("permit_reference", re.compile(r"(?:permit(?:\s+(?:reference|number|no\.?))?|leidim(?:o|as)(?:\s+(?:nr\.?|numeris|nuoroda))?)", re.I)),
)
_EMAIL_LINE = re.compile(r"^\s*(?:[-*]\s*)?(?P<label>[^:]{2,80})\s*:\s*(?P<value>.*?)\s*$")
_CMR_TEMPERATURE_LINE = re.compile(r"^CMR\s+13\s+(?:garfoj|grafoj)\s*:\s*Temp\.\s*regim\s*:\s*(?P<value>.*?)\s*$", re.I)
_QUOTE_BOUNDARY = re.compile(r"^(?:on .{3,120} wrote:|from:|sent:|original message|forwarded message|persiųstas laiškas|nuo:|išsiųsta:)", re.I)
_INCOTERM = re.compile(r"^([A-Za-z]{3})(?:\s*[-,;]\s*|\s+)(.{1,250})$|^([A-Za-z]{3})$")
_TEMPERATURE = re.compile(r"^[+\-−]?\d{1,3}(?:[.,]\d)?\s*(?:°\s*|st\.\s*)?[cC](?:\s*(?:to|iki|[-–])\s*[+\-−]?\d{1,3}(?:[.,]\d)?\s*(?:°\s*|st\.\s*)?[cC])?$")
_UNSAFE_VALUE = re.compile(r"(?:https?://|www\.|\b(?:javascript|file|data):|<[^>]*>|\r|\n)", re.I)
_LOCATION_KEYS = frozenset({"page", "line", "part", "paragraph", "table_row", "sheet", "row", "image", "method"})


def _value(raw: object) -> str | int | float | bool | None:
    if raw is None or isinstance(raw, (dict, list, tuple, set)):
        return None
    if isinstance(raw, str):
        clean = " ".join(raw.split())
        return clean if clean and len(clean) <= MAX_VALUE_CHARS else None
    if isinstance(raw, (int, float, bool)):
        return raw
    return None


def _locations(source: object) -> list[dict]:
    if not isinstance(source, dict) or not isinstance(source.get("locations"), list):
        return []
    answer = []
    for location in source["locations"][:MAX_LOCATIONS]:
        if isinstance(location, dict):
            item = {key: value for key, value in location.items()
                    if key in _LOCATION_KEYS and isinstance(value, (str, int))
                    and not isinstance(value, bool) and len(str(value)) <= 100}
            if item:
                answer.append(item)
    return answer


def _email_candidates(body_text: str | None) -> list[dict]:
    if not isinstance(body_text, str):
        return []
    answer: list[dict] = []
    quoted_thread = False
    lines = body_text[:MAX_BODY_CHARS].splitlines()[:MAX_BODY_LINES]
    for number, original in enumerate(lines, 1):
        if len(original) > MAX_LINE_CHARS:
            continue
        line = original.strip()
        if _QUOTE_BOUNDARY.match(line.strip("- >")):
            quoted_thread = True
            continue
        quote_prefix = line.startswith(">")
        line = line.lstrip("> ").strip()
        special = _CMR_TEMPERATURE_LINE.fullmatch(line)
        if special:
            raw = special.group("value").strip()
            if _TEMPERATURE.fullmatch(raw):
                answer.append({"field": "temperature", "value": raw,
                               "source": {"kind": "email_body", "line": number,
                                          "quoted": quoted_thread or quote_prefix}})
            continue
        match = _EMAIL_LINE.fullmatch(line)
        if not match:
            continue
        label = match.group("label").strip()
        raw = match.group("value").strip()
        if not raw or len(raw) > MAX_VALUE_CHARS or _UNSAFE_VALUE.search(raw):
            continue
        matched_business_label = False
        for field, pattern in _LABELS:
            if not pattern.fullmatch(label):
                continue
            matched_business_label = True
            source = {"kind": "email_body", "line": number,
                      "quoted": quoted_thread or quote_prefix}
            if field in CARRIER_FIELDS:
                try:
                    normalize_carrier_field(field, raw)
                except ValueError:
                    break
                if field == 'carrier_address':
                    next_line = lines[number].strip() if number < len(lines) else ''
                    continued = raw.endswith((',', ';')) or bool(next_line and lines[number][:1].isspace()
                        and not _EMAIL_LINE.fullmatch(next_line))
                    if continued:
                        source = dict(source, incomplete=True)
                answer.append({'field': field, 'value': raw, 'source': source})
            elif field == "incoterm":
                term = _INCOTERM.fullmatch(raw)
                if term:
                    answer.append({"field": "incoterm", "value": (term.group(1) or term.group(3)).upper(), "source": source})
                    if term.group(2):
                        answer.append({"field": "incoterm_place", "value": term.group(2).strip(), "source": source})
            elif field == "temperature":
                if _TEMPERATURE.fullmatch(raw):
                    answer.append({"field": field, "value": raw, "source": source})
            elif field == "delivery_address":
                next_line = lines[number].strip() if number < len(lines) else ""
                continued = raw.endswith((",", ";")) or bool(
                    next_line and lines[number][:1].isspace() and
                    not _EMAIL_LINE.fullmatch(next_line)
                )
                if continued:
                    source = dict(source, incomplete=True)
                answer.append({"field": field, "value": raw, "source": source})
            else:
                answer.append({"field": field, "value": raw, "source": source})
            break
        if not matched_business_label:
            # Reuse the existing conservative invoice adapter on this exact
            # physical line. Do not infer an invoice value from arbitrary prose.
            invoice = extract_pdf_invoice(line)
            for field, value in invoice.fields.items():
                if value is not None:
                    answer.append({"field": field, "value": value,
                                   "source": {"kind": "email_body", "line": number,
                                              "quoted": quoted_thread or quote_prefix}})
    return answer


def build_source_inventory(
    body_text: str | None,
    documents: list[dict],
    *,
    required_fields: list[str] | tuple[str, ...] = (),
) -> dict:
    """Return candidates, conflicts and unresolved requirements without side effects.

    Documents use ``id`` and ``extracted_fields`` (including ``_source``) from
    draft document snapshots. Requirements are caller-selected known field names;
    absent fields are not assumed to be required for every shipment. Quoted email
    values remain candidates but cannot by themselves satisfy a requirement.
    """
    if not isinstance(documents, list):
        documents = []
    candidates = _email_candidates(body_text)
    for doc in documents[:MAX_DOCUMENTS]:
        if not isinstance(doc, dict) or not isinstance(doc.get("extracted_fields"), dict):
            continue
        doc_id = doc.get("id")
        if not isinstance(doc_id, int) or isinstance(doc_id, bool) or doc_id < 1:
            continue
        fields = doc["extracted_fields"]
        extraction_source = fields.get("_source")
        source = {"kind": "document", "document_id": doc_id,
                  "locations": _locations(extraction_source),
                  "location_precision": "extraction"}
        if isinstance(extraction_source, dict):
            for key in ("ingest_id", "sha256", "method"):
                value = extraction_source.get(key)
                if isinstance(value, (str, int)) and not isinstance(value, bool) and len(str(value)) <= 100:
                    source[key] = value
        for field in sorted(DOCUMENT_FIELDS):
            if field not in fields:
                continue
            value = _value(fields[field])
            if value is not None:
                if field in CARRIER_FIELDS:
                    try:
                        normalize_carrier_field(field, value)
                    except ValueError:
                        continue
                candidates.append({"field": field, "value": value, "source": source.copy()})
    limited = len(candidates) > MAX_CANDIDATES
    candidates = candidates[:MAX_CANDIDATES]
    grouped: dict[str, list[dict]] = defaultdict(list)
    for candidate in candidates:
        grouped[candidate["field"]].append(candidate)
    conflicts = []
    for field in sorted(grouped):
        values = {str(item["value"]).casefold() for item in grouped[field]}
        if len(values) > 1:
            conflicts.append({"field": field, "candidates": grouped[field]})
    requirements = []
    chosen = sorted({field for field in required_fields[:MAX_REQUIREMENTS]
                     if isinstance(field, str) and field in KNOWN_FIELDS}) if isinstance(required_fields, (list, tuple)) else []
    for field in chosen:
        items = grouped.get(field, [])
        if not items:
            reason = "missing"
        elif any(conflict["field"] == field for conflict in conflicts):
            reason = "conflict"
        elif not any(not item["source"].get("incomplete") and
                     (item["source"]["kind"] == "document" or not item["source"]["quoted"])
                     for item in items):
            reason = "incomplete" if any(item["source"].get("incomplete") for item in items) else "quoted_only"
        else:
            continue
        requirements.append({"field": field, "reason": reason})
    limits = {
        "body_truncated": isinstance(body_text, str) and
        (len(body_text) > MAX_BODY_CHARS or len(body_text[:MAX_BODY_CHARS].splitlines()) > MAX_BODY_LINES),
        "documents_truncated": len(documents) > MAX_DOCUMENTS,
        "candidates_truncated": limited,
        "requirements_truncated": isinstance(required_fields, (list, tuple)) and len(required_fields) > MAX_REQUIREMENTS,
    }
    return {"candidates": candidates, "conflicts": conflicts,
            "unresolved_requirements": requirements, "limits": limits}
