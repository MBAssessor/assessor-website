from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from fastapi import HTTPException

from app.api.admin import order_submissions
from app.api.v1.endpoints import submissions, submissions_admin
from app.core.client_resource_access import ResourceOwnershipError


class SubmissionTenantAuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.db = MagicMock()
        self.request = SimpleNamespace()
        self.user = SimpleNamespace(
            id=11,
            client_id=1,
            is_active=True,
            role=SimpleNamespace(name="manager"),
        )

    def test_file_artifact_denied_before_path_lookup(self):
        provider = MagicMock()
        submission = SimpleNamespace(id=9, order_id=22, artifacts=["xml/IE513.xml"])
        provider.get_submission.return_value = submission
        self.db.execute.return_value.scalar_one_or_none.return_value = SimpleNamespace(id=22, client_id=2)

        with patch.object(submissions, "get_provider", return_value=provider), patch.object(
            submissions, "can_access_client", return_value=False
        ):
            with self.assertRaises(HTTPException) as caught:
                submissions.download_submission_artifact(
                    9, "xml/IE513.xml", self.request, self.db, self.user
                )

        self.assertEqual(caught.exception.status_code, 404)
        self.assertEqual(caught.exception.detail, "Submission not found")
        provider.get_artifact_path.assert_not_called()

    def test_file_submission_preserves_authorized_lookup(self):
        provider = MagicMock()
        submission = SimpleNamespace(id=9, order_id=22)
        provider.get_submission.return_value = submission
        self.db.execute.return_value.scalar_one_or_none.return_value = SimpleNamespace(id=22, client_id=1)

        with patch.object(submissions, "can_access_client", return_value=True):
            result = submissions._get_submission_or_404(self.db, provider, 9, self.user)

        self.assertIs(result, submission)

    def test_file_mutation_denied_before_export_gate(self):
        provider = MagicMock()
        provider.get_submission.return_value = SimpleNamespace(id=9, order_id=22)
        self.db.execute.return_value.scalar_one_or_none.return_value = SimpleNamespace(id=22, client_id=2)

        with patch.object(submissions, "get_provider", return_value=provider), patch.object(
            submissions, "can_access_client", return_value=False
        ), patch("app.services.exporter_gate.reject_unbound_export") as export_gate:
            with self.assertRaises(HTTPException) as caught:
                submissions.generate_submission_xml(9, self.request, self.db, self.user)

        self.assertEqual(caught.exception.status_code, 404)
        export_gate.assert_not_called()
        provider.generate_xml.assert_not_called()

    def test_order_submission_mutation_denied_before_orchestration(self):
        row = SimpleNamespace(id=7, order_id=22, record_submission_id=None)
        payload = order_submissions.ApproveSubmissionIn(approval_type="soft")

        with patch.object(order_submissions, "get_submission", return_value=row), patch.object(
            order_submissions, "_submission_owner_client_id", return_value=2
        ), patch.object(order_submissions, "can_access_client", return_value=False), patch.object(
            order_submissions, "approve_submission"
        ) as approve:
            with self.assertRaises(HTTPException) as caught:
                order_submissions.approve_order_submission(
                    7, payload, self.request, self.db, self.user
                )

        self.assertEqual(caught.exception.status_code, 404)
        approve.assert_not_called()
        self.db.commit.assert_not_called()

    def test_order_submission_preserves_authorized_record_read(self):
        row = SimpleNamespace(id=8, order_id=None, record_submission_id=30)

        with patch.object(order_submissions, "get_submission", return_value=row), patch.object(
            order_submissions, "_submission_owner_client_id", return_value=1
        ), patch.object(order_submissions, "can_access_client", return_value=True):
            result = order_submissions._get_submission_or_404(
                self.db, 8, self.user, allow_archive=True
            )

        self.assertIs(result, row)

    def test_foreign_message_denied_before_payload_read(self):
        message = SimpleNamespace(id=12, order_submission_id=8)
        row = SimpleNamespace(id=8, order_id=22, record_submission_id=None)

        with patch.object(order_submissions, "get_submission_message", return_value=message), patch.object(
            order_submissions, "get_submission", return_value=row
        ), patch.object(
            order_submissions, "_submission_owner_client_id", return_value=2
        ), patch.object(order_submissions, "can_access_client", return_value=False), patch.object(
            order_submissions, "get_message_payload_bytes"
        ) as read_payload:
            with self.assertRaises(HTTPException) as caught:
                order_submissions.get_order_submission_message(
                    12, self.request, False, self.db, self.user
                )

        self.assertEqual(caught.exception.status_code, 404)
        self.assertEqual(caught.exception.detail, "submission_message_not_found")
        read_payload.assert_not_called()

    def test_foreign_draft_denied_before_retry_lookup(self):
        draft = SimpleNamespace(id=5, order_id=22)
        self.db.query.return_value.filter.return_value.first.return_value = draft

        with patch.object(
            submissions_admin,
            "require_draft_resource",
            side_effect=ResourceOwnershipError("draft_resource_access_denied"),
        ), patch.object(submissions_admin, "get_submission_for_draft") as get_submission, patch.object(
            submissions_admin, "retry_submission"
        ) as retry:
            with self.assertRaises(HTTPException) as caught:
                submissions_admin.admin_retry_submission(
                    5, self.request, self.db, self.user
                )

        self.assertEqual(caught.exception.status_code, 404)
        get_submission.assert_not_called()
        retry.assert_not_called()

    def test_draft_loader_preserves_authorized_draft(self):
        draft = SimpleNamespace(id=5, order_id=22)
        self.db.query.return_value.filter.return_value.first.return_value = draft

        with patch.object(submissions_admin, "require_draft_resource", return_value=1):
            result = submissions_admin._load_draft(self.db, 5, self.user)

        self.assertIs(result, draft)

    def test_foreign_order_denied_before_submission_creation(self):
        order = SimpleNamespace(id=22, client_id=2)
        self.db.execute.return_value.scalar_one_or_none.return_value = order
        payload = order_submissions.CreateSubmissionAttemptIn(transport="avilda")

        with patch.object(order_submissions, "can_access_client", return_value=False), patch.object(
            order_submissions, "create_submission"
        ) as create:
            with self.assertRaises(HTTPException) as caught:
                order_submissions.create_order_submission_attempt(
                    22, payload, self.request, None, self.db, self.user
                )

        self.assertEqual(caught.exception.status_code, 404)
        create.assert_not_called()
        self.db.commit.assert_not_called()


if __name__ == "__main__":
    unittest.main()
