from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
import sys
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.domain.submissions.providers.avilda_provider import AvildaProvider
from app.services.avilda_gateway import AvildaUploadResult


class TestAvildaProvider(unittest.TestCase):
    def test_submit_creates_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            staging = Path(tmp) / "staging"
            provider = AvildaProvider(
                staging_dir=str(staging),
                arch_root=str(Path(tmp) / "arch"),
                tradlog2_root=str(Path(tmp) / "trad"),
                upload_base_url="http://example.local",
            )
            xml = b"<IE513/>"
            with patch(
                "app.domain.submissions.providers.avilda_provider.upload_xml_to_avilda_sync",
                return_value=AvildaUploadResult(ok=True, status_code=200, body_snippet=""),
            ):
                ref = provider.submit(xml, correlation_hint="18")

            expected = staging / f"18_{ref.sha256}.xml"
            self.assertTrue(expected.exists())
            self.assertEqual(expected.read_bytes(), xml)
            self.assertTrue(ref.upload_ok)

    def test_poll_validate_maps_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            date_dir = Path(tmp) / "arch" / "260218"
            date_dir.mkdir(parents=True, exist_ok=True)
            xml = (
                '<?xml version="1.0" encoding="utf-8"?>'
                '<ValidationInfo Status="Error" Date="2026-02-18T12:00:00">'
                '<Error type="X" pointer="/Declaration"><message>missing field</message></Error>'
                "</ValidationInfo>"
            )
            (date_dir / "a.validate.xml").write_text(xml, encoding="utf-8")

            provider = AvildaProvider(
                staging_dir=str(Path(tmp) / "staging"),
                arch_root=str(Path(tmp) / "arch"),
                tradlog2_root=str(Path(tmp) / "trad"),
            )
            report = provider.poll_validate("26LTVA1000046631B0", date_hint="260218")
            self.assertIsNotNone(report)
            assert report is not None
            self.assertFalse(report.ok)
            self.assertIn("missing field", report.errors)

    def test_poll_tradlog2_finds_by_mrn_in_content(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            date_dir = Path(tmp) / "trad" / "260218"
            date_dir.mkdir(parents=True, exist_ok=True)
            mrn = "26LTVA1000046631B0"
            f = date_dir / "resp_IE599_any.xml"
            f.write_text(f"<IE599><mrn>{mrn}</mrn></IE599>", encoding="utf-8")

            provider = AvildaProvider(
                staging_dir=str(Path(tmp) / "staging"),
                arch_root=str(Path(tmp) / "arch"),
                tradlog2_root=str(Path(tmp) / "trad"),
            )
            status = provider.poll_tradlog2(mrn, date_hint="260218")
            self.assertIsNotNone(status)
            assert status is not None
            self.assertTrue(status.found)
            self.assertEqual(status.message_type, "IE599")

    def test_derive_mrn_from_lrn(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            date_dir = Path(tmp) / "trad" / "260218"
            date_dir.mkdir(parents=True, exist_ok=True)
            lrn = "26L3033176425109849"
            mrn = "26LTKA10009BA511B1"
            f = date_dir / "resp_IE599_any.xml"
            f.write_text(f"<IE599><Declaration><lrn>{lrn}</lrn><mrn>{mrn}</mrn></Declaration></IE599>", encoding="utf-8")

            provider = AvildaProvider(
                staging_dir=str(Path(tmp) / "staging"),
                arch_root=str(Path(tmp) / "arch"),
                tradlog2_root=str(Path(tmp) / "trad"),
            )
            resolved = provider.derive_mrn_from_lrn(lrn, date_hint="260218")
            self.assertIsNotNone(resolved)
            assert resolved is not None
            resolved_mrn, status = resolved
            self.assertEqual(resolved_mrn, mrn)
            self.assertTrue(status.found)


if __name__ == "__main__":
    unittest.main()
