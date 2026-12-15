from inspect import signature
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import HTTPException

from app.api.v1.endpoints import orders


class _ScalarResult:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class _CapturingDb:
    def __init__(self, value):
        self.value = value
        self.statements = []

    def execute(self, statement):
        self.statements.append(statement)
        return _ScalarResult(self.value)

    def get(self, model, identity):
        return SimpleNamespace(id=identity)


def _actor(role="manager", client_id=7):
    return SimpleNamespace(
        id=11,
        client_id=client_id,
        email="manager@example.test",
        is_active=True,
        role=SimpleNamespace(name=role),
    )


class OrderDeclarationTenantAccessTests(unittest.TestCase):
    def test_order_dependency_scopes_manager_query_to_own_client(self):
        order = SimpleNamespace(id=42, client_id=7)
        db = _CapturingDb(order)

        self.assertIs(orders.require_accessible_order(42, db, _actor()), order)
        statement = str(db.statements[0])
        self.assertIn("orders.id =", statement)
        self.assertIn("orders.client_id =", statement)

    def test_order_dependency_hides_inaccessible_identifier(self):
        db = _CapturingDb(None)

        with self.assertRaises(HTTPException) as caught:
            orders.require_accessible_order(99, db, _actor())

        self.assertEqual(caught.exception.status_code, 404)
        self.assertEqual(caught.exception.detail, "Order not found")

    def test_declaration_dependency_binds_tenant_and_parent_order(self):
        declaration = SimpleNamespace(id=52, order_id=42, client_id=7)
        db = _CapturingDb(declaration)

        self.assertIs(orders.require_accessible_declaration(52, db, _actor()), declaration)
        statement = str(db.statements[0])
        self.assertIn("JOIN orders ON orders.id = declarations.order_id", statement)
        self.assertIn("declarations.client_id = orders.client_id", statement)
        self.assertIn("declarations.client_id =", statement)
        self.assertIn("orders.client_id =", statement)

    def test_designated_global_admin_keeps_cross_tenant_access(self):
        foreign_order = SimpleNamespace(id=42, client_id=8)
        db = _CapturingDb(foreign_order)
        actor = _actor(role="admin", client_id=7)

        with patch.object(orders, "is_designated_global_mb_admin", return_value=True), patch.object(
            orders, "can_access_client", return_value=True
        ):
            self.assertIs(orders.require_accessible_order(42, db, actor), foreign_order)

        self.assertNotIn("orders.client_id =", str(db.statements[0]))

    def test_every_identifier_route_uses_tenant_dependency(self):
        protected = 0
        for route in orders.router.routes:
            path = getattr(route, "path", "")
            expected = None
            if "{order_id}" in path:
                expected = orders.require_accessible_order
            elif "{declaration_id}" in path:
                expected = orders.require_accessible_declaration
            if expected is None:
                continue
            dependencies = {
                getattr(parameter.default, "dependency", None)
                for parameter in signature(route.endpoint).parameters.values()
            }
            self.assertIn(expected, dependencies, path)
            protected += 1
        self.assertGreater(protected, 20)

    def test_submit_arm_requires_designated_global_admin(self):
        actor = _actor(role="admin")
        with patch.object(orders, "is_designated_global_mb_admin", return_value=False):
            with self.assertRaises(HTTPException) as caught:
                orders.require_designated_global_admin(actor)
        self.assertEqual(caught.exception.status_code, 403)

        with patch.object(orders, "is_designated_global_mb_admin", return_value=True):
            self.assertIs(orders.require_designated_global_admin(actor), actor)

        protected = 0
        for route in orders.router.routes:
            if getattr(route, "path", "") != "/admin/system/submit_arm_state":
                continue
            dependency = signature(route.endpoint).parameters["current_user"].default
            self.assertIs(dependency.dependency, orders.require_designated_global_admin)
            protected += 1
        self.assertEqual(protected, 2)


if __name__ == "__main__":
    unittest.main()
