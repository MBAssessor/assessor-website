"""Read-only inventory of known gaps in a current frozen review artifact."""

from copy import deepcopy
import unittest
from unittest.mock import patch

from sqlalchemy import text

import test_preparation_review_artifact as fixtures
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import business_review
from app.domain.preparation.business_review import _inventory, inspect_business_review
from app.services.customs_forms import profile
from app.domain.preparation.rule_inventory import catalog_fingerprint


def pending(reason="Taikymo kontekstas nenustatytas.", **extra):
    return {"path": "Declaration/security[1]", "label": "Saugumas", "de": "11 07",
            "rules": ["R1LT"], "status": "pending", "reason": reason,
            "source_pages": [123], **extra}


def artifact(conditions=(), unavailable=(), issues=(), blockers=None, open_clarifications=0):
    conditions = list(conditions)
    inspection = {"field_conditions": conditions,
                  "conditional_checks": {"profile_id": "ex-ie515-3.10", "rules": ["R1LT"],
                                         "complete": False,
                                         "pending_fields": len({item["path"] for item in conditions
                                                                if item.get("status") == "pending"}),
                                         "notes": ["Dalis taisyklių dar nepatikrinta."]},
                  "classifier_checks": {"unavailable_lists": list(unavailable)},
                  "issues": list(issues), "issue_count": len(issues),
                  "business_rules_checked": False}
    binding = {"record_id": 11, "dataset_id": 12,
               "business_rule_catalog_version": "1",
               "business_rule_catalog_sha256": catalog_fingerprint(profile("ex-ie515-3.10")),
               "profile_inspection_sha256": packages._digest(inspection),
               "open_clarifications": open_clarifications}
    return {"draft_id": 1, "binding": binding,
            "binding_fingerprint": packages._digest(binding), "xml_sha256": "a" * 64,
            "profile_inspection": inspection,
            "blockers": list(blockers or ["business_rule_coverage_incomplete"])}


class BusinessReviewInventoryTests(unittest.TestCase):
    def assert_invalid(self, candidate):
        with self.assertRaises(packages.DeclarationAttachmentValidationError) as caught:
            _inventory(candidate, 1)
        self.assertEqual(caught.exception.errors, ["business_review_inventory_invalid"])

    def test_pending_conditions_deduplicate_exact_items_only_and_bind_full_descriptor(self):
        first = pending()
        second = pending(label="Kitas tos pačios vietos aprašas")
        report = _inventory(artifact([first, deepcopy(first), second], ["COL", "COL"]), 1)
        self.assertEqual(len(report["gaps"]), 3)
        condition_gaps = [gap for gap in report["gaps"] if gap["kind"] == "pending_condition"]
        self.assertEqual(len(condition_gaps), 2)
        self.assertNotEqual(condition_gaps[0]["gap_id"], condition_gaps[1]["gap_id"])
        self.assertTrue(all(gap["path"] == first["path"] and gap["rule"] == "R1LT"
                            and gap["source_pages"] == [123] and gap["item_sha256"]
                            for gap in condition_gaps))
        self.assertEqual(report["coverage"]["notes"], ["Dalis taisyklių dar nepatikrinta."])
        self.assertFalse(report["coverage"]["inventory_exhaustive"])
        self.assertFalse(report["inventory_exhaustive"])
        self.assertFalse(report["ready_for_submission"])
        self.assertIn("business_rule_coverage_incomplete", report["hard_blockers"])
        self.assertIn("declaration_conditions_pending", report["hard_blockers"])
        self.assertIn("declaration_classifiers_unavailable", report["hard_blockers"])
        self.assertEqual(report, _inventory(artifact([first, deepcopy(first), second], ["COL", "COL"]), 1))

    def test_known_errors_clarifications_and_unknown_blockers_hardblock(self):
        report = _inventory(artifact(issues=[{"path": "Declaration/security[1]"}],
                                     blockers=["unknown_future_blocker"], open_clarifications=2), 1)
        self.assertEqual(report["issue_count"], 1)
        self.assertEqual(report["open_clarifications"], 2)
        self.assertIn("declaration_profile_issues", report["hard_blockers"])
        self.assertIn("clarifications_require_review", report["hard_blockers"])
        self.assertIn("review_artifact_unknown_blockers", report["hard_blockers"])
        self.assertEqual(report["gaps"], [])

    def test_malformed_inspection_or_over_limit_fails_without_partial_inventory(self):
        bad = artifact([pending()])
        bad["profile_inspection"]["issue_count"] = 1
        bad["binding"]["profile_inspection_sha256"] = packages._digest(bad["profile_inspection"])
        bad["binding_fingerprint"] = packages._digest(bad["binding"])
        self.assert_invalid(bad)

        bad = artifact([pending()])
        bad["profile_inspection"]["field_conditions"][0]["status"] = "unknown"
        bad["binding"]["profile_inspection_sha256"] = packages._digest(bad["profile_inspection"])
        bad["binding_fingerprint"] = packages._digest(bad["binding"])
        self.assert_invalid(bad)

        bad = artifact([pending()])
        bad["profile_inspection"]["field_conditions"][0]["status"] = "optional"
        bad["profile_inspection"]["field_conditions"][0].pop("reason")
        bad["profile_inspection"]["conditional_checks"]["pending_fields"] = 0
        bad["binding"]["profile_inspection_sha256"] = packages._digest(bad["profile_inspection"])
        bad["binding_fingerprint"] = packages._digest(bad["binding"])
        self.assert_invalid(bad)

        bad = artifact([pending() for _ in range(1001)])
        self.assert_invalid(bad)

        with patch.object(business_review, "MAX_INVENTORY_BYTES", 20):
            self.assert_invalid(artifact([pending()]))


class BusinessReviewFrozenArtifactTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.PreparationReviewArtifactTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.helper.build()

    def test_current_artifact_report_is_stable_and_read_only(self):
        with self.helper.fixture.sessions() as db:
            before = [db.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
                      for table in ("records", "record_datasets", "audit_log")]
        folder = packages._safe_folder(1)
        files = {path.name: path.read_bytes() for path in folder.glob("declaration-review-*.json")}
        first = inspect_business_review(1, 1)
        second = inspect_business_review(1, 1)
        self.assertEqual(first, second)
        self.assertEqual(first["scope"], "known_frozen_business_review_gaps")
        self.assertEqual(first["record_id"], 11)
        self.assertEqual(first["dataset_id"], 12)
        self.assertFalse(first["changed"])
        self.assertFalse(first["business_rules_checked"])
        self.assertFalse(first["handoff_available"])
        self.assertNotIn("xml_text", first)
        self.assertNotIn("dataset_snapshot", first)
        with self.helper.fixture.sessions() as db:
            after = [db.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
                     for table in ("records", "record_datasets", "audit_log")]
        self.assertEqual(before, after)
        self.assertEqual(files, {path.name: path.read_bytes()
                                 for path in folder.glob("declaration-review-*.json")})

    def test_foreign_and_stale_artifacts_fail_through_existing_reader(self):
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            inspect_business_review(1, 2)
        def change_description(tree):
            shipment = next(node for node in tree["children"] if node["tag"] == "GoodsShipment")
            goods = next(node for node in shipment["children"] if node["tag"] == "GoodsItem")
            description = next(node for node in goods["children"] if node["tag"] == "descriptionOfGoods")
            description["text"] = "CHANGED SYNTHETIC GOODS"
        self.helper.change_frozen_tree(change_description)
        with self.assertRaises(packages.DeclarationAttachmentError):
            inspect_business_review(1, 1)


if __name__ == "__main__":
    unittest.main()
