import ast
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from app.api.v1.endpoints import agent, orders
from app.models.client import Client


def _manager(client_id=7):
    return SimpleNamespace(id=11, role=SimpleNamespace(name='manager'), client_id=client_id, is_active=True)


def test_device_scope_allows_own_tenant_only():
    db = Mock()
    db.get.return_value = object()
    db.execute.return_value.mappings.return_value.first.return_value = {'id': 42, 'client_id': 7}
    assert agent._ensure_device_scope_or_404(db, device_id=42, current_user=_manager())['id'] == 42
    db.get.assert_called_with(Client, 7)
    with pytest.raises(HTTPException) as denied:
        agent._ensure_device_scope_or_404(db, device_id=42, current_user=_manager(8))
    assert denied.value.status_code == 404


def test_manager_device_listing_binds_own_client():
    db = Mock()
    db.get.return_value = object()
    db.execute.return_value.mappings.return_value.all.return_value = []
    assert agent.list_agent_devices(None, db, _manager()) == []
    statement, params = db.execute.call_args.args
    assert 'client_id = :client_id' in str(statement)
    assert params == {'client_id': 7}
    db.execute.reset_mock()
    assert agent.list_agent_devices(8, db, _manager()) == []
    db.execute.assert_not_called()


def test_validation_report_mounts_only_the_authorized_route():
    # Inspect the top-level mount separately from unrelated endpoints and their configuration.
    root_router = Path(orders.__file__).resolve().parents[1] / 'router.py'
    syntax = ast.parse(root_router.read_text(encoding='utf-8-sig'))
    mounted_routers = [
        ast.unparse(node.args[0]) for node in ast.walk(syntax)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        and node.func.attr == 'include_router' and node.args
    ]
    assert 'orders.router' in mounted_routers
    assert 'validation_reports.router' not in mounted_routers
    routes = [route for route in orders.router.routes if route.path.endswith('/validation_reports')]
    assert [(route.path, route.endpoint) for route in routes] == [
        ('/orders/{order_id}/validation_reports', orders.get_validation_reports),
    ]
    assert any(dep.call is orders.require_accessible_order for dep in routes[0].dependant.dependencies)
