import html
import os
import re
from email import message_from_bytes
from email.header import decode_header
from email.message import Message


_SCRIPT_STYLE_RE = re.compile(r"(?is)<(script|style)[^>]*>.*?</\\1>")
_TAG_RE = re.compile(r"(?is)<[^>]+>")


def decode_mime_header(value: str | None) -> str:
    if not value:
        return ""
    parts: list[str] = []
    for piece, charset in decode_header(value):
        if isinstance(piece, bytes):
            enc = charset or "utf-8"
            try:
                parts.append(piece.decode(enc, errors="replace"))
            except Exception:
                parts.append(piece.decode("utf-8", errors="replace"))
        else:
            parts.append(piece)
    return "".join(parts)


def _decode_part_payload(part: Message) -> str:
    payload = part.get_payload(decode=True) or b""
    charset = part.get_content_charset() or "utf-8"
    try:
        return payload.decode(charset, errors="replace")
    except Exception:
        return payload.decode("utf-8", errors="replace")


def _html_to_text(value: str) -> str:
    no_scripts = _SCRIPT_STYLE_RE.sub("", value)
    no_tags = _TAG_RE.sub(" ", no_scripts)
    unescaped = html.unescape(no_tags)
    collapsed = re.sub(r"[ \t]+\n", "\n", unescaped)
    collapsed = re.sub(r"\n{3,}", "\n\n", collapsed)
    return collapsed.strip()


def _normalize_whitespace(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip())


def build_body_preview(value: str, max_len: int = 160) -> str:
    normalized = _normalize_whitespace(value)
    if not normalized:
        return ""
    if len(normalized) <= max_len:
        return normalized
    return normalized[:max_len].rstrip() + "…"


def extract_email_body_text_from_eml(eml_path: str) -> str:
    if not eml_path or not os.path.exists(eml_path):
        return ""

    with open(eml_path, "rb") as f:
        msg = message_from_bytes(f.read())

    text_plain = None
    text_html = None

    if msg.is_multipart():
        for part in msg.walk():
            if part.is_multipart():
                continue
            content_type = (part.get_content_type() or "").lower()
            if content_type == "text/plain" and text_plain is None:
                text_plain = _decode_part_payload(part)
            elif content_type == "text/html" and text_html is None:
                text_html = _decode_part_payload(part)
    else:
        content_type = (msg.get_content_type() or "").lower()
        if content_type == "text/plain":
            text_plain = _decode_part_payload(msg)
        elif content_type == "text/html":
            text_html = _decode_part_payload(msg)

    if text_plain is not None:
        return text_plain
    if text_html is not None:
        return _html_to_text(text_html)

    return ""
