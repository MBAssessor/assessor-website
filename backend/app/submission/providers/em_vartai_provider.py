from __future__ import annotations

import time
from pathlib import Path

import httpx

from app.core.config import settings
from app.models.declaration import Declaration
from app.submission.providers.base import SubmissionResult
from app.submission.providers.em_vartai_preview_provider import EmVartaiSoapPreviewProvider


class EmVartaiProvider:
    name = "em_vartai"

    def __init__(self) -> None:
        self._preview_provider = EmVartaiSoapPreviewProvider()

    @staticmethod
    def _first_non_empty(*values: str) -> str:
        for value in values:
            raw = str(value or "").strip()
            if raw:
                return raw
        return ""

    def _resolve_client_cert_path(self) -> str:
        return self._first_non_empty(
            settings.EM_VARTAI_CLIENT_CERT,
            settings.EM_VARTAI_CLIENT_CERT_PATH,
        )

    def _resolve_client_key_path(self) -> str:
        return self._first_non_empty(
            settings.EM_VARTAI_CLIENT_KEY,
            settings.EM_VARTAI_CLIENT_KEY_PATH,
        )

    def _resolve_ca_bundle_path(self) -> str:
        return self._first_non_empty(
            settings.EM_VARTAI_CA_BUNDLE,
            settings.EM_VARTAI_CA_BUNDLE_PATH,
        )

    def _resolve_tls_config(self) -> tuple[str, str, bool | str] | tuple[None, None, None]:
        cert_path = self._resolve_client_cert_path()
        key_path = self._resolve_client_key_path()
        if (not cert_path) or (not key_path):
            return (None, None, None)
        if (not Path(cert_path).exists()) or (not Path(key_path).exists()):
            return (None, None, None)
        verify: bool | str = bool(settings.EM_VARTAI_VERIFY_TLS)
        ca_bundle = self._resolve_ca_bundle_path()
        if verify and ca_bundle:
            if not Path(ca_bundle).exists():
                return (None, None, None)
            verify = ca_bundle
        return cert_path, key_path, verify

    def connectivity_check(self, endpoint_url: str | None = None) -> SubmissionResult:
        details = {
            "transport_executed": False,
            "endpoint_url": str(endpoint_url or settings.EM_VARTAI_ENDPOINT_URL or "").strip(),
        }
        if not bool(settings.EM_VARTAI_NETWORK_ENABLED):
            return SubmissionResult(
                provider=self.name,
                mode="real",
                ok=False,
                message="Network disabled by config",
                error_code="NETWORK_DISABLED",
                details=details,
            )

        target_url = str(details["endpoint_url"] or "").strip()
        if not target_url:
            return SubmissionResult(
                provider=self.name,
                mode="real",
                ok=False,
                message="Connectivity endpoint URL is not configured",
                error_code="ENDPOINT_NOT_CONFIGURED",
                details=details,
            )

        cert_path, key_path, verify = self._resolve_tls_config()
        if not cert_path or not key_path or verify is None:
            return SubmissionResult(
                provider=self.name,
                mode="real",
                ok=False,
                message="Client certificate/key/CA config missing or invalid",
                error_code="CERT_CONFIG_MISSING",
                details=details,
            )

        started = time.perf_counter()
        try:
            with httpx.Client(
                timeout=float(settings.EM_VARTAI_TIMEOUT_SECONDS),
                cert=(cert_path, key_path),
                verify=verify,
            ) as client:
                resp = client.get(target_url)
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            details.update(
                {
                    "transport_executed": True,
                    "duration_ms": elapsed_ms,
                    "http_status": int(resp.status_code),
                    "response_excerpt": (resp.text or "")[:2000],
                }
            )
            ok = int(resp.status_code) < 400
            return SubmissionResult(
                provider=self.name,
                mode="real",
                ok=ok,
                message="Connectivity check OK" if ok else f"Connectivity check failed: HTTP {int(resp.status_code)}",
                error_code=None if ok else f"HTTP_{int(resp.status_code)}",
                details=details,
            )
        except Exception as exc:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            details.update(
                {
                    "transport_executed": True,
                    "duration_ms": elapsed_ms,
                }
            )
            return SubmissionResult(
                provider=self.name,
                mode="real",
                ok=False,
                message=f"Connectivity check failed: {exc}",
                error_code="TRANSPORT_EXCEPTION",
                details=details,
            )

    def submit(self, declaration: Declaration, *, dry_run: bool) -> SubmissionResult:
        preview = self._preview_provider.build_payload_preview(declaration)
        request_id = str((preview.get("http_headers") or {}).get("X-Request-ID") or "")
        endpoint_url = str(preview.get("endpoint_url") or "")
        details = {
            "operation": str(preview.get("operation") or ""),
            "soap_action": str(preview.get("soap_action") or ""),
            "soap_size_bytes": int(preview.get("soap_size_bytes") or 0),
            "request_id": request_id,
            "endpoint_url": endpoint_url,
            "transport_executed": False,
        }

        if dry_run:
            return SubmissionResult(
                provider=self.name,
                mode="dry_run",
                ok=True,
                message="Dry-run: payload prepared, not sent",
                details=details,
            )

        if not bool(settings.EM_VARTAI_NETWORK_ENABLED):
            return SubmissionResult(
                provider=self.name,
                mode="real",
                ok=False,
                message="Network disabled by config",
                error_code="NETWORK_DISABLED",
                details=details,
            )

        cert_path, key_path, verify = self._resolve_tls_config()
        if not cert_path or not key_path or verify is None:
            return SubmissionResult(
                provider=self.name,
                mode="real",
                ok=False,
                message="Client certificate/key/CA config missing or invalid",
                error_code="CERT_CONFIG_MISSING",
                details=details,
            )
        if not endpoint_url:
            return SubmissionResult(
                provider=self.name,
                mode="real",
                ok=False,
                message="EM-VARTAI endpoint URL is not configured",
                error_code="ENDPOINT_NOT_CONFIGURED",
                details=details,
            )

        envelope = str(preview.get("soap_envelope") or "")
        headers = dict(preview.get("http_headers") or {})
        headers["Content-Type"] = "text/xml; charset=utf-8"
        if "soap_action" in details and details["soap_action"]:
            headers["SOAPAction"] = str(details["soap_action"])

        started = time.perf_counter()
        response_excerpt = ""
        status_code = None
        try:
            with httpx.Client(
                timeout=float(settings.EM_VARTAI_TIMEOUT_SECONDS),
                cert=(cert_path, key_path),
                verify=verify,
            ) as client:
                resp = client.post(
                    endpoint_url,
                    content=envelope.encode("utf-8"),
                    headers=headers,
                )
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            status_code = int(resp.status_code)
            response_excerpt = (resp.text or "")[:2000]
            details.update(
                {
                    "transport_executed": True,
                    "duration_ms": elapsed_ms,
                    "http_status": status_code,
                    "response_excerpt": response_excerpt,
                }
            )
            if status_code == 200:
                return SubmissionResult(
                    provider=self.name,
                    mode="real",
                    ok=True,
                    external_reference=request_id or None,
                    message="Transport executed successfully",
                    details=details,
                )
            return SubmissionResult(
                provider=self.name,
                mode="real",
                ok=False,
                message=f"HTTP {status_code} returned from transport",
                error_code=f"HTTP_{status_code}",
                details=details,
            )
        except Exception as exc:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            details.update(
                {
                    "transport_executed": True,
                    "duration_ms": elapsed_ms,
                    "http_status": status_code,
                    "response_excerpt": response_excerpt,
                }
            )
            return SubmissionResult(
                provider=self.name,
                mode="real",
                ok=False,
                message=f"Transport execution failed: {exc}",
                error_code="TRANSPORT_EXCEPTION",
                details=details,
            )
