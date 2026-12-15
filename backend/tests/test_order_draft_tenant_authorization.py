import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
from starlette.requests import Request

from app.api.v1.endpoints import order_drafts as routes
from app.domain.drafts import service
from app.models.client import Client
from app.models.inbound_message import InboundMessage
from app.models.order_draft import OrderDraft
from app.models.user import User


def _actor(*, user_id=1, client_id=1):
    return SimpleNamespace(
        id=user_id,
        client_id=client_id,
        is_active=True,
        role=SimpleNamespace(name="manager"),
    )


def _request():
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/admin/order_drafts",
            "headers": [],
            "client": ("127.0.0.1", 12345),
        }
    )


class _PolicySession:
    def __init__(self, actor, *, clients=(1, 2), inbound=None, draft=None):
        self.actor = actor
        self.clients = set(clients)
        self.inbound = inbound
        self.draft = draft

    def get(self, model, identity):
        if model is User:
            return self.actor if identity == self.actor.id else None
        if model is Client:
            return SimpleNamespace(id=identity) if identity in self.clients else None
        if model is InboundMessage:
            return self.inbound if self.inbound is not None and identity == self.inbound.id else None
        return None

    def scalar(self, query):
        return self.draft

    def scalars(self, query):
        return iter(())


class _Query:
    def __init__(self, *, first=None, all_rows=()):
        self.first_row = first
        self.all_rows = list(all_rows)

    def filter(self, *args):
        return self

    def with_for_update(self):
        return self

    def limit(self, value):
        return self

    def first(self):
        return self.first_row

    def all(self):
        return self.all_rows


class _InboundReplacementSession:
    def __init__(self, inbound, existing):
        self.inbound = inbound
        self.existing = existing
        self.deleted = []

    def query(self, model):
        if model is InboundMessage:
            return _Query(first=self.inbound)
        if model is OrderDraft:
            return _Query(all_rows=[self.existing])
        raise AssertionError(f"unexpected query: {model}")

    def delete(self, row):
        self.deleted.append(row)


class OrderDraftTenantAuthorizationTests(unittest.TestCase):
    def test_empty_creation_denies_foreign_client_before_service(self):
        actor = _actor(client_id=1)
        db = _PolicySession(actor)
        with patch.object(routes, "create_empty_draft") as create:
            with self.assertRaises(HTTPException) as exc:
                routes.admin_create_empty_order_draft(
                    routes.CreateDraftIn(client_id=2),
                    _request(),
                    db,
                    actor,
                )
        self.assertEqual(exc.exception.status_code, 404)
        create.assert_not_called()

    def test_empty_creation_preserves_own_client(self):
        actor = _actor(client_id=1)
        db = _PolicySession(actor)
        with patch.object(routes, "create_empty_draft", return_value=17) as create, patch.object(
            routes, "log_event"
        ):
            result = routes.admin_create_empty_order_draft(
                routes.CreateDraftIn(client_id=1),
                _request(),
                db,
                actor,
            )
        self.assertEqual(result.draft_id, 17)
        create.assert_called_once_with(client_id=1, actor_user_id=1)

    def test_inbound_creation_denies_foreign_message_before_service(self):
        actor = _actor(client_id=1)
        inbound = SimpleNamespace(id=9, client_id=2, order_id=None)
        db = _PolicySession(actor, inbound=inbound)
        with patch.object(routes, "create_draft_from_inbound") as create:
            with self.assertRaises(HTTPException) as exc:
                routes.admin_create_order_draft_from_inbound(
                    9,
                    routes.DraftFromInboundIn(force_recreate=True),
                    _request(),
                    db,
                    actor,
                )
        self.assertEqual(exc.exception.status_code, 404)
        create.assert_not_called()

    def test_shared_mutation_gate_hides_foreign_draft(self):
        actor = _actor(client_id=1)
        foreign = SimpleNamespace(
            id=8,
            extracted_data={"client_id": 2},
            inbound_message_id=None,
            order_id=None,
        )
        db = _PolicySession(actor, draft=foreign)
        with self.assertRaises(HTTPException) as exc:
            routes._require_owned_draft(
                db,
                foreign.id,
                actor,
                not_found_detail="Draft not found",
            )
        self.assertEqual(exc.exception.status_code, 404)

    def test_service_authorization_accepts_only_bound_owner(self):
        actor = _actor(client_id=1)
        db = _PolicySession(actor)
        own = SimpleNamespace(
            id=7,
            extracted_data={"client_id": 1},
            inbound_message_id=None,
            order_id=None,
        )
        foreign = SimpleNamespace(
            id=8,
            extracted_data={"client_id": 2},
            inbound_message_id=None,
            order_id=None,
        )
        self.assertEqual(
            service._require_authorized_draft(
                db,
                draft=own,
                actor_user_id=1,
                authorized_client_id=1,
                docs=[],
            ),
            1,
        )
        with self.assertRaisesRegex(service.DraftPreconditionError, "draft_resource_access_denied"):
            service._require_authorized_draft(
                db,
                draft=foreign,
                actor_user_id=1,
                authorized_client_id=2,
                docs=[],
            )
        with patch.object(service, "require_draft_resource", return_value=2):
            with self.assertRaisesRegex(service.DraftPreconditionError, "draft_resource_access_denied"):
                service._require_authorized_draft(
                    db,
                    draft=foreign,
                    actor_user_id=1,
                    authorized_client_id=1,
                    docs=[],
                )

    def test_force_recreate_never_deletes_mismatched_owner(self):
        inbound = SimpleNamespace(id=9, client_id=1, order_id=None)
        foreign_draft = SimpleNamespace(
            id=12,
            extracted_data={"client_id": 2},
            inbound_message_id=9,
            order_id=None,
        )
        db = _InboundReplacementSession(inbound, foreign_draft)
        with self.assertRaisesRegex(service.DraftPreconditionError, "inbound_draft_owner_mismatch"):
            service._create_draft_from_inbound(
                db,
                inbound_message_id=9,
                force_recreate=True,
                authorized_client_id=1,
            )
        self.assertEqual(db.deleted, [])


if __name__ == "__main__":
    unittest.main()
