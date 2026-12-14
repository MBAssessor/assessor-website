from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import socket
import time
from typing import Any
from uuid import uuid4

import httpx
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.order_submissions_repo import append_submission_event
from app.domain.integrations.integration_modules_repo import get_module
from app.domain.submissions.order_submission_messages_repo import record_submission_message
from app.integrations.customs.em_vartai_response_parser import parse_response
from app.integrations.customs.soap_envelope import build_soap_envelope
from app.db.order_submissions_repo import get_submission_for_update
from app.domain.submissions.state_machine import require_ordinary_submission


@dataclass(frozen=True)
class TransportResult:
    ok: bool
    http_status: int | None
    error_code: str | None
    response_xml: str | None
    remote_message_id: str | None
    message_type: str | None


class EmVartaiTransportClient:
    def __init__(self, db: Session) -> None:
        self._db = db

    @staticmethod
    def _first_non_empty(*values: str) -> str:
        for value in values:
            raw = str(value or "").strip()
            if raw:
                return raw
        return ""

    def _resolve_endpoint_url(self) -> str:
        return self._first_non_empty(
            getattr(settings, "EM_VARTAI_S2S_URL", ""),
            settings.EM_VARTAI_ENDPOINT_URL,
        )

    def _resolve_tls_config(self) -> tuple[str, str, bool | str] | tuple[None, None, None]:
        cert_path = self._first_non_empty(
            settings.EM_VARTAI_CLIENT_CERT,
            settings.EM_VARTAI_CERT_PATH,
            settings.EM_VARTAI_CLIENT_CERT_PATH,
        )
        key_path = self._first_non_empty(
            settings.EM_VARTAI_CLIENT_KEY,
            settings.EM_VARTAI_KEY_PATH,
            settings.EM_VARTAI_CLIENT_KEY_PATH,
        )
        if (not cert_path) or (not key_path):
            return (None, None, None)
        if (not Path(cert_path).exists()) or (not Path(key_path).exists()):
            return (None, None, None)

        verify: bool | str = bool(settings.EM_VARTAI_VERIFY_TLS)
        ca_bundle = self._first_non_empty(settings.EM_VARTAI_CA_BUNDLE, settings.EM_VARTAI_CA_BUNDLE_PATH)
        if verify and ca_bundle:
            if not Path(ca_bundle).exists():
                return (None, None, None)
            verify = ca_bundle
        return cert_path, key_path, verify

    @staticmethod
    def _map_http_error_code(http_status: int | None) -> str | None:
        if http_status is None:
            return None
        status = int(http_status)
        if status == 429:
            return "HTTP_429"
        if 500 <= status <= 599:
            return "HTTP_5XX"
        if 400 <= status <= 499:
            return "HTTP_4XX"
        return None

    def _record_outbound(
        self,
        *,
        submission_id: int,
        lrn: str | None,
        mrn: str | None,
        envelope_xml: str,
        operation: str,
        correlation: dict[str, Any],
    ) -> int:
        return int(
            record_submission_message(
                self._db,
                order_submission_id=submission_id,
                direction="outbound",
                system="em_vartai",
                message_type="IE515",
                lrn=lrn,
                mrn=mrn,
                remote_message_id=None,
                payload_bytes=envelope_xml.encode("utf-8"),
                content_type="application/xml",
                summary={
                    "operation": operation,
                    "mode": "transport_outbound",
                    "correlation": correlation,
                },
            )
        )

    def _record_inbound(
        self,
        *,
        submission_id: int,
        lrn: str | None,
        mrn: str | None,
        response_xml: str,
        operation: str,
        correlation: dict[str, Any],
        http_status: int | None,
        error_code: str | None,
    ) -> TransportResult:
        parsed = parse_response(response_xml)
        record_submission_message(
            self._db,
            order_submission_id=submission_id,
            direction="inbound",
            system="em_vartai",
            message_type=parsed.message_type,
            lrn=lrn,
            mrn=mrn,
            remote_message_id=parsed.remote_message_id,
            payload_bytes=response_xml.encode("utf-8"),
            content_type="application/xml",
            summary={
                "operation": operation,
                "mode": "transport_inbound",
                "correlation": correlation,
                "http_status": http_status,
                "error_code": error_code,
                "is_fault": parsed.is_fault,
            },
        )

        final_error = error_code
        if parsed.is_fault and not final_error:
            final_error = "SOAP_FAULT"

        ok = (final_error is None) and (not parsed.is_fault) and ((http_status is None) or (http_status < 400))
        return TransportResult(
            ok=ok,
            http_status=http_status,
            error_code=final_error,
            response_xml=response_xml,
            remote_message_id=parsed.remote_message_id,
            message_type=parsed.message_type,
        )

    def _network_allowed(self) -> bool:
        module_state = get_module(self._db, module_name="em_vartai")
        db_allows_network = bool(module_state and module_state.enabled and module_state.network_enabled)
        env_allows_network = bool(settings.EM_VARTAI_NETWORK_ENABLED)
        return db_allows_network and env_allows_network

    @staticmethod
    def _mock_response_xml(*, operation: str, submission_id: int, force_fault: bool) -> str:
        ts = datetime.now(timezone.utc).isoformat()
        if force_fault:
            return (
                '<?xml version="1.0" encoding="UTF-8"?>'
                "<soapenv:Envelope xmlns:soapenv=\"http://schemas.xmlsoap.org/soap/envelope/\">"
                "<soapenv:Body>"
                "<soapenv:Fault>"
                "<faultcode>Client</faultcode>"
                "<faultstring>Mock SOAP fault for testing</faultstring>"
                "</soapenv:Fault>"
                "</soapenv:Body>"
                "</soapenv:Envelope>"
            )
        return (
            '<?xml version="1.0" encoding="UTF-8"?>'
            "<soapenv:Envelope xmlns:soapenv=\"http://schemas.xmlsoap.org/soap/envelope/\">"
            "<soapenv:Body>"
            f"<MockResponse operation=\"{operation}\" submissionId=\"{submission_id}\" timestamp=\"{ts}\">"
            "<MessageType>IE599</MessageType>"
            f"<RemoteMessageId>mock-{submission_id}</RemoteMessageId>"
            "<Status>ACCEPTED</Status>"
            "</MockResponse>"
            "</soapenv:Body>"
            "</soapenv:Envelope>"
        )

    def send(
        self,
        operation: str,
        soap_body_xml: str,
        *,
        correlation: dict[str, Any],
    ) -> TransportResult:
        submission_id = int(correlation.get("submission_id") or 0)
        if submission_id <= 0:
            raise ValueError("submission_id_required")
        row = get_submission_for_update(self._db, submission_id)
        if row is None:
            raise ValueError('submission_not_found')
        require_ordinary_submission(row)
        lrn = str(correlation.get("lrn") or "").strip() or None
        mrn = str(correlation.get("mrn") or "").strip() or None
        sync_tick_id = str(correlation.get("sync_tick_id") or "")
        force_fault = bool(correlation.get("force_fault", False))

        envelope_xml = build_soap_envelope(soap_body_xml)
        outbound_id = self._record_outbound(
            submission_id=submission_id,
            lrn=lrn,
            mrn=mrn,
            envelope_xml=envelope_xml,
            operation=operation,
            correlation=correlation,
        )
        append_submission_event(
            self._db,
            submission_id=submission_id,
            event_type="transport_request_sent",
            event_status=str(correlation.get("submission_status") or "sending"),
            provider="em_vartai",
            details={
                "operation": operation,
                "outbound_message_id": outbound_id,
                "sync_tick_id": sync_tick_id,
            },
        )

        if not self._network_allowed():
            response_xml = self._mock_response_xml(
                operation=operation,
                submission_id=submission_id,
                force_fault=force_fault,
            )
            result = self._record_inbound(
                submission_id=submission_id,
                lrn=lrn,
                mrn=mrn,
                response_xml=response_xml,
                operation=operation,
                correlation=correlation,
                http_status=200,
                error_code=None,
            )
            append_submission_event(
                self._db,
                submission_id=submission_id,
                event_type="transport_response_received",
                event_status=str(correlation.get("submission_status") or "sending"),
                provider="em_vartai",
                details={
                    "operation": operation,
                    "mode": "mock",
                    "ok": result.ok,
                    "error_code": result.error_code,
                    "http_status": result.http_status,
                    "message_type": result.message_type,
                    "sync_tick_id": sync_tick_id,
                },
            )
            return result

        endpoint = self._resolve_endpoint_url()
        if not endpoint:
            return TransportResult(
                ok=False,
                http_status=None,
                error_code="ENDPOINT_NOT_CONFIGURED",
                response_xml=None,
                remote_message_id=None,
                message_type=None,
            )
        cert_path, key_path, verify = self._resolve_tls_config()
        if not cert_path or not key_path or verify is None:
            return TransportResult(
                ok=False,
                http_status=None,
                error_code="CERT_CONFIG_MISSING",
                response_xml=None,
                remote_message_id=None,
                message_type=None,
            )

        request_id = str(correlation.get("request_id") or uuid4())
        headers = {
            "Content-Type": "text/xml; charset=utf-8",
            "SOAPAction": str(operation or ""),
            "X-Request-ID": request_id,
        }
        timeout_seconds = max(int(settings.EM_VARTAI_TIMEOUT_SECONDS), 1)

        started = time.perf_counter()
        try:
            with httpx.Client(timeout=float(timeout_seconds), cert=(cert_path, key_path), verify=verify) as client:
                resp = client.post(endpoint, content=envelope_xml.encode("utf-8"), headers=headers)
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            result = self._record_inbound(
                submission_id=submission_id,
                lrn=lrn,
                mrn=mrn,
                response_xml=str(resp.text or ""),
                operation=operation,
                correlation=correlation,
                http_status=int(resp.status_code),
                error_code=self._map_http_error_code(int(resp.status_code)),
            )
            append_submission_event(
                self._db,
                submission_id=submission_id,
                event_type="transport_response_received",
                event_status=str(correlation.get("submission_status") or "sending"),
                provider="em_vartai",
                details={
                    "operation": operation,
                    "mode": "real",
                    "ok": result.ok,
                    "error_code": result.error_code,
                    "http_status": result.http_status,
                    "duration_ms": elapsed_ms,
                    "message_type": result.message_type,
                },
            )
            return result
        except httpx.TimeoutException:
            return TransportResult(
                ok=False,
                http_status=None,
                error_code="TIMEOUT",
                response_xml=None,
                remote_message_id=None,
                message_type=None,
            )
        except httpx.ConnectError as exc:
            root = str(exc).lower()
            if "certificate" in root and "unknown" in root:
                err = "TLS_CERT_UNKNOWN"
            elif "ssl" in root or "tls" in root or "certificate" in root:
                err = "TLS_HANDSHAKE_FAILED"
            elif isinstance(getattr(exc, "__cause__", None), socket.gaierror):
                err = "DNS_FAIL"
            else:
                err = "NETWORK_ERROR"
            return TransportResult(
                ok=False,
                http_status=None,
                error_code=err,
                response_xml=None,
                remote_message_id=None,
                message_type=None,
            )
        except Exception:
            return TransportResult(
                ok=False,
                http_status=None,
                error_code="TRANSPORT_EXCEPTION",
                response_xml=None,
                remote_message_id=None,
                message_type=None,
            )
