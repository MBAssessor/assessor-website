from __future__ import annotations

import logging
import os
from typing import Any

from app.core.config import settings
from app.integrations.customs.emvartai_soap_client import EmVartaiSoapClient


logger = logging.getLogger(__name__)


class EmVartaiSSOClient:
    """
    EM-VARTAI SSO transport skeleton.
    Real SOAP request/response handling is intentionally not implemented in T3.5.
    """

    def __init__(self, *, base_url: str | None = None) -> None:
        self.base_url = (
            base_url
            or settings.EMVARTAI_BASE_URL
            or "https://s2s-tst.lrmuitine.lt/ws/egtwSSO:EgtwS2SWS_v1r0"
        )
        self._cert = (
            (settings.EMVARTAI_CLIENT_CERT, settings.EMVARTAI_CLIENT_KEY)
            if settings.EMVARTAI_CLIENT_CERT and settings.EMVARTAI_CLIENT_KEY
            else None
        )
        self._verify = settings.EMVARTAI_CA_BUNDLE or True
        env_mock_enabled = os.getenv("EMVARTAI_MOCK_ENABLED")
        if env_mock_enabled is None:
            self._mock_enabled = bool(settings.EMVARTAI_MOCK_ENABLED)
        else:
            self._mock_enabled = env_mock_enabled.strip().lower() in {"1", "true", "yes", "on"}
        env_soap_enabled = os.getenv("EMVARTAI_SOAP_ENABLED")
        if env_soap_enabled is None:
            self._soap_enabled = bool(settings.EMVARTAI_SOAP_ENABLED)
        else:
            self._soap_enabled = env_soap_enabled.strip().lower() in {"1", "true", "yes", "on"}
        self._mock_ticket = str(os.getenv("EMVARTAI_MOCK_TICKET") or settings.EMVARTAI_MOCK_TICKET or "mock-ticket")
        self._soap = EmVartaiSoapClient(settings)

    def _mock_profile(self, ticket: str) -> dict[str, Any]:
        return {
            "ticket": ticket,
            "representative": {"email": "mock.representative@example.test"},
            "delegate_of": [],
        }

    def initiate_login(self) -> str | dict[str, Any]:
        if self._mock_enabled:
            logger.info(
                "emvartai_sso_mock_login",
                extra={
                    "transport": "em_vartai_direct",
                    "emvartai_mock_enabled": True,
                },
            )
            return self._mock_ticket
        if not self._soap_enabled:
            raise NotImplementedError("EM-VARTAI SOAP transport is disabled (EMVARTAI_SOAP_ENABLED=false)")
        self._soap.build_client()
        logger.info(
            "emvartai_soap_client_ready",
            extra={"transport": "em_vartai_direct", "soap_client_ready": True},
        )
        raise NotImplementedError("EM-VARTAI SOAP methods are not implemented yet")

    def confirm_login(self, signed_ticket: str) -> dict[str, Any]:
        if self._mock_enabled:
            ticket = self._mock_ticket if signed_ticket else ""
            return self._mock_profile(ticket)
        if not self._soap_enabled:
            raise NotImplementedError("EM-VARTAI SOAP transport is disabled (EMVARTAI_SOAP_ENABLED=false)")
        self._soap.build_client()
        logger.info(
            "emvartai_soap_client_ready",
            extra={"transport": "em_vartai_direct", "soap_client_ready": True},
        )
        raise NotImplementedError("EM-VARTAI SOAP methods are not implemented yet")

    def get_authorization_data(self, ticket: str) -> dict[str, Any]:
        if self._mock_enabled:
            return self._mock_profile(ticket or self._mock_ticket)
        if not self._soap_enabled:
            raise NotImplementedError("EM-VARTAI SOAP transport is disabled (EMVARTAI_SOAP_ENABLED=false)")
        self._soap.build_client()
        logger.info(
            "emvartai_soap_client_ready",
            extra={"transport": "em_vartai_direct", "soap_client_ready": True},
        )
        raise NotImplementedError("EM-VARTAI SOAP methods are not implemented yet")
