from __future__ import annotations

import unittest
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.api.v1.endpoints.admin_metrics import _should_warn_failed, _should_warn_lrn


class TestAdminMetricsHelpers(unittest.TestCase):
    def test_should_warn_failed_threshold(self) -> None:
        self.assertFalse(_should_warn_failed(10, 10))
        self.assertTrue(_should_warn_failed(11, 10))

    def test_should_warn_lrn_threshold(self) -> None:
        self.assertFalse(_should_warn_lrn(90000, 90000))
        self.assertTrue(_should_warn_lrn(90001, 90000))


if __name__ == "__main__":
    unittest.main()
