from __future__ import annotations

import unittest
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.api.v1.endpoints import admin_audit_export


class TestAdminAuditExportHelpers(unittest.TestCase):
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
