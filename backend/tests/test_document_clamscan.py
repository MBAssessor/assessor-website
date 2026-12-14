"""Synthetic CLI responses only; no actual antivirus or network process."""
from datetime import datetime, timedelta, timezone
import io
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

from app.services import document_scanner as selector
from app.services import em_archive_scanner as archive
from app.services.document_clamscan import DocumentClamscanScanner, MAX_DOCUMENT_BYTES
from app.services.document_pipeline import MAX_FILE_BYTES


NOW = datetime(2026, 10, 25, 12, tzinfo=timezone.utc)


def response(output=b"stdin: OK\n", code=0):
    return SimpleNamespace(returncode=code, stdout=output, stderr=b"")


def probe(age=1):
    return response(("ClamAV 1.4.6/28164/" +
                     (NOW-timedelta(days=age)).strftime("%a %b %d %H:%M:%S %Y") + "\n").encode())


class DocumentClamscanTests(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).absolute().parent
        self.scanner = DocumentClamscanScanner(executable=str(root / "trusted-clamscan"),
                                               database_dir=str(root / "private-db"))
        self.snapshot = self.enterContext(patch.object(self.scanner, "_path_snapshot", return_value=("safe",)))
        self.run = self.enterContext(patch.object(archive.subprocess, "run"))
        clock = self.enterContext(patch.object(archive, "datetime", wraps=datetime))
        clock.now.return_value = NOW
        self.run.side_effect = [probe(), response()]

    def test_binary_and_office_container_are_scanned_as_exact_bytes(self):
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w") as z:
            z.writestr("xl/workbook.xml", "<workbook/>")
        for data in (b"\x89PNG\r\n\x1a\n\xff\x00", output.getvalue(), b"plain text"):
            self.run.reset_mock(side_effect=True)
            self.run.side_effect = [probe(), response()]
            self.assertEqual("CLEAN", self.scanner.scan(data).status)
            self.assertEqual(data, self.run.call_args.kwargs["input"])
            self.assertFalse(self.run.call_args.kwargs["shell"])
            self.assertIn("--alert-exceeds-max=yes", self.run.call_args.args[0])

    def test_document_bound_matches_upload_and_accepts_25_mib(self):
        self.assertEqual(MAX_FILE_BYTES, MAX_DOCUMENT_BYTES)
        data = b"\x00" * MAX_DOCUMENT_BYTES
        self.assertEqual("CLEAN", self.scanner.scan(data).status)
        self.assertEqual(data, self.run.call_args.kwargs["input"])

    def test_oversize_empty_and_nonbytes_never_start_process(self):
        for data in (b"", "text", bytearray(b"x"), None, b"x" * (MAX_DOCUMENT_BYTES + 1)):
            self.run.reset_mock(side_effect=True)
            self.assertEqual("scanner_input_invalid", self.scanner.scan(data).error)
            self.run.assert_not_called()

    def test_archive_retains_xml_pdf_and_eight_mib_bound(self):
        original = archive.ClamscanScanner(executable=str(self.scanner.executable),
                                           database_dir=str(self.scanner.database_dir))
        with patch.object(original, "_path_snapshot", return_value=("safe",)):
            for data in (b"PK\x03\x04\x00", b"\xff\x00", b"plain text", b"<" + b" " * archive.MAX_BYTES):
                self.run.reset_mock(side_effect=True)
                self.assertEqual("scanner_input_invalid", original.scan(data).error)
                self.run.assert_not_called()
            for data in (b"<Synthetic/>", b"%PDF-1.7\nSynthetic"):
                self.run.side_effect = [probe(), response()]
                self.assertEqual("CLEAN", original.scan(data).status)

    def test_inherited_stale_changed_or_untrusted_database_blocks(self):
        self.run.side_effect = [probe(age=7)]
        self.assertEqual("scanner_database_stale", self.scanner.scan(b"\xff").error)
        self.assertEqual(1, self.run.call_count)
        self.run.reset_mock(side_effect=True)
        self.run.side_effect = [probe(), response()]
        self.snapshot.side_effect = [("a",), ("a",), ("b",)]
        self.assertEqual("scanner_database_changed", self.scanner.scan(b"\xff").error)
        self.run.reset_mock(side_effect=True)
        self.snapshot.side_effect = ValueError("untrusted")
        self.assertEqual("scanner_unavailable", self.scanner.scan(b"\xff").error)
        self.run.assert_not_called()
        self.assertIs(DocumentClamscanScanner._inspect, archive.ClamscanScanner._inspect)
        self.assertIs(DocumentClamscanScanner._run, archive.ClamscanScanner._run)

    def test_selector_default_clamd_explicit_cli_off_unknown_and_missing_database(self):
        for env in ({}, {"DOCUMENT_SCANNER": "clamd"}):
            with patch.dict(os.environ, env, clear=True):
                self.assertIsInstance(selector.configured_scanner(), selector.ClamdScanner)
        for env in ({"DOCUMENT_SCANNER": ""}, {"DOCUMENT_SCANNER": "off"},
                    {"DOCUMENT_SCANNER": "unknown"}, {"DOCUMENT_SCANNER": "clamscan"}):
            with patch.dict(os.environ, env, clear=True):
                self.assertEqual("FAILED", selector.configured_scanner().scan(b"abc").status)
        with patch.dict(os.environ, {"DOCUMENT_SCANNER": "clamscan", "DOCUMENT_CLAM_DATABASE": "/private/db"}, clear=True):
            with patch("app.services.document_clamscan.DocumentClamscanScanner") as constructor:
                self.assertIs(selector.configured_scanner(), constructor.return_value)
                constructor.assert_called_once_with(executable="/usr/bin/clamscan", database_dir="/private/db")
        with patch.dict(os.environ, {"DOCUMENT_SCANNER": "clamscan", "DOCUMENT_CLAM_DATABASE": "relative-db"}, clear=True):
            self.assertEqual("FAILED", selector.configured_scanner().scan(b"abc").status)

    def test_archive_clamd_selector_does_not_inherit_document_cli_selection(self):
        with patch.dict(os.environ, {"EM_ARCHIVE_SCANNER": "clamd", "DOCUMENT_SCANNER": "clamscan",
                                    "DOCUMENT_CLAM_DATABASE": "/private/db"}, clear=True):
            self.assertIsInstance(archive.configured_scanner(), selector.ClamdScanner)


if __name__ == "__main__":
    unittest.main()
