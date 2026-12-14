"""Pure final-prerequisite projection; no approval writer or DB access."""
from copy import deepcopy
from datetime import datetime, timezone
import unittest
from uuid import uuid4

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import approval_gate as gate
from app.domain.preparation import business_assessments as assessments


SHA_A = "a" * 64
SHA_B = "b" * 64


def report_for(paths=("A", "B", "C", "D"), blockers=None):
    gaps = []
    for path in paths:
        descriptor = {"kind": "pending_condition", "path": f"/Declaration/{path}",
                      "rules": [f"R{path}"], "reason": f"Review {path}",
                      "label": f"Field {path}", "source_pages": [1],
                      "item_sha256": packages._digest({"item": path})}
        gaps.append({"gap_id": packages._digest(descriptor), **descriptor,
                     "rule": f"R{path}"})
    gaps.sort(key=lambda gap: (gap["kind"], gap["path"] or "",
                               gap["rule"] or "", gap["gap_id"]))
    inventory = {
        "gaps": gaps,
        "coverage": {"profile_id": "synthetic", "complete": False,
                     "rule_count": 0, "notes": [],
                     "obligation": "complete_business_rule_coverage",
                     "scope": "known_frozen_business_review_gaps",
                     "inventory_exhaustive": False},
        "rule_inventory": {"synthetic": "bounded local catalog"},
        "scope_inventory": {"inventory_exhaustive": False,
                            "case_applicability_assessed": False},
        "issue_count": 0, "open_clarifications": 0,
        "hard_blockers": sorted(blockers if blockers is not None else [
            "business_rule_coverage_incomplete", "declaration_conditions_pending"]),
    }
    inventory_sha = packages._digest(inventory)
    binding = SHA_A
    xml = SHA_B
    return {
        "contract_version": "1", "scope": "known_frozen_business_review_gaps",
        "inventory_exhaustive": False, "draft_id": 1, "record_id": 11,
        "dataset_id": 12, "binding_fingerprint": binding,
        "xml_sha256": xml, "inventory_sha256": inventory_sha,
        "fingerprint": packages._digest({"binding_fingerprint": binding,
                                         "xml_sha256": xml,
                                         "inventory_sha256": inventory_sha}),
        **inventory, "complete": False, "changed": False,
        "business_rules_checked": False, "ready_for_submission": False,
        "handoff": False, "handoff_available": False,
    }


def receipt_for(report, gap, result="satisfied", *, supersedes=None, rationale=None):
    request = {
        "request_id": str(uuid4()),
        "expected_report_fingerprint": report["fingerprint"],
        "expected_binding_fingerprint": report["binding_fingerprint"],
        "gap_id": gap["gap_id"], "result": result,
        "applicable_rule": "Synthetic case-specific rule",
        "authority_title": "Synthetic authority source",
        "authority_version": "v1", "authority_section": "section 1",
        "rationale": rationale or "Reviewed synthetic evidence.",
        "evidence_refs": ([{"document_id": 4, "sha256": SHA_A,
                            "locator": "synthetic page one"}]
                          if result in assessments._POSITIVE else []),
        "reviewed_gap": True, "supersedes_request_id": supersedes,
    }
    return {
        "contract_version": "1", "scope": assessments.SCOPE,
        "request_id": request["request_id"],
        "request_intent_sha256": assessments._intent(1, 7, 3, request),
        "draft_id": 1, "client_id": 7, "record_id": report["record_id"],
        "dataset_id": report["dataset_id"],
        "binding_fingerprint": report["binding_fingerprint"],
        "report_fingerprint": report["fingerprint"],
        "gap_id": gap["gap_id"], "gap_item_sha256": gap["item_sha256"],
        "gap_kind": gap["kind"], "gap_rules": list(gap["rules"]),
        "actor_id": 3, "recorded_at": datetime.now(timezone.utc).isoformat(),
        "request": request,
    }


def response_for(report, items=()):
    latest = {}
    for item in items:
        latest[(item["binding_fingerprint"], item["gap_id"])] = item["request_id"]
    return assessments._response(report, {"version": 1, "items": list(items)}, latest)


class ApprovalGateProjectionTests(unittest.TestCase):
    def setUp(self):
        self.report = report_for()

    def project(self, report=None, items=()):
        report = report or self.report
        return gate.project_approval_prerequisites(report, response_for(report, items))

    def test_latest_current_categories_preserve_all_blockers_without_approval(self):
        gaps = self.report["gaps"]
        positive = receipt_for(self.report, gaps[0])
        failed = receipt_for(self.report, gaps[1], "failed")
        unresolved = receipt_for(self.report, gaps[2], "unresolved")
        prior = receipt_for(self.report, gaps[1], "satisfied")
        failed = receipt_for(self.report, gaps[1], "failed",
                             supersedes=prior["request_id"])
        items = [positive, prior, failed, unresolved]
        projected = self.project(items=items)
        self.assertEqual(projected["state"], "read_only_approval_prerequisites")
        self.assertEqual(projected["scope"], "final_preparation_prerequisites")
        self.assertEqual(projected["counts"], {"total": 4, "registered_positive": 1,
                                                "failed": 1, "unresolved": 1,
                                                "unassessed": 1})
        self.assertEqual([row["assessment_state"] for row in projected["gaps"]],
                         ["registered_positive", "failed", "unresolved", "unassessed"])
        self.assertEqual(projected["assessment_ledger_revision"], 4)
        self.assertEqual(projected["assessment_ledger_sha256"],
                         packages._digest(response_for(self.report, items)["items"]))
        self.assertEqual(projected["hard_blockers"], self.report["hard_blockers"])
        self.assertEqual(projected["prerequisites"], gate.PREREQUISITES)
        for key in ("can_approve", "approved", "complete", "business_rules_checked",
                    "ready_for_submission", "handoff", "handoff_available"):
            self.assertIs(projected[key], False)

    def test_empty_inventory_and_all_positive_stay_blocked(self):
        empty = report_for(())
        projected = self.project(empty)
        self.assertEqual(projected["counts"], {"total": 0, "registered_positive": 0,
                                                "failed": 0, "unresolved": 0,
                                                "unassessed": 0})
        self.assertFalse(projected["can_approve"])
        self.assertEqual(projected["hard_blockers"], empty["hard_blockers"])
        items = [receipt_for(self.report, gap) for gap in self.report["gaps"]]
        all_positive = self.project(items=items)
        self.assertEqual(all_positive["counts"]["registered_positive"], 4)
        self.assertFalse(all_positive["can_approve"])
        self.assertFalse(all_positive["ready_for_submission"])

    def test_full_ledger_and_source_changes_change_projection_fingerprint(self):
        first = receipt_for(self.report, self.report["gaps"][0])
        base = self.project(items=[first])
        changed = receipt_for(self.report, self.report["gaps"][0],
                              supersedes=first["request_id"],
                              rationale="Different reviewed synthetic evidence.")
        revised = self.project(items=[first, changed])
        self.assertNotEqual(base["assessment_ledger_sha256"], revised["assessment_ledger_sha256"])
        self.assertNotEqual(base["fingerprint"], revised["fingerprint"])
        report = deepcopy(self.report)
        report["xml_sha256"] = "c" * 64
        report["fingerprint"] = packages._digest({
            "binding_fingerprint": report["binding_fingerprint"],
            "xml_sha256": report["xml_sha256"],
            "inventory_sha256": report["inventory_sha256"]})
        stale = self.project(report, [first])
        self.assertEqual(stale["counts"]["unassessed"], 4)
        self.assertNotEqual(base["fingerprint"], stale["fingerprint"])
        self.assertEqual(response_for(report, [first])["items"][0]["state"], "stale")

    def test_unknown_blockers_are_preserved_not_interpreted(self):
        report = report_for(("A",), ["business_rule_coverage_incomplete",
                                      "new_unknown_hard_blocker"])
        result = self.project(report)
        self.assertIn("new_unknown_hard_blocker", result["hard_blockers"])
        self.assertEqual(result["counts"]["unassessed"], 1)

    def test_rejects_wrong_report_and_response_bindings_or_bool_numbers(self):
        first = receipt_for(self.report, self.report["gaps"][0])
        response = response_for(self.report, [first])
        variants = []
        for key, value in (("record_id", True), ("dataset_id", 99),
                           ("binding_fingerprint", "0" * 64),
                           ("hard_blockers", []), ("ready_for_submission", True),
                           ("can_record_assessment", 1)):
            variant = deepcopy(response)
            variant[key] = value
            variants.append((self.report, variant))
        for key, value in (("draft_id", True), ("inventory_exhaustive", 0),
                           ("fingerprint", "0" * 64), ("complete", True)):
            variant = deepcopy(self.report)
            variant[key] = value
            variants.append((variant, response))
        for report, projected_response in variants:
            with self.subTest(report=report, response=projected_response):
                with self.assertRaises(packages.DeclarationAttachmentValidationError):
                    gate.project_approval_prerequisites(report, projected_response)

    def test_rejects_current_gap_mismatch_duplicate_and_spoofed_states(self):
        first = receipt_for(self.report, self.report["gaps"][0])
        valid = response_for(self.report, [first])
        changed = deepcopy(valid)
        changed["items"][0]["receipt"]["gap_item_sha256"] = "0" * 64
        variants = [changed]
        changed = deepcopy(valid)
        changed["items"][0]["receipt"]["record_id"] = 13
        variants.append(changed)
        changed = deepcopy(valid)
        changed["items"][0]["receipt"]["gap_rules"] = ["OTHER"]
        variants.append(changed)
        changed = deepcopy(valid)
        changed["items"][0]["state"] = "stale"
        variants.append(changed)
        changed = deepcopy(valid)
        changed["items"].append(deepcopy(changed["items"][0]))
        variants.append(changed)
        changed = deepcopy(valid)
        changed["items"][0]["receipt"]["request"]["result"] = "satisfied_wrong"
        variants.append(changed)
        for response in variants:
            with self.subTest(response=response):
                with self.assertRaises(packages.DeclarationAttachmentValidationError):
                    gate.project_approval_prerequisites(self.report, response)

    def test_fingerprint_is_stable_and_output_is_detached(self):
        first = receipt_for(self.report, self.report["gaps"][0])
        response = response_for(self.report, [first])
        result = gate.project_approval_prerequisites(self.report, response)
        self.assertEqual(result, gate.project_approval_prerequisites(
            deepcopy(self.report), deepcopy(response)))
        self.report["hard_blockers"].append("later_caller_mutation")
        self.assertNotIn("later_caller_mutation", result["hard_blockers"])


if __name__ == "__main__":
    unittest.main()
