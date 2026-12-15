from __future__ import annotations

import csv
from datetime import datetime
import io
import json
import unittest
from pathlib import Path
import sys
from types import SimpleNamespace

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.api.v1.endpoints import admin_audit_export


class TestAdminAuditExportHelpers(unittest.TestCase):
    @staticmethod
    def _audit_row(user_agent: str) -> SimpleNamespace:
        return SimpleNamespace(
            id=1,
            ts_utc=datetime(2026, 1, 2, 3, 4, 5),
            event_type="auth.me",
            client_id=2,
            user_id=3,
            ip="192.0.2.1",
            user_agent=user_agent,
            meta_json='{"safe":"ok"}',
        )

    def test_csv_export_neutralizes_formula_and_control_prefixes(self) -> None:
        dangerous_values = (
            '=WEBSERVICE("https://attacker.invalid")',
            "+1+1",
            "-1+1",
            "@SUM(1,1)",
            "\t=WEBSERVICE(\"https://attacker.invalid\")",
            "\r=WEBSERVICE(\"https://attacker.invalid\")",
        )

        for user_agent in dangerous_values:
            with self.subTest(user_agent=user_agent):
                exported = b"".join(
                    admin_audit_export._csv_iterator([self._audit_row(user_agent)])
                ).decode("utf-8")
                rows = list(csv.DictReader(io.StringIO(exported, newline=""), delimiter=";"))

                self.assertEqual(rows[0]["user_agent"], "'" + user_agent)

    def test_csv_export_preserves_ordinary_values(self) -> None:
        user_agent = "Mozilla/5.0"
        exported = b"".join(
            admin_audit_export._csv_iterator([self._audit_row(user_agent)])
        ).decode("utf-8")
        rows = list(csv.DictReader(io.StringIO(exported, newline=""), delimiter=";"))

        self.assertEqual(rows[0]["user_agent"], user_agent)
        self.assertEqual(rows[0]["event_type"], "auth.me")
        self.assertEqual(json.loads(rows[0]["meta_json"]), {"safe": "ok"})

    def test_ndjson_export_preserves_formula_like_text(self) -> None:
        user_agent = '=WEBSERVICE("https://attacker.invalid")'
        exported = b"".join(
            admin_audit_export._ndjson_iterator([self._audit_row(user_agent)])
        ).decode("utf-8")

        self.assertEqual(json.loads(exported)["user_agent"], user_agent)

    def test_sanitize_meta_removes_sensitive_keys(self) -> None:
        raw = {
            "safe": "ok",
            "email_body": "remove",
            "nested": {
                "attachment_content": "remove",
                "keep": "value",
            },
        }

        sanitized = admin_audit_export._sanitize_meta(raw)

        self.assertIn("safe", sanitized)
        self.assertNotIn("email_body", sanitized)
        self.assertIn("nested", sanitized)
        self.assertNotIn("attachment_content", sanitized["nested"])
        self.assertEqual(sanitized["nested"]["keep"], "value")

    def test_parse_meta_json_handles_invalid_json(self) -> None:
        parsed = admin_audit_export._parse_meta_json("{bad")
        self.assertIsInstance(parsed, dict)
        self.assertTrue(parsed.get("_invalid_json"))

    def test_parse_meta_json_truncates_long_strings(self) -> None:
        payload = '{"note":"' + ("x" * 2500) + '"}'
        parsed = admin_audit_export._parse_meta_json(payload)
        self.assertIsInstance(parsed, dict)
        note = parsed.get("note", "")
        self.assertTrue(isinstance(note, str))
        self.assertIn("...(truncated)", note)


if __name__ == "__main__":
    unittest.main()
