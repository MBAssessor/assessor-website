import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import HTTPException

from app.api.v1.endpoints import admin_inbound_messages as api
from app.core.client_resource_access import ResourceOwnershipError
from app.schemas.inbound_message import InboundMessageAssignIn, InboundMessageStatusUpdateIn


class AdminInboundMessageAuthorizationTests(unittest.TestCase):
    @staticmethod
    def actor(client_id=1):
        return SimpleNamespace(
            id=10,
            client_id=client_id,
            email="manager@example.invalid",
            is_active=True,
            role=SimpleNamespace(name="manager"),
        )

    def test_mutation_routes_share_current_owner_gate(self):
        db = Mock()
        actor = self.actor()
        request = Mock()
        calls = (
            lambda: api.admin_update_inbound_message_status(
                7, InboundMessageStatusUpdateIn(status="closed"), request, db, actor
            ),
            lambda: api.admin_assign_suggested_contact(7, request, db, actor),
            lambda: api.admin_create_order_from_inbound(7, request, db, actor),
            lambda: api.admin_assign_inbound_message(
                7, InboundMessageAssignIn(client_id=1), request, db, actor
            ),
            lambda: api.admin_auto_assign_inbound_message_by_email(7, request, db, actor),
        )

        for call in calls:
            with self.subTest(route=call):
                denied = HTTPException(status_code=404, detail="Inbound message not found")
                with patch.object(api, "_load_inbound_for_mutation", side_effect=denied):
                    with self.assertRaises(HTTPException) as exc:
                        call()
                self.assertEqual(exc.exception.status_code, 404)
        db.commit.assert_not_called()

    def test_foreign_and_unassigned_messages_require_authority(self):
        db = Mock()
        result = db.execute.return_value
        actor = self.actor()
        foreign = SimpleNamespace(id=7, client_id=2, order_id=None)
        result.scalar_one_or_none.return_value = foreign

        with patch.object(
            api,
            "require_inbound_resource",
            side_effect=ResourceOwnershipError("inbound_resource_access_denied"),
        ):
            with self.assertRaises(HTTPException) as exc:
                api._load_inbound_for_mutation(db, 7, actor)
        self.assertEqual(exc.exception.status_code, 404)

        unassigned = SimpleNamespace(id=8, client_id=None, order_id=None)
        result.scalar_one_or_none.return_value = unassigned
        with patch.object(api, "is_designated_global_mb_admin", return_value=False):
            with self.assertRaises(HTTPException) as exc:
                api._load_inbound_for_mutation(db, 8, actor)
        self.assertEqual(exc.exception.status_code, 404)

        with patch.object(api, "is_designated_global_mb_admin", return_value=True):
            self.assertIs(api._load_inbound_for_mutation(db, 8, actor), unassigned)

    def test_destination_and_stable_client_guards(self):
        db = Mock()
        actor = self.actor()
        with patch.object(api, "can_access_client", return_value=False):
            with self.assertRaises(HTTPException) as exc:
                api._require_inbound_destination(db, actor, 2, "Client not found")
        self.assertEqual(exc.exception.status_code, 404)

        with patch.object(api, "can_access_client", return_value=True):
            api._require_inbound_destination(db, actor, 1, "Client not found")

        api._require_stable_inbound_client(SimpleNamespace(client_id=None), 1)
        api._require_stable_inbound_client(SimpleNamespace(client_id=1), 1)
        with self.assertRaises(HTTPException) as exc:
            api._require_stable_inbound_client(SimpleNamespace(client_id=2), 1)
        self.assertEqual(exc.exception.status_code, 409)

    def test_same_tenant_assignment_preserves_existing_workflow(self):
        db = Mock()
        actor = self.actor()
        message = SimpleNamespace(client_id=1, order_id=None, status="new")

        with patch.object(api, "_load_inbound_for_mutation", return_value=message), patch.object(
            api, "_require_inbound_destination"
        ) as destination, patch.object(api, "log_event"):
            result = api.admin_assign_inbound_message(
                7, InboundMessageAssignIn(client_id=1), Mock(), db, actor
            )

        self.assertIs(result, message)
        self.assertEqual((message.client_id, message.order_id, message.status), (1, None, "new"))
        destination.assert_called_once_with(db, actor, 1, "Client not found")
        db.commit.assert_called_once_with()
        db.refresh.assert_called_once_with(message)

    def test_first_client_binding_preserves_unassigned_workflow(self):
        db = Mock()
        actor = self.actor()
        message = SimpleNamespace(client_id=None, order_id=None, status="unassigned")

        with patch.object(api, "_load_inbound_for_mutation", return_value=message), patch.object(
            api, "_require_inbound_destination"
        ), patch.object(api, "_log_inbound_status_change") as status_log, patch.object(
            api, "log_event"
        ):
            result = api.admin_assign_inbound_message(
                8, InboundMessageAssignIn(client_id=1), Mock(), db, actor
            )

        self.assertIs(result, message)
        self.assertEqual((message.client_id, message.order_id, message.status), (1, None, "new"))
        status_log.assert_called_once()
        db.commit.assert_called_once_with()
        db.refresh.assert_called_once_with(message)

    def test_reassignment_stops_before_write(self):
        db = Mock()
        actor = self.actor()
        message = SimpleNamespace(client_id=2, order_id=None, status="new")

        with patch.object(api, "_load_inbound_for_mutation", return_value=message), patch.object(
            api, "_require_inbound_destination"
        ):
            with self.assertRaises(HTTPException) as exc:
                api.admin_assign_inbound_message(
                    7, InboundMessageAssignIn(client_id=1), Mock(), db, actor
                )

        self.assertEqual(exc.exception.status_code, 409)
        self.assertEqual(message.client_id, 2)
        db.add.assert_not_called()
        db.commit.assert_not_called()


if __name__ == "__main__":
    unittest.main()
