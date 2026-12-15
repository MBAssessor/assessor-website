from __future__ import annotations

import json
import sys
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import app.db.session as session_mod  # noqa: E402
from app.api.v1.endpoints import ops  # noqa: E402


class ReadinessResponseTests(unittest.TestCase):
    def _readiness(self, ok: bool, details: dict):
        with patch.object(
            session_mod,
            "SessionLocal",
            side_effect=lambda: nullcontext("test-db"),
        ), patch.object(
            ops,
            "run_readiness_checks",
            return_value=(ok, details),
        ) as checks:
            response = ops.public_readiness()

        checks.assert_called_once_with("test-db")
        return response

    def test_ready_response_omits_internal_diagnostics(self) -> None:
        response = self._readiness(
            True,
            {
                "storage": {"ok": True, "path": "/srv/assessor/storage/runtime"},
                "imap_poller": {
                    "ok": True,
                    "last_heartbeat": "2026-12-14T21:00:00Z",
                    "age_seconds": 3,
                    "status": "running",
                },
            },
        )

        self.assertEqual(response, {"status": "ready"})

    def test_not_ready_response_omits_raw_errors_and_keeps_503(self) -> None:
        response = self._readiness(
            False,
            {
                "db": {
                    "ok": False,
                    "reason": "connection failed for postgresql://internal-db/assessor",
                },
                "storage": {
                    "ok": False,
                    "reason": "permission denied: /srv/assessor/storage/runtime",
                },
                "imap_poller": {
                    "ok": False,
                    "reason": "worker state unavailable",
                },
            },
        )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(json.loads(response.body), {"status": "not_ready"})


if __name__ == "__main__":
    unittest.main()
