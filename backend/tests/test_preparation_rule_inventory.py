"""The local EX catalog inventory reports distinct evidence layers, not approval."""
from copy import deepcopy
import math
import hashlib
import unittest
from unittest.mock import patch

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import rule_inventory
from app.domain.preparation.rule_inventory import build_rule_inventory, catalog_fingerprint
from app.services.customs_forms import profile


def inspection(conditions=None, issues=None, declared=None):
    conditions = list(conditions or [])
    issues = list(issues or [])
    return {"conditional_checks": {"profile_id": "ex-ie515-3.10",
                                   "rules": list(declared or []),
                                   "pending_fields": len({item["path"] for item in conditions
                                                          if item["status"] == "pending"})},
            "field_conditions": conditions, "issues": issues,
            "issue_count": len(issues), "business_rules_checked": False}


def condition(rule="R0972LT", status="pending", path="Declaration/test[1]"):
    return {"path": path, "label": "Test", "rules": [rule], "status": status,
            "reason": "Application depends on business context.", "source_pages": [123]}


class RuleInventoryTests(unittest.TestCase):
    def setUp(self):
        self.spec = deepcopy(profile("ex-ie515-3.10"))

    def test_last_rule_excludes_following_code_list_section(self):
        text = self.spec['rules']['R1250LT']
        self.assertEqual(len(text), 146)
        self.assertEqual(hashlib.sha256(text.encode()).hexdigest(),
                         'e3c5ff6fa3956e4a37af3896da2fa1c715828ac59b08d2e929d8d5f612ec2b55')
        self.assertNotIn('3.47 Code lists', text)
        self.assertEqual(len(self.spec['rules']), 108)

    def test_acceptance_rule_is_declared_without_inventing_complete_coverage(self):
        from app.services.customs_forms import blank, inspect
        tree = blank(self.spec['tree'])
        next(node for node in tree['children']
             if node['tag'] == 'additionalDeclarationType')['text'] = 'A'
        before = deepcopy(tree)
        observed = inspect('ex-ie515-3.10', tree)
        result = build_rule_inventory(self.spec, observed)
        summary = result['summary']
        self.assertEqual(tree, before)
        self.assertEqual(summary['validator_declared_rule_count'], 150)
        self.assertEqual(len(summary['unmatched']['schema_links_without_validator_declaration']), 7)
        self.assertEqual(len(summary['unmatched']['validator_declarations_without_schema_links']), 49)
        rule = next(row for row in result['rules'] if row['rule_id'] == 'R965LT')
        self.assertTrue(rule['validator_declared'])
        self.assertEqual(rule['emitted_condition_count'], 1)
        self.assertFalse(result['inventory_exhaustive'])
        self.assertFalse(result['business_rules_checked'])
        self.assertFalse(result['ready_for_submission'])

    def assert_invalid(self, spec=None, observed=None):
        with self.assertRaises(packages.DeclarationAttachmentValidationError) as caught:
            build_rule_inventory(spec if spec is not None else self.spec,
                                 observed if observed is not None else inspection())
        self.assertEqual(caught.exception.errors, ["business_rule_inventory_invalid"])

    def test_real_profile_preserves_all_links_and_separate_layers(self):
        result = build_rule_inventory(self.spec, inspection(
            [condition(), condition("R580LT", "required", "Declaration/other[1]")],
            [{"path": "Declaration/test[1]"},
             {"path": "Declaration/test[2]", "message": "Issue", "rules": ["R0972LT"]}],
            ["R580LT", "R1LT"]))
        self.assertEqual(result["profile_sha256"], catalog_fingerprint(self.spec))
        self.assertEqual(result["inventory_sha256"], packages._digest(
            {key: value for key, value in result.items() if key != "inventory_sha256"}))
        self.assertEqual(result["summary"]["definition_count"], 108)
        self.assertEqual(result["summary"]["schema_link_occurrence_count"], 292)
        self.assertEqual(result["summary"]["schema_linked_rule_count"], 108)
        rows = {row["rule_id"]: row for row in result["rules"]}
        self.assertEqual(len(rows["R580LT"]["schema_links"]), 70)
        self.assertEqual(len({item["path"] for item in rows["R580LT"]["schema_links"]}), 70)
        self.assertTrue(rows["R580LT"]["schema_linked"])
        self.assertTrue(rows["R580LT"]["validator_declared"])
        self.assertEqual(rows["R580LT"]["emitted_condition_count"], 1)
        self.assertEqual(rows["R580LT"]["pending_condition_count"], 0)
        self.assertEqual(rows["R0972LT"]["pending_condition_count"], 1)
        self.assertEqual(rows["R0972LT"]["issue_occurrence_count"], 1)
        self.assertTrue(rows["R0972LT"]["deferred_metadata"])
        self.assertFalse(rows["R972LT"]["deferred_metadata"])
        self.assertEqual(set(self.spec['deferred_rules']),
                         {'R745LT', 'R771LT', 'R906LT', 'R0972LT', 'R1028LT'})
        self.assertNotEqual(rows["R0972LT"]["rule_id"], rows["R972LT"]["rule_id"])
        self.assertIsNone(rows["R1LT"]["definition_text"])
        self.assertFalse(rows["R1LT"]["schema_linked"])
        self.assertTrue(rows["R1LT"]["validator_declared"])
        self.assertEqual(result["summary"]["unattributed_issue_count"], 1)
        self.assertEqual(result["summary"]["issue_occurrence_count"], 2)
        self.assertFalse(result["official_source_provenance_verified"])
        self.assertFalse(result["inventory_exhaustive"])
        self.assertFalse(result["business_rules_checked"])
        self.assertFalse(result["ready_for_submission"])
        self.assertEqual(result["source"]["source_files_status"],
                         "declared_hashes_not_independently_verified")

    def test_profile_definition_and_observation_change_only_their_expected_hashes(self):
        base = build_rule_inventory(self.spec, inspection())
        changed = deepcopy(self.spec)
        changed["rules"]["R580LT"] += " Extra text."
        redefined = build_rule_inventory(changed, inspection())
        self.assertNotEqual(redefined["profile_sha256"], base["profile_sha256"])
        self.assertNotEqual(redefined["inventory_sha256"], base["inventory_sha256"])
        old_row = next(row for row in base["rules"] if row["rule_id"] == "R580LT")
        new_row = next(row for row in redefined["rules"] if row["rule_id"] == "R580LT")
        self.assertNotEqual(old_row["definition_sha256"], new_row["definition_sha256"])
        observed = build_rule_inventory(self.spec, inspection([condition()], declared=["R0972LT"]))
        self.assertEqual(observed["profile_sha256"], base["profile_sha256"])
        self.assertNotEqual(observed["inventory_sha256"], base["inventory_sha256"])
        self.assertEqual(observed, build_rule_inventory(self.spec, inspection(
            [condition()], declared=["R0972LT"])))

    def test_layer_drift_is_described_without_implementation_or_pass_claim(self):
        empty = build_rule_inventory(self.spec, inspection())
        self.assertEqual(empty["summary"]["unmatched"]["observed_without_validator_declaration"], [])
        result = build_rule_inventory(self.spec, inspection([condition("R1LT")],
                                                       declared=["R2LT"]))
        unmatched = result["summary"]["unmatched"]
        self.assertIn("R1LT", unmatched["observed_without_validator_declaration"])
        self.assertNotIn("R580LT", unmatched["observed_without_validator_declaration"])
        self.assertIn("R2LT", unmatched["validator_declarations_without_schema_links"])
        self.assertIn("R580LT", unmatched["schema_links_without_validator_declaration"])
        self.assertNotIn("unimplemented", str(result).lower())
        self.assertNotIn("passed", str(result).lower())

    def test_pending_condition_count_is_rows_not_rule_references(self):
        item = condition("R1LT")
        item["rules"] = ["R1LT", "R2LT"]
        result = build_rule_inventory(self.spec, inspection([item]))
        self.assertEqual(result["summary"]["pending_condition_count"], 1)
        self.assertEqual(result["summary"]["pending_rule_occurrence_count"], 2)
        rows = {row["rule_id"]: row for row in result["rules"]}
        self.assertEqual(rows["R1LT"]["pending_condition_count"], 1)
        self.assertEqual(rows["R2LT"]["pending_condition_count"], 1)

    def test_malformed_profile_inspection_and_bounds_fail_closed(self):
        cases = []
        bad = deepcopy(self.spec); bad["id"] = "other"; cases.append((bad, inspection()))
        bad = deepcopy(self.spec); bad["tree"]["children"][0]["path"] = bad["tree"]["path"]
        cases.append((bad, inspection()))
        bad = deepcopy(self.spec); bad["rules"]["R580LT"] = "x" * (rule_inventory.MAX_TEXT + 1)
        cases.append((bad, inspection()))
        bad = deepcopy(self.spec); bad["rules"]["R580LT"] = "bad\ud800"
        cases.append((bad, inspection()))
        bad = deepcopy(self.spec); bad["rules"]["R580LT"] = math.inf
        cases.append((bad, inspection()))
        bad = inspection(); bad["conditional_checks"]["profile_id"] = "other"
        cases.append((self.spec, bad))
        bad = inspection([condition()]); bad["conditional_checks"]["pending_fields"] = 0
        cases.append((self.spec, bad))
        bad = inspection([condition()]); bad["field_conditions"][0]["status"] = "unknown"
        cases.append((self.spec, bad))
        bad = inspection([condition()]); bad["field_conditions"][0]["status"] = []
        cases.append((self.spec, bad))
        bad = inspection(issues=[{"path": "A", "rules": "R1LT"}])
        cases.append((self.spec, bad))
        bad = inspection(issues=[{"path": "A"}]); bad["issue_count"] = 0
        cases.append((self.spec, bad))
        for spec, observed in cases:
            with self.subTest(index=cases.index((spec, observed))):
                self.assert_invalid(spec, observed)
        with patch.object(rule_inventory, "MAX_NODES", 100):
            self.assert_invalid()
        with patch.object(rule_inventory, "MAX_DEPTH", 2):
            self.assert_invalid()
        with patch.object(rule_inventory, "MAX_BYTES", 100):
            self.assert_invalid()
        with patch.object(rule_inventory, "MAX_RULES", 10):
            self.assert_invalid()


if __name__ == "__main__":
    unittest.main()
