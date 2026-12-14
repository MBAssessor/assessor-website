from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import settings
from app.domain.submissions.providers.imdas_provider import ImdasEmVartaiProvider


class TestImdasProvider(unittest.TestCase):
    def setUp(self) -> None:
        self._old_mode = settings.IMDAS_MODE
        self._old_xsd_dir = settings.IMDAS_XSD_SNAPSHOT_DIR
        settings.IMDAS_MODE = "mock"

        self._tmpdir = tempfile.TemporaryDirectory()
        xsd_dir = Path(self._tmpdir.name)
        (xsd_dir / "ie513.xsd").write_text(
            '<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">'
            '<xs:element name="IE513"/>'
            "</xs:schema>",
            encoding="utf-8",
        )
        settings.IMDAS_XSD_SNAPSHOT_DIR = str(xsd_dir)

    def tearDown(self) -> None:
        settings.IMDAS_MODE = self._old_mode
        settings.IMDAS_XSD_SNAPSHOT_DIR = self._old_xsd_dir
        self._tmpdir.cleanup()

    def test_bad_xml_returns_errors(self) -> None:
        provider = ImdasEmVartaiProvider()
        report = provider.validate("<IE513>", schema_profile="ie513")
        self.assertFalse(report.ok)
        self.assertGreater(len(report.errors), 0)

    def test_minimal_valid_xml_returns_ok(self) -> None:
        provider = ImdasEmVartaiProvider()
        report = provider.validate("<IE513/>", schema_profile="ie513")
        self.assertTrue(report.ok)
        self.assertEqual(report.errors, [])


if __name__ == "__main__":
    unittest.main()
