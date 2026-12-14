from __future__ import annotations

from dataclasses import dataclass

import httpx


@dataclass(frozen=True)
class AvildaUploadResult:
    ok: bool
    status_code: int
    body_snippet: str


async def upload_xml_to_avilda(
    *,
    xml_bytes: bytes,
    filename: str = "declaration.xml",
    base_url: str = "http://server-as:8085",
    timeout_seconds: float = 20.0,
) -> AvildaUploadResult:
    upload_url = f"{base_url.rstrip('/')}/api/muitinelan/storage/upload"
    files = {"file": (filename, xml_bytes, "text/xml")}
    async with httpx.AsyncClient(timeout=timeout_seconds) as client:
        resp = await client.post(upload_url, files=files)
    body = (resp.text or "")[:300]
    return AvildaUploadResult(ok=(200 <= resp.status_code < 300), status_code=resp.status_code, body_snippet=body)


def upload_xml_to_avilda_sync(
    *,
    xml_bytes: bytes,
    filename: str = "declaration.xml",
    base_url: str = "http://server-as:8085",
    timeout_seconds: float = 20.0,
) -> AvildaUploadResult:
    upload_url = f"{base_url.rstrip('/')}/api/muitinelan/storage/upload"
    files = {"file": (filename, xml_bytes, "text/xml")}
    with httpx.Client(timeout=timeout_seconds) as client:
        resp = client.post(upload_url, files=files)
    body = (resp.text or "")[:300]
    return AvildaUploadResult(ok=(200 <= resp.status_code < 300), status_code=resp.status_code, body_snippet=body)
