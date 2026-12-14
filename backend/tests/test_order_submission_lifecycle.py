import unittest
from types import SimpleNamespace

from app.services.order_submission_lifecycle import (
    SubmissionLifecycleError,
    change_status,
    validate_transition,
)


class TestOrderSubmissionLifecycle(unittest.TestCase):
    def test_draft_to_validated_allowed(self):
        validate_transition("draft", "validated")

    def test_validated_to_submitted_forbidden(self):
        with self.assertRaises(SubmissionLifecycleError):
            validate_transition("validated", "submitted")

    def test_any_to_blocked_allowed(self):
        validate_transition("mrn_attached", "blocked")

    def test_error_to_submitting_forbidden_without_retry_policy(self):
        with self.assertRaises(SubmissionLifecycleError):
            validate_transition("error", "submitting")

    def test_change_status_updates_submission(self):
        row = SimpleNamespace(id=10, order_id=100, status="draft", updated_at=None)
        from_status, to_status, changed = change_status(row, "validated", reason="unit_test")
        self.assertTrue(changed)
        self.assertEqual(from_status, "draft")
        self.assertEqual(to_status, "validated")
        self.assertEqual(row.status, "validated")


if __name__ == "__main__":
    unittest.main()
