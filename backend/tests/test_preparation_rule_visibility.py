"""Existing rule-check gaps stay visible and invalidate snapshot acknowledgements."""
from copy import deepcopy
import unittest
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import text

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import form_preflight
from app.domain.preparation.draft_reviews import inspect_draft_reviews, record_draft_review
import test_preparation_form_preflight as fixtures


class RuleVisibilityTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.PreparationFormPreflightTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture = self.helper.fixture
        self.record_id = self.helper.record_id

    def altered_inspection(self, mutate):
        original = form_preflight.inspect
        def inspect(*args):
            result = deepcopy(original(*args))
            mutate(result)
            return result
        return patch.object(form_preflight, "inspect", side_effect=inspect)

    def test_real_pending_conditions_are_explicit_without_dataset_mutation(self):
        with self.fixture.sessions() as db:
            before = db.execute(text("SELECT status,dataset_json,dataset_sha256 FROM record_datasets")).all()
        report = self.helper.inspect()
        self.assertGreater(report["form_inspection"]["conditional_checks"]["pending_fields"], 0)
        self.assertIn("conditional_rules_pending", report["blockers"])
        self.assertIn("conditional_rule_coverage_incomplete", report["blockers"])
        self.assertFalse(report["ready_for_submission"] or report["business_rules_checked"])
        with self.fixture.sessions() as db:
            self.assertEqual(before, db.execute(text("SELECT status,dataset_json,dataset_sha256 FROM record_datasets")).all())

    def test_zero_issues_and_zero_pending_do_not_mean_complete_rule_coverage(self):
        def remove_results(result):
            result.update(issues=[], issue_count=0, field_conditions=[])
            result["conditional_checks"].update(complete=False, pending_fields=0)
        with self.altered_inspection(remove_results):
            report = self.helper.inspect()
        self.assertEqual(report["form_inspection"]["issue_count"], 0)
        self.assertIn("conditional_rule_coverage_incomplete", report["blockers"])
        self.assertNotIn("conditional_rules_pending", report["blockers"])
        self.assertFalse(report["complete"] or report["business_rules_checked"] or report["handoff_available"])

    def test_unavailable_used_classifier_is_a_distinct_blocker(self):
        first = self.helper.inspect()
        with self.altered_inspection(lambda result: result["classifier_checks"].update(unavailable_lists=["16LT"])):
            second = self.helper.inspect()
        self.assertIn("classifier_lists_unavailable", second["blockers"])
        self.assertEqual(first["form_inspection"]["issues"], second["form_inspection"]["issues"])
        self.assertNotEqual(first["fingerprint"], second["fingerprint"])
        self.assertFalse(second["ready_for_submission"])

    def test_classifier_gap_stales_receipt_without_rewriting_history(self):
        report = self.helper.inspect()
        payload = dict(request_id=uuid4(), expected_dataset_id=report["dataset_id"],
            expected_dataset_sha256=report["dataset_sha256"], expected_preflight_fingerprint=report["fingerprint"],
            reviewed_snapshot=True, reason="Synthetic observation; business review remains open")
        initial = record_draft_review(1, 1, self.record_id, **payload)
        receipt = deepcopy(initial["items"][0]["receipt"])
        with self.altered_inspection(lambda result: result["classifier_checks"].update(unavailable_lists=["16LT"])):
            history = inspect_draft_reviews(1, 1, self.record_id)
            self.assertEqual(history["items"][0]["state"], "stale")
            self.assertEqual(history["items"][0]["receipt"], receipt)
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                record_draft_review(1, 1, self.record_id, **payload)


if __name__ == "__main__":
    unittest.main()
