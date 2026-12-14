"""Literal carrier details only; format validation is not EORI verification."""
import re

CARRIER_FIELDS = frozenset({'carrier_name', 'carrier_address', 'carrier_eori'})
_EORI = re.compile(r'[A-Z]{2}[A-Z0-9]{1,15}')
_UNSAFE = re.compile(r'(?:https?://|www\.|\b(?:javascript|file|data):|<[^>]*>)', re.I)


def normalize_carrier_field(field, value):
    if field not in CARRIER_FIELDS or type(value) is not str:
        raise ValueError('carrier_field_invalid')
    if (not value or value != value.strip() or len(value) > 300
            or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in value)
            or _UNSAFE.search(value)):
        raise ValueError('carrier_value_invalid')
    try:
        value.encode('utf-8', errors='strict')
    except UnicodeError as exc:
        raise ValueError('carrier_value_invalid') from exc
    if field == 'carrier_eori' and _EORI.fullmatch(value) is None:
        # Do not uppercase, prefix a TIN, strip embedded spaces or repair OCR.
        raise ValueError('carrier_eori_format_requires_review')
    return value
