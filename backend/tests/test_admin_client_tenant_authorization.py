import ast
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.core import client_resource_access


ENDPOINTS = Path(__file__).resolve().parents[1] / "app/api/v1/endpoints"


def _function_source(filename: str, function_name: str) -> str:
    tree = ast.parse((ENDPOINTS / filename).read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            return ast.unparse(node)
    raise AssertionError(f"{function_name} not found in {filename}")


def _actor(role: str, *, client_id: int = 1) -> SimpleNamespace:
    return SimpleNamespace(
        id=10,
        client_id=client_id,
        email="staff@example.invalid",
        is_active=True,
        role=SimpleNamespace(name=role),
    )


class _ClientLookup:
    def get(self, _model, client_id):
        return object() if client_id in {1, 2} else None


class ClientResourcePolicyTests(unittest.TestCase):
    def test_tenant_staff_retain_own_client_access(self):
        db = _ClientLookup()
        with patch.object(client_resource_access, "is_designated_global_mb_admin", return_value=False):
            self.assertTrue(client_resource_access.can_access_client(
                _actor("manager"), 1, staff_only=True, db=db
            ))
            self.assertTrue(client_resource_access.can_access_client(
                _actor("admin"), 1, staff_only=True, db=db
            ))

    def test_tenant_staff_cannot_cross_clients(self):
        db = _ClientLookup()
        with patch.object(client_resource_access, "is_designated_global_mb_admin", return_value=False):
            self.assertFalse(client_resource_access.can_access_client(
                _actor("manager"), 2, staff_only=True, db=db
            ))
            self.assertFalse(client_resource_access.can_access_client(
                _actor("admin"), 2, staff_only=True, db=db
            ))

    def test_designated_admin_retains_global_access(self):
        with patch.object(client_resource_access, "is_designated_global_mb_admin", return_value=True):
            self.assertTrue(client_resource_access.can_access_client(
                _actor("admin"), 2, staff_only=True, db=_ClientLookup()
            ))


class AdminClientRoutePolicyTests(unittest.TestCase):
    def test_list_routes_scope_non_global_staff(self):
        routes = (
            ("admin_clients.py", "admin_list_clients", "Client.id == current_user.client_id"),
            (
                "admin_client_contacts.py",
                "admin_list_client_contacts",
                "ClientContact.client_id == current_user.client_id",
            ),
            (
                "admin_client_emails.py",
                "admin_list_client_emails",
                "ClientEmail.client_id == current_user.client_id",
            ),
        )
        for filename, function_name, owner_predicate in routes:
            with self.subTest(route=function_name):
                source = _function_source(filename, function_name)
                self.assertIn("can_access_client", source)
                self.assertIn("not is_designated_global_mb_admin(current_user)", source)
                self.assertIn(owner_predicate, source)

    def test_child_list_filters_require_target_access(self):
        routes = (
            ("admin_client_contacts.py", "admin_list_client_contacts"),
            ("admin_client_emails.py", "admin_list_client_emails"),
        )
        for filename, function_name in routes:
            with self.subTest(route=function_name):
                source = _function_source(filename, function_name)
                target_check = "can_access_client(current_user, client_id, staff_only=True, db=db)"
                self.assertIn(target_check, source)
                self.assertLess(source.index(target_check), source.index("rows = db.execute"))
                self.assertIn("status_code=404", source)

    def test_create_routes_authorize_before_inserting(self):
        client_source = _function_source("admin_clients.py", "admin_create_client")
        self.assertIn("not is_designated_global_mb_admin(current_user)", client_source)
        self.assertLess(client_source.index("is_designated_global_mb_admin"), client_source.index("db.add(c)"))

        child_routes = (
            ("admin_client_contacts.py", "admin_create_client_contact"),
            ("admin_client_emails.py", "admin_create_client_email"),
        )
        for filename, function_name in child_routes:
            with self.subTest(route=function_name):
                source = _function_source(filename, function_name)
                target_check = "can_access_client(current_user, payload.client_id, staff_only=True, db=db)"
                self.assertIn(target_check, source)
                self.assertLess(source.index(target_check), source.index("db.add(row)"))
                self.assertIn("status_code=404", source)

    def test_patch_routes_bind_rows_to_tenants(self):
        routes = (
            (
                "admin_clients.py",
                "admin_update_client",
                "Client.id == current_user.client_id",
                "c.id",
            ),
            (
                "admin_client_contacts.py",
                "admin_patch_client_contact",
                "ClientContact.client_id == current_user.client_id",
                "row.client_id",
            ),
            (
                "admin_client_emails.py",
                "admin_patch_client_email",
                "ClientEmail.client_id == current_user.client_id",
                "row.client_id",
            ),
        )
        for filename, function_name, owner_predicate, target in routes:
            with self.subTest(route=function_name):
                source = _function_source(filename, function_name)
                target_check = f"can_access_client(current_user, {target}, staff_only=True, db=db)"
                self.assertIn(owner_predicate, source)
                self.assertIn(target_check, source)
                self.assertLess(source.index(target_check), source.index("db.commit()"))
                self.assertIn("status_code=404", source)


if __name__ == "__main__":
    unittest.main()
