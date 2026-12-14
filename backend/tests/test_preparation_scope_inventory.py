"""Descriptive preparation scope catalog and frozen review report binding."""

from copy import deepcopy
import re
import unittest
from unittest.mock import patch

from sqlalchemy import text

import test_preparation_business_review as review_fixtures
import test_preparation_review_artifact as artifact_fixtures
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import business_review, scope_inventory


class ScopeCatalogTests(unittest.TestCase):
    def test_finite_canonical_catalog_has_no_case_or_completion_claim(self):
        first = scope_inventory.build_scope_inventory()
        self.assertEqual(first, scope_inventory.build_scope_inventory())
        self.assertEqual(set(first), {"contract_version", "catalog_version", "scope",
                                      "catalog_sha256", "inventory_exhaustive",
                                      "case_applicability_assessed", "dimensions"})
        self.assertEqual(first["contract_version"], "1")
        self.assertEqual(first["catalog_version"], "1")
        self.assertEqual(first["scope"], "preparation_scope_dimensions")
        self.assertFalse(first["inventory_exhaustive"])
        self.assertFalse(first["case_applicability_assessed"])
        self.assertRegex(first["catalog_sha256"], r"^[0-9a-f]{64}$")
        rows = first["dimensions"]
        self.assertEqual(len(rows), 8)
        self.assertEqual([row["id"] for row in rows], sorted(row["id"] for row in rows))
        self.assertEqual(set(row["scope_kind"] for row in rows),
                         {"local_implementation", "authoritative_external_fact",
                          "human_policy", "source_quality", "excluded"})
        self.assertEqual(set(row["state"] for row in rows),
                         {"implementation_present", "external_evidence_needed",
                          "business_decision_needed", "source_examples_needed", "excluded"})
        for row in rows:
            self.assertEqual(set(row), {"id", "title", "scope_kind", "state",
                                        "limit", "evidence_refs"})
            self.assertTrue(row["title"] and row["limit"])
            self.assertTrue(all(re.fullmatch(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+", ref)
                                for ref in row["evidence_refs"]))
            self.assertNotIn("ready", row)
            self.assertNotIn("applicable", row)

    def test_catalog_changes_hash_and_caller_cannot_mutate_static_rows(self):
        original = scope_inventory.build_scope_inventory()
        original["dimensions"][0]["limit"] = "caller edit"
        self.assertNotEqual(original, scope_inventory.build_scope_inventory())
        changed = deepcopy(scope_inventory.DIMENSIONS)
        changed[0]["limit"] += " Papildoma riba."
        with patch.object(scope_inventory, "DIMENSIONS", changed):
            updated = scope_inventory.build_scope_inventory()
        self.assertNotEqual(original["catalog_sha256"], updated["catalog_sha256"])

    def test_malformed_catalog_and_size_limit_fail_closed(self):
        cases = []
        duplicate = deepcopy(scope_inventory.DIMENSIONS)
        duplicate[1]["id"] = duplicate[0]["id"]
        cases.append(duplicate)
        unsafe = deepcopy(scope_inventory.DIMENSIONS)
        unsafe[0]["evidence_refs"] = ["../outside.txt"]
        cases.append(unsafe)
        controls = deepcopy(scope_inventory.DIMENSIONS)
        controls[0]["title"] = "Blogas\nvardas"
        cases.append(controls)
        mismatch = deepcopy(scope_inventory.DIMENSIONS)
        mismatch[0]["state"] = "excluded"
        cases.append(mismatch)
        for candidate in cases:
            with self.subTest(candidate=candidate[0]):
                with patch.object(scope_inventory, "DIMENSIONS", candidate):
                    with self.assertRaises(scope_inventory.ScopeInventoryError):
                        scope_inventory.build_scope_inventory()
        with patch.object(scope_inventory, "MAX_CATALOG_BYTES", 20):
            with self.assertRaises(scope_inventory.ScopeInventoryError):
                scope_inventory.build_scope_inventory()


class ScopeBusinessReportTests(unittest.TestCase):
    def test_catalog_is_sibling_in_report_fingerprint_and_flags_stay_false(self):
        artifact = review_fixtures.artifact()
        original = business_review._inventory(artifact, 1)
        self.assertEqual(original, business_review._inventory(artifact, 1))
        self.assertEqual(original["scope_inventory"], scope_inventory.build_scope_inventory())
        self.assertFalse(original["scope_inventory"]["inventory_exhaustive"])
        self.assertFalse(original["scope_inventory"]["case_applicability_assessed"])
        changed = deepcopy(scope_inventory.DIMENSIONS)
        changed[0]["limit"] += " Nauja apimties pastaba."
        with patch.object(scope_inventory, "DIMENSIONS", changed):
            updated = business_review._inventory(artifact, 1)
        self.assertNotEqual(original["scope_inventory"]["catalog_sha256"],
                            updated["scope_inventory"]["catalog_sha256"])
        self.assertNotEqual(original["inventory_sha256"], updated["inventory_sha256"])
        self.assertNotEqual(original["fingerprint"], updated["fingerprint"])
        self.assertEqual(original["binding_fingerprint"], updated["binding_fingerprint"])
        self.assertEqual(original["hard_blockers"], updated["hard_blockers"])
        for report in (original, updated):
            for key in ("complete", "changed", "business_rules_checked",
                        "ready_for_submission", "handoff", "handoff_available"):
                self.assertFalse(report[key])
        with patch.object(business_review, "build_scope_inventory",
                          side_effect=scope_inventory.ScopeInventoryError("scope_inventory_invalid")):
            with self.assertRaises(packages.DeclarationAttachmentValidationError) as caught:
                business_review._inventory(artifact, 1)
        self.assertEqual(caught.exception.errors, ["business_review_inventory_invalid"])

    def test_frozen_report_stays_read_only_with_scope_catalog(self):
        helper = artifact_fixtures.PreparationReviewArtifactTests()
        helper.setUp()
        self.addCleanup(helper.doCleanups)
        helper.build()
        folder = packages._safe_folder(1)
        files = {path.name: path.read_bytes() for path in folder.glob("declaration-review-*.json")}
        with helper.fixture.sessions() as db:
            before = [db.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
                      for table in ("records", "record_datasets", "audit_log")]
        first = business_review.inspect_business_review(1, 1)
        second = business_review.inspect_business_review(1, 1)
        self.assertEqual(first, second)
        self.assertEqual(first["scope_inventory"], scope_inventory.build_scope_inventory())
        self.assertFalse(first["ready_for_submission"])
        self.assertFalse(first["changed"])
        with helper.fixture.sessions() as db:
            after = [db.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
                     for table in ("records", "record_datasets", "audit_log")]
        self.assertEqual(before, after)
        self.assertEqual(files, {path.name: path.read_bytes()
                                 for path in folder.glob("declaration-review-*.json")})


if __name__ == "__main__":
    unittest.main()
