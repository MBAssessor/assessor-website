from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from app.core.config import settings
from app.models.declaration import Declaration
from app.submission.providers.base import SubmissionResult


def _safe_cdata(xml_text: str) -> str:
    # Keep CDATA well-formed when source contains "]]>".
    return xml_text.replace("]]>", "]]]]><![CDATA[>")


class EmVartaiSoapPreviewProvider:
    name = "em_vartai_preview"

    def submit(self, declaration: Declaration, *, dry_run: bool) -> SubmissionResult:
        _ = declaration
        if dry_run:
            return SubmissionResult(
                provider=self.name,
                mode="dry_run",
                ok=True,
                message="Dry-run: no transport executed",
            )
        return SubmissionResult(
            provider=self.name,
            mode="real",
            ok=False,
            message="Transport not configured",
        )

    def build_payload_preview(self, declaration: Declaration) -> dict[str, object]:
        request_id = str(uuid4())
        operation = (settings.EM_VARTAI_OPERATION or "SubmitDeclaration").strip()
        soap_action = (settings.EM_VARTAI_SOAP_ACTION or f"urn:{operation}").strip()
        endpoint_url = (settings.EM_VARTAI_ENDPOINT_URL or "").strip()
        xml_text = str(declaration.xml_text or "")

        soap_envelope = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" '
            'xmlns:emv="urn:em-vartai:messages">\n'
            "  <soapenv:Header>\n"
            f"    <emv:RequestId>{request_id}</emv:RequestId>\n"
            "  </soapenv:Header>\n"
            "  <soapenv:Body>\n"
            f"    <emv:{operation}>\n"
            f"      <emv:DeclarationXml><![CDATA[{_safe_cdata(xml_text)}]]></emv:DeclarationXml>\n"
            f"    </emv:{operation}>\n"
            "  </soapenv:Body>\n"
            "</soapenv:Envelope>"
        )

        return {
            "declaration_id": int(declaration.id),
            "message_type": str(declaration.message_type or ""),
            "operation": operation,
            "soap_action": soap_action,
            "endpoint_url": endpoint_url,
            "http_headers": {
                "Content-Type": "text/xml; charset=utf-8",
                "SOAPAction": soap_action,
                "X-Request-ID": request_id,
            },
            "soap_envelope": soap_envelope,
            "xml_size_bytes": len(xml_text.encode("utf-8")),
            "soap_size_bytes": len(soap_envelope.encode("utf-8")),
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }
