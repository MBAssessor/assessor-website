"""Decode MIME attachment names once, before the document storage boundary."""
import base64
import re
import unicodedata
from email.header import decode_header

from app.services.document_pipeline import safe_filename

_WORD = re.compile(r"=\?([^?\s]+)\?([bBqQ])\?([^?\r\n]*)\?=")
_WORDS = re.compile(r"(?:=\?[^?\s]+\?[bBqQ]\?[^?\r\n]*\?=)(?:[ \t]*(?:\r\n[ \t]+)?=\?[^?\s]+\?[bBqQ]\?[^?\r\n]*\?=)*")


def attachment_filename(part):
    """Keep RFC2231 names; accept RFC2047 folds only between encoded words.

    Never repair path names or decoded controls, and never alter the raw EML.
    A decoding error blocks ingestion before any prepared receipt is written.
    """
    raw = part.get_filename()
    if not isinstance(raw, str) or not raw or len(raw) > 8192:
        raise ValueError("invalid_filename")
    if ("\r" in raw or "\n" in raw) and not _WORDS.fullmatch(raw):
        raise ValueError("invalid_filename")
    try:
        # decode_header is deliberately permissive about bad transfer encodings;
        # validate encoded words first so malformed names cannot be repaired.
        for word in _WORD.finditer(raw):
            encoded = word.group(3)
            if word.group(2).lower() == "b":
                base64.b64decode(encoded, validate=True)
            elif re.search(r"=(?![0-9a-fA-F]{2})", encoded):
                raise ValueError("invalid_filename")
        decoded = "".join(value.decode(charset or "ascii", errors="strict")
                          if isinstance(value, bytes) else value
                          for value, charset in decode_header(raw))
    except (ValueError, LookupError, UnicodeError):
        raise ValueError("invalid_filename") from None
    if ("=?" in decoded or any(c in decoded for c in ("/", "\\", ":"))
            or any(unicodedata.category(c) == "Cc" for c in decoded)):
        raise ValueError("invalid_filename")
    # Validate without rewriting ordinary manifest/source names. Storage and
    # outbox retain their existing safe_filename normalization independently.
    safe_filename(decoded)
    return decoded
