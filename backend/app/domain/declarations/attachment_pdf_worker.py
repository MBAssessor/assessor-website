"""Bounded PDF page-count inspection only. No rendering, OCR, or file writes."""
import io
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "drafts"))
from pdf_text_worker import _limit_memory

MAX_BYTES = 15 * 1024 * 1024


def _read_bounded(stream):
    # A single read(MAX_BYTES + 1) reserves that much even for a tiny PDF.
    # Grow only with actual input while retaining one byte of overflow evidence.
    data = bytearray()
    while len(data) <= MAX_BYTES:
        chunk = stream.read(min(64 * 1024, MAX_BYTES + 1 - len(data)))
        if not chunk:
            break
        data.extend(chunk)
    if len(data) > MAX_BYTES:
        raise ValueError("pdf_size_limit")
    return data


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    try:
        job = _limit_memory(256 * 1024 * 1024)
        from pypdf import PdfReader
        data = _read_bounded(sys.stdin.buffer)
        reader = PdfReader(io.BytesIO(data), strict=True)
        if reader.is_encrypted or not 1 <= len(reader.pages) <= 20:
            raise ValueError("pdf_page_limit_or_encrypted")
        print(json.dumps({"page_count": len(reader.pages)}))
    except Exception:
        print(json.dumps({"error": "pdf_page_inspection_failed"}))
        sys.exit(1)
