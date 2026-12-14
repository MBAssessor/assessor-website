"""Explicit, default-inactive PDF-copy utility; no routes, persistence or transport.

Caller MUST authenticate tenant ownership and a current trusted CLEAN source
receipt before calling. SHA matching here is not an antivirus or access check.
Every returned byte representation requires a NEW AV scan before use. This
utility cannot authorize sending, validate customs formats or validate signatures.
"""
import base64
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from threading import BoundedSemaphore

MAX_BYTES = 15 * 1024 * 1024
MAX_JSON = 20 * 1024 * 1024
TIMEOUT = 45
_SLOTS = BoundedSemaphore(2)


def blocked(reason):
    return {"state": "blocked", "reason": reason, "can_send": False}


def prepare_pdf_copy(data: bytes, expected_source_sha256: str, pages: list[int]) -> dict:
    """Return {state, data:bytes, manifest} or a bounded, nonpartial blocked result.

    pages are 1-based, strictly increasing unique integers (not booleans).
    Original bytes are never edited. No file or database writes are performed.
    """
    if type(data) is not bytes or not 0 < len(data) <= MAX_BYTES:
        return blocked("source_size_or_type")
    if (type(expected_source_sha256) is not str or
            re.fullmatch(r"[0-9a-f]{64}", expected_source_sha256) is None or
            hashlib.sha256(data).hexdigest() != expected_source_sha256):
        return blocked("source_sha_mismatch")
    if (type(pages) is not list or not 1 <= len(pages) <= 20 or
            any(type(p) is not int or not 1 <= p <= 20 for p in pages) or
            pages != sorted(set(pages))):
        return blocked("pages_invalid")
    request = json.dumps({"data": base64.b64encode(data).decode("ascii"),
                          "source_sha256": expected_source_sha256, "pages": pages},
                         separators=(",", ":")).encode("ascii")
    if len(request) > MAX_JSON:
        return blocked("request_size_limit")
    if not _SLOTS.acquire(blocking=False):
        return blocked("worker_busy")
    try:
        worker = Path(__file__).with_name("attachment_derivative_worker.py")
        result = subprocess.run([sys.executable, "-I", "-B", str(worker)], input=request,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=TIMEOUT,
                                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
        if result.returncode or len(result.stdout) > MAX_JSON:
            return blocked("worker_failed_or_output_limit")
        response = json.loads(result.stdout)
        if type(response) is not dict:
            return blocked("worker_response_invalid")
        if response.get("state") == "blocked":
            reason = response.get("reason")
            return blocked(reason if type(reason) is str and len(reason) <= 100 else "worker_blocked")
        if set(response) != {"state", "data", "manifest"} or response["state"] != "candidate":
            return blocked("worker_response_invalid")
        output = base64.b64decode(response["data"], validate=True)
        manifest = response["manifest"]
        if not 0 < len(output) <= MAX_BYTES or type(manifest) is not dict:
            return blocked("worker_response_invalid")
        if (manifest.get("source_sha256") != expected_source_sha256 or
                manifest.get("output_sha256") != hashlib.sha256(output).hexdigest() or
                manifest.get("source_size") != len(data) or manifest.get("output_size") != len(output) or
                manifest.get("page_map") != [{"source_page": p, "output_page": n} for n, p in enumerate(pages, 1)] or
                manifest.get("quality", {}).get("all_selected_pages_match") is not True or
                manifest.get("antivirus_status") != "pending" or manifest.get("can_send") is not False):
            return blocked("worker_manifest_invalid")
        return {"state": "candidate", "data": output, "manifest": manifest}
    except subprocess.TimeoutExpired:
        return blocked("worker_timeout")
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return blocked("worker_failed")
    finally:
        _SLOTS.release()
