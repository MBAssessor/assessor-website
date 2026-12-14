from __future__ import annotations

import unittest
from pathlib import Path
import sys

from fastapi import HTTPException

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.em_vartai_direct_provider import EmVartaiDirectProvider


class TestEmVartaiProviderBlocked(unittest.TestCase):
    def test_validate_blocked_maps_to_422_and_audits(self) -> None:
        provider = EmVartaiDirectProvider()
        events: list[tuple[str, dict]] = []

        def audit(event_type: str, meta: dict) -> None:
            events.append((event_type, meta))

        with self.assertRaises(HTTPException) as ctx:
            try:
                provider.validate("<xml/>", schema_profile="ie513", audit=audit)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc))

        self.assertEqual(ctx.exception.status_code, 422)
        self.assertEqual(ctx.exception.detail, "EM-VARTAI direct validate blocked: test onboarding required")
        names = [name for name, _ in events]
        self.assertIn("EMV_VALIDATE_REQUESTED", names)
        self.assertIn("EMV_VALIDATE_BLOCKED", names)

    def test_submit_blocked_audits(self) -> None:
        provider = EmVartaiDirectProvider()
        events: list[tuple[str, dict]] = []

        def audit(event_type: str, meta: dict) -> None:
            events.append((event_type, meta))

        with self.assertRaises(ValueError):
            provider.submit(b"<xml/>", correlation_hint="42", audit=audit)

        names = [name for name, _ in events]
        self.assertIn("EMV_SESSION_REQUESTED", names)
        self.assertIn("EMV_SUBMIT_BLOCKED", names)


if __name__ == "__main__":
    unittest.main()
