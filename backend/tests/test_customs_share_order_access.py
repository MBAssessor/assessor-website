from inspect import signature

import pytest

from app.api.v1.endpoints import orders


@pytest.mark.parametrize('endpoint_name', [
    'attach_tradlog2_ie599_as_document',
    'attach_arch01summary_validate_as_document',
    'fetch_tradlog2_by_mrn',
])
def test_customs_share_route_requires_shared_order_authorization(endpoint_name):
    endpoint = getattr(orders, endpoint_name)
    route = next(route for route in orders.router.routes if route.endpoint is endpoint)
    assert signature(endpoint).parameters['order'].default.dependency is orders.require_accessible_order
    assert any(dep.call is orders.require_accessible_order for dep in route.dependant.dependencies)
