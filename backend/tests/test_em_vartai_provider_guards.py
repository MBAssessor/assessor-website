from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import settings  # noqa: E402
from app.submission.providers import em_vartai_provider as em_vartai_provider_module  # noqa: E402
from app.submission.providers.em_vartai_provider import EmVartaiProvider  # noqa: E402


class _PreviewStub:
    def __init__(self, endpoint_url: str) -> None:
        self._endpoint_url = endpoint_url

    def build_payload_preview(self, declaration) -> dict[str, object]:
        _ = declaration
        return {
            "endpoint_url": self._endpoint_url,
            "operation": "SubmitDeclaration",
            "soap_action": "urn:SubmitDeclaration",
            "soap_size_bytes": 16,
            "http_headers": {"X-Request-ID": "req-1"},
            "soap_envelope": "<Envelope/>",
        }


class TestEmVartaiProviderGuards(unittest.TestCase):
    def setUp(self) -> None:
        self._network_enabled_before = settings.EM_VARTAI_NETWORK_ENABLED
        self._timeout_before = settings.EM_VARTAI_TIMEOUT_SECONDS
        self._verify_tls_before = settings.EM_VARTAI_VERIFY_TLS
        self._endpoint_before = settings.EM_VARTAI_ENDPOINT_URL
        self._client_cert_before = settings.EM_VARTAI_CLIENT_CERT
        self._client_key_before = settings.EM_VARTAI_CLIENT_KEY
        self._ca_bundle_before = settings.EM_VARTAI_CA_BUNDLE
        self._legacy_client_cert_before = settings.EM_VARTAI_CLIENT_CERT_PATH
        self._legacy_client_key_before = settings.EM_VARTAI_CLIENT_KEY_PATH
        self._legacy_ca_bundle_before = settings.EM_VARTAI_CA_BUNDLE_PATH

        settings.EM_VARTAI_NETWORK_ENABLED = False
        settings.EM_VARTAI_TIMEOUT_SECONDS = 5
        settings.EM_VARTAI_VERIFY_TLS = True
        settings.EM_VARTAI_ENDPOINT_URL = ""
        settings.EM_VARTAI_CLIENT_CERT = ""
        settings.EM_VARTAI_CLIENT_KEY = ""
        settings.EM_VARTAI_CA_BUNDLE = ""
        settings.EM_VARTAI_CLIENT_CERT_PATH = ""
        settings.EM_VARTAI_CLIENT_KEY_PATH = ""
        settings.EM_VARTAI_CA_BUNDLE_PATH = ""

    def tearDown(self) -> None:
        settings.EM_VARTAI_NETWORK_ENABLED = self._network_enabled_before
        settings.EM_VARTAI_TIMEOUT_SECONDS = self._timeout_before
        settings.EM_VARTAI_VERIFY_TLS = self._verify_tls_before
        settings.EM_VARTAI_ENDPOINT_URL = self._endpoint_before
        settings.EM_VARTAI_CLIENT_CERT = self._client_cert_before
        settings.EM_VARTAI_CLIENT_KEY = self._client_key_before
        settings.EM_VARTAI_CA_BUNDLE = self._ca_bundle_before
        settings.EM_VARTAI_CLIENT_CERT_PATH = self._legacy_client_cert_before
        settings.EM_VARTAI_CLIENT_KEY_PATH = self._legacy_client_key_before
        settings.EM_VARTAI_CA_BUNDLE_PATH = self._legacy_ca_bundle_before

    def test_network_disabled_guard_submit_real(self) -> None:
        provider = EmVartaiProvider()
        provider._preview_provider = _PreviewStub("https://s2s-tst.example/wsdl")
        settings.EM_VARTAI_NETWORK_ENABLED = False

        out = provider.submit(object(), dry_run=False)

        self.assertFalse(out.ok)
        self.assertEqual(out.error_code, "NETWORK_DISABLED")

    def test_cert_missing_guard_submit_real(self) -> None:
        provider = EmVartaiProvider()
        provider._preview_provider = _PreviewStub("https://s2s-tst.example/wsdl")
        settings.EM_VARTAI_NETWORK_ENABLED = True
        settings.EM_VARTAI_CLIENT_CERT = ""
        settings.EM_VARTAI_CLIENT_KEY = ""

        out = provider.submit(object(), dry_run=False)

        self.assertFalse(out.ok)
        self.assertEqual(out.error_code, "CERT_CONFIG_MISSING")

    def test_cert_missing_guard_when_files_do_not_exist(self) -> None:
        provider = EmVartaiProvider()
        provider._preview_provider = _PreviewStub("https://s2s-tst.example/wsdl")
        settings.EM_VARTAI_NETWORK_ENABLED = True
        settings.EM_VARTAI_CLIENT_CERT = "C:/missing/client.crt"
        settings.EM_VARTAI_CLIENT_KEY = "C:/missing/client.key"

        out = provider.submit(object(), dry_run=False)

        self.assertFalse(out.ok)
        self.assertEqual(out.error_code, "CERT_CONFIG_MISSING")

    def test_connectivity_check_network_disabled(self) -> None:
        provider = EmVartaiProvider()
        settings.EM_VARTAI_NETWORK_ENABLED = False

        out = provider.connectivity_check("https://s2s-tst.example/wsdl")

        self.assertFalse(out.ok)
        self.assertEqual(out.error_code, "NETWORK_DISABLED")

    def test_connectivity_check_success_read_only_get(self) -> None:
        provider = EmVartaiProvider()
        settings.EM_VARTAI_NETWORK_ENABLED = True
        settings.EM_VARTAI_VERIFY_TLS = False
        with tempfile.TemporaryDirectory() as tmp:
            cert_path = Path(tmp) / "client.crt"
            key_path = Path(tmp) / "client.key"
            cert_path.write_text("crt", encoding="utf-8")
            key_path.write_text("key", encoding="utf-8")
            settings.EM_VARTAI_CLIENT_CERT = str(cert_path)
            settings.EM_VARTAI_CLIENT_KEY = str(key_path)
            captured: dict[str, object] = {}

            class _Resp:
                status_code = 200
                text = "<wsdl/>"

            class _Client:
                def __init__(self, **kwargs):
                    captured["client_kwargs"] = kwargs

                def __enter__(self):
                    return self

                def __exit__(self, exc_type, exc, tb):
                    return False

                def get(self, url):
                    captured["url"] = url
                    return _Resp()

            original_client = em_vartai_provider_module.httpx.Client
            em_vartai_provider_module.httpx.Client = _Client
            try:
                out = provider.connectivity_check("https://s2s-tst.example/wsdl")
            finally:
                em_vartai_provider_module.httpx.Client = original_client

        self.assertTrue(out.ok)
        self.assertIsNone(out.error_code)
        self.assertEqual(str(captured.get("url")), "https://s2s-tst.example/wsdl")


if __name__ == "__main__":
    unittest.main()
