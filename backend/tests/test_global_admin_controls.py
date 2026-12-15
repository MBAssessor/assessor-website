from __future__ import annotations

import inspect
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.api.v1.endpoints import admin_imap_mailboxes, admin_integrations
from app.core.deps import require_designated_global_mb_admin


class TestGlobalAdminControls(unittest.TestCase):
    def test_non_designated_user_is_forbidden(self) -> None:
        actor = SimpleNamespace(id=17, client_id=4, is_active=True)

        with patch("app.core.deps.is_designated_global_mb_admin", return_value=False):
            with self.assertRaises(HTTPException) as raised:
                require_designated_global_mb_admin(actor)

        self.assertEqual(raised.exception.status_code, 403)
        self.assertEqual(raised.exception.detail, "Forbidden")

    def test_designated_admin_is_preserved(self) -> None:
        actor = SimpleNamespace(id=1, client_id=1, is_active=True)

        with patch("app.core.deps.is_designated_global_mb_admin", return_value=True):
            authorized = require_designated_global_mb_admin(actor)

        self.assertIs(authorized, actor)

    def test_global_routes_use_designated_admin_dependency(self) -> None:
        endpoints = (
            admin_integrations.admin_list_integration_modules,
            admin_integrations.admin_get_integration_module,
            admin_integrations.admin_update_integration_module,
            admin_imap_mailboxes.admin_list_imap_mailboxes,
            admin_imap_mailboxes.admin_patch_imap_mailbox,
        )

        for endpoint in endpoints:
            with self.subTest(endpoint=endpoint.__name__):
                dependency = inspect.signature(endpoint).parameters[
                    "current_user"
                ].default
                self.assertIs(dependency.dependency, require_designated_global_mb_admin)


if __name__ == "__main__":
    unittest.main()
