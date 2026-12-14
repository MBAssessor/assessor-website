from __future__ import annotations

import os
import unittest
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.integrations.customs.direct_emvartai_adapter import DirectEmVartaiAdapter
from app.integrations.customs.emvartai_sso import EmVartaiSSOClient


class TestEmVartaiMockSSO(unittest.TestCase):
    def setUp(self) -> None:
        self._old_mock_enabled = os.environ.get("EMVARTAI_MOCK_ENABLED")
        self._old_mock_ticket = os.environ.get("EMVARTAI_MOCK_TICKET")
        self._old_soap_enabled = os.environ.get("EMVARTAI_SOAP_ENABLED")
        self._old_wsdl_path = os.environ.get("EMVARTAI_WSDL_PATH")

    def tearDown(self) -> None:
        if self._old_mock_enabled is None:
            os.environ.pop("EMVARTAI_MOCK_ENABLED", None)
        else:
            os.environ["EMVARTAI_MOCK_ENABLED"] = self._old_mock_enabled

        if self._old_mock_ticket is None:
            os.environ.pop("EMVARTAI_MOCK_TICKET", None)
        else:
            os.environ["EMVARTAI_MOCK_TICKET"] = self._old_mock_ticket

        if self._old_soap_enabled is None:
            os.environ.pop("EMVARTAI_SOAP_ENABLED", None)
        else:
            os.environ["EMVARTAI_SOAP_ENABLED"] = self._old_soap_enabled

        if self._old_wsdl_path is None:
            os.environ.pop("EMVARTAI_WSDL_PATH", None)
        else:
            os.environ["EMVARTAI_WSDL_PATH"] = self._old_wsdl_path

    def test_mock_handshake_returns_deterministic_ticket_and_profile(self) -> None:
        os.environ["EMVARTAI_MOCK_ENABLED"] = "1"
        os.environ["EMVARTAI_MOCK_TICKET"] = "mock-ticket"

        sso = EmVartaiSSOClient()
        adapter = DirectEmVartaiAdapter(sso_client=sso)
        result = adapter.sso_handshake()
        self.assertEqual(result["ticket"], "mock-ticket")
        self.assertEqual(result["profile"]["ticket"], "mock-ticket")

    def test_handshake_raises_when_mock_disabled(self) -> None:
        os.environ["EMVARTAI_MOCK_ENABLED"] = "0"
        os.environ["EMVARTAI_SOAP_ENABLED"] = "0"

        adapter = DirectEmVartaiAdapter()
        with self.assertRaises(NotImplementedError):
            adapter.sso_handshake()

    def test_soap_enabled_without_wsdl_path_raises_value_error(self) -> None:
        os.environ["EMVARTAI_MOCK_ENABLED"] = "0"
        os.environ["EMVARTAI_SOAP_ENABLED"] = "1"
        os.environ.pop("EMVARTAI_WSDL_PATH", None)

        sso = EmVartaiSSOClient()
        with self.assertRaises(ValueError):
            sso.initiate_login()


if __name__ == "__main__":
    unittest.main()
