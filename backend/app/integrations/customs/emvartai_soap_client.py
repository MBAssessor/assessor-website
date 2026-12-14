from __future__ import annotations

import os
from typing import Any

from app.core.config import settings


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


class EmVartaiSoapClient:
    """Zeep SOAP scaffold behind feature flag (T3.8)."""

    def __init__(self, cfg: Any = None, session: Any | None = None) -> None:
        self._settings = cfg or settings
        self._session = session

    def _resolve_soap_enabled(self) -> bool:
        default = bool(getattr(self._settings, "EMVARTAI_SOAP_ENABLED", False))
        return _env_bool("EMVARTAI_SOAP_ENABLED", default)

    def _resolve_wsdl_path(self) -> str | None:
        env_wsdl = (os.getenv("EMVARTAI_WSDL_PATH") or "").strip()
        if env_wsdl:
            return env_wsdl
        cfg_wsdl = getattr(self._settings, "EMVARTAI_WSDL_PATH", None)
        return cfg_wsdl.strip() if isinstance(cfg_wsdl, str) and cfg_wsdl.strip() else None

    def build_client(self) -> Any:
        if not self._resolve_soap_enabled():
            raise NotImplementedError("EMVARTAI SOAP transport is disabled")

        wsdl_path = self._resolve_wsdl_path()
        if not wsdl_path:
            raise ValueError("EMVARTAI_WSDL_PATH is required when EMVARTAI_SOAP_ENABLED=true")

        try:
            import requests
            from zeep import Client
            from zeep.transports import Transport
        except ModuleNotFoundError as exc:
            raise RuntimeError("zeep and requests packages are required for EM-VARTAI SOAP mode") from exc

        session = self._session or requests.Session()
        client_cert = getattr(self._settings, "EMVARTAI_CLIENT_CERT", None)
        client_key = getattr(self._settings, "EMVARTAI_CLIENT_KEY", None)
        if client_cert and client_key:
            session.cert = (client_cert, client_key)
        session.verify = getattr(self._settings, "EMVARTAI_CA_BUNDLE", None) or True
        timeout = int(getattr(self._settings, "EMVARTAI_SOAP_TIMEOUT_SECONDS", 30))
        transport = Transport(session=session, timeout=timeout)
        return Client(wsdl=wsdl_path, transport=transport)
