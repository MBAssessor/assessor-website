from __future__ import annotations

import logging
from typing import Any

from app.integrations.customs.emvartai_sso import EmVartaiSSOClient


logger = logging.getLogger(__name__)


class DirectEmVartaiAdapter:
    """
    T3.5 architecture skeleton for direct EM-VARTAI transport.
    Runtime submit/poll side-effects are intentionally disabled.
    """

    provider_key = "direct_emvartai"

    def __init__(self, *, sso_client: EmVartaiSSOClient | None = None) -> None:
        self.sso = sso_client or EmVartaiSSOClient()

    def create_submission(self, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        logger.info(
            "direct_emvartai_create_submission_skeleton",
            extra={"transport": self.provider_key, "payload_present": bool(payload)},
        )
        return {
            "status": "skeleton",
            "transport": self.provider_key,
            "note": "submission object creation is not wired to runtime flow in T3.5",
        }

    def generate_xml(self, declaration_data: dict[str, Any] | None = None) -> dict[str, Any]:
        logger.info(
            "direct_emvartai_generate_xml_skeleton",
            extra={"transport": self.provider_key, "declaration_data_present": bool(declaration_data)},
        )
        return {
            "status": "skeleton",
            "transport": self.provider_key,
            "note": "XML generation is delegated to existing declaration pipeline",
        }

    def sso_handshake(self) -> dict[str, Any]:
        ticket = self.sso.initiate_login()
        profile = self.sso.confirm_login(signed_ticket="mock-signed-ticket")
        return {"ticket": ticket, "profile": profile}

    def submit(self, xml_payload: bytes, *, correlation_id: str | None = None) -> dict[str, Any]:
        logger.info(
            "direct_emvartai_submit_requested",
            extra={
                "transport": self.provider_key,
                "xml_payload_present": bool(xml_payload),
                "correlation_id": correlation_id,
            },
        )
        self.sso.initiate_login()
        raise NotImplementedError("Direct EM-VARTAI submit is not implemented yet (T3.5 skeleton).")

    def poll(self, submission_ref: str | None = None) -> dict[str, Any]:
        logger.info(
            "direct_emvartai_poll_requested",
            extra={"transport": self.provider_key, "submission_ref": submission_ref},
        )
        raise NotImplementedError("Direct EM-VARTAI poll is not implemented yet (T3.5 skeleton).")
