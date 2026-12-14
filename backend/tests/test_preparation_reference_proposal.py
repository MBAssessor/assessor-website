"""Read-only attachment-plan reference placement proposals on synthetic drafts."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from pydantic import ValidationError
from fastapi import HTTPException
from sqlalchemy import text

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation.contracts import ReferenceProposalIn
from app.domain.preparation import reference_proposal
from app.domain.preparation.reference_proposal import preview_reference_proposal
from app.models import DraftDocument
import test_preparation_form_preflight as fixtures


class PreparationReferenceProposalTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.PreparationFormPreflightTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture = self.helper.fixture
        self.record_id = self.helper.record_id
        self.enterContext(patch.object(packages, "SessionLocal", self.fixture.sessions))
        selected = self.helper.helper.helper.fixture.selection()
        with self.fixture.sessions() as db:
            selected["lrn"] = db.execute(text("SELECT lrn FROM records WHERE id=:id"),
                                         {"id": self.record_id}).scalar_one()
        self.selection = selected
        self.plan_state = packages.save_attachment_plan(1, 1, selected)

    def preflight(self):
        return self.helper.inspect()

    def payload(self, placements=None, report=None):
        report = report or self.preflight()
        return {"expected_dataset_id": report["dataset_id"],
                "expected_dataset_sha256": report["dataset_sha256"],
                "expected_preflight_fingerprint": report["fingerprint"],
                "expected_plan_fingerprint": self.plan_state["fingerprint"],
                "placements": placements or []}

    def preview(self, placements=None, *, payload=None, actor=1):
        return preview_reference_proposal(1, actor, self.record_id,
                                          **(payload or self.payload(placements)))

    def item_transport(self):
        return {"reference_index": 1,
                "parent_path": "/Declaration/GoodsShipment[1]/GoodsItem[1]"}

    def test_empty_discovery_lists_only_existing_supported_targets_without_writes(self):
        report = self.preflight()
        with self.fixture.sessions() as db:
            before = [db.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
                      for table in ("records", "record_datasets", "audit_log")]
        first = self.preview()
        self.assertEqual(first, self.preview())
        self.assertEqual(first["state"], "awaiting_selection")
        self.assertEqual(len(first["target_options"]), 4)
        self.assertEqual(first["plan_references"][0],
                         {"index": 1, "kind": "transport", "code": "N730", "number": "SYN-CMR"})
        self.assertEqual(first["unmapped_references"][-1]["reason"], "additional_unmapped")
        self.assertEqual(first["placements"], [])
        self.assertEqual(first["source_proof_scope"], "none")
        self.assertIsNone(first["proposed_tree_sha256"])
        self.assertFalse(first["changed"] or first["ready_for_submission"]
                         or first["handoff_available"])
        self.assertEqual(self.preflight()["fingerprint"], report["fingerprint"])
        with self.fixture.sessions() as db:
            after = [db.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
                     for table in ("records", "record_datasets", "audit_log")]
        self.assertEqual(before, after)

    def test_explicit_item_transport_would_add_with_selected_clean_source(self):
        report = self.preflight()
        with self.fixture.sessions() as db:
            before = db.execute(text("SELECT dataset_json,dataset_sha256,status FROM record_datasets "
                                     "WHERE id=:id"), {"id": report["dataset_id"]}).one()
            audit_count = db.execute(text("SELECT COUNT(*) FROM audit_log")).scalar_one()
        first = self.preview([self.item_transport()])
        self.assertEqual(first, self.preview([self.item_transport()]))
        self.assertEqual(first["state"], "proposed")
        self.assertEqual(first["placements"][0]["state"], "would_add")
        self.assertEqual(first["source_proof_scope"], "selected_plan_references")
        self.assertEqual(len(first["selected_source_proof_sha256"]), 64)
        self.assertEqual(first["projected_references"], [{
            "kind": "transport", "code": "N730", "number": "SYN-CMR",
            "path": "/Declaration/GoodsShipment[1]/GoodsItem[1]/TransportDocument[1]"}])
        self.assertEqual(len(first["proposed_tree_sha256"]), 64)
        self.assertFalse(first["changed"] or first["business_rules_checked"])
        self.assertEqual(self.preflight()["fingerprint"], report["fingerprint"])
        with self.fixture.sessions() as db:
            self.assertEqual(db.execute(text("SELECT dataset_json,dataset_sha256,status FROM record_datasets "
                                             "WHERE id=:id"), {"id": report["dataset_id"]}).one(), before)
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM audit_log")).scalar_one(), audit_count)

    def test_same_tuple_at_two_valid_parents_is_explicitly_allowed(self):
        placements = [self.item_transport(),
                      {"reference_index": 1,
                       "parent_path": "/Declaration/GoodsShipment[1]/Consignment[1]"}]
        result = self.preview(placements)
        self.assertEqual(result["state"], "proposed")
        self.assertEqual([entry["state"] for entry in result["placements"]], ["would_add", "would_add"])
        self.assertEqual(len(result["projected_references"]), 2)
        self.assertNotEqual(result["projected_references"][0]["path"],
                            result["projected_references"][1]["path"])

    def test_existing_exact_row_is_not_rewritten(self):
        def add(data):
            ship = next(c for c in data["metadata"]["declaration_template"]["children"]
                        if c["tag"] == "GoodsShipment")
            item = next(c for c in ship["children"] if c["tag"] == "GoodsItem")
            item["children"].append({"tag": "TransportDocument", "text": "", "children": [
                {"tag": "sequenceNumber", "text": "+01", "children": []},
                {"tag": "referenceNumber", "text": "SYN-CMR", "children": []},
                {"tag": "type", "text": "N730", "children": []},
            ]})
        self.helper.modify_latest(add, version=2)
        result = self.preview([self.item_transport()])
        self.assertEqual(result["state"], "proposed")
        self.assertEqual(result["placements"][0]["state"], "already_present")
        with self.fixture.sessions() as db:
            raw = db.execute(text("SELECT dataset_json FROM record_datasets WHERE id=:id"),
                             {"id": result["dataset_id"]}).scalar_one()
        self.assertIn('"text": "+01"', raw)

    def test_additional_and_missing_file_cannot_be_mapped(self):
        additional = {"reference_index": 3,
                      "parent_path": "/Declaration/GoodsShipment[1]/GoodsItem[1]"}
        result = self.preview([additional])
        self.assertEqual(result["state"], "unavailable")
        self.assertEqual(result["placements"][0]["state"], "blocked")
        self.assertIn("additional_reference_unmapped", result["placements"][0]["reasons"])
        self.assertIsNone(result["proposed_tree_sha256"])

        selected = deepcopy(self.selection)
        selected["references"][0]["files"] = []
        selected["references"][0]["missing_reason"] = "No document supplied"
        state = packages.save_attachment_plan(1, 1, selected, self.plan_state["fingerprint"])
        self.plan_state = state
        blocked = self.preview([self.item_transport()])
        self.assertEqual(blocked["state"], "unavailable")
        self.assertIn("reference_file_evidence_required", blocked["placements"][0]["reasons"])

    def test_ambiguous_existing_rows_block_entire_proposal(self):
        def add(data):
            ship = next(c for c in data["metadata"]["declaration_template"]["children"]
                        if c["tag"] == "GoodsShipment")
            item = next(c for c in ship["children"] if c["tag"] == "GoodsItem")
            item["children"].append({"tag": "TransportDocument", "text": "", "children": [
                {"tag": "sequenceNumber", "text": "2", "children": []},
                {"tag": "referenceNumber", "text": "SYN-CMR", "children": []},
                {"tag": "type", "text": "N730", "children": []},
            ]})
        self.helper.modify_latest(add, version=2)
        result = self.preview([self.item_transport()])
        self.assertEqual(result["state"], "unavailable")
        self.assertIn("existing_reference_rows_ambiguous", result["placements"][0]["reasons"])
        self.assertEqual(result["projected_references"], [])
        self.assertIsNone(result["proposed_tree_sha256"])

    def test_duplicate_existing_tuple_blocks_instead_of_merging(self):
        def add(data):
            ship = next(c for c in data["metadata"]["declaration_template"]["children"]
                        if c["tag"] == "GoodsShipment")
            item = next(c for c in ship["children"] if c["tag"] == "GoodsItem")
            for sequence in ("1", "2"):
                item["children"].append({"tag": "TransportDocument", "text": "", "children": [
                    {"tag": "sequenceNumber", "text": sequence, "children": []},
                    {"tag": "referenceNumber", "text": "SYN-CMR", "children": []},
                    {"tag": "type", "text": "N730", "children": []},
                ]})
        self.helper.modify_latest(add, version=2)
        result = self.preview([self.item_transport()])
        self.assertEqual(result["state"], "unavailable")
        self.assertIn("existing_reference_duplicate", result["placements"][0]["reasons"])
        self.assertIsNone(result["proposed_tree_sha256"])

    def test_collection_limit_blocks_one_hundredth_row(self):
        def add(data):
            ship = next(c for c in data["metadata"]["declaration_template"]["children"]
                        if c["tag"] == "GoodsShipment")
            item = next(c for c in ship["children"] if c["tag"] == "GoodsItem")
            for sequence in range(1, 100):
                item["children"].append({"tag": "TransportDocument", "text": "", "children": [
                    {"tag": "sequenceNumber", "text": str(sequence), "children": []},
                    {"tag": "referenceNumber", "text": f"SYN-OTHER-{sequence}", "children": []},
                    {"tag": "type", "text": "N730", "children": []},
                ]})
        self.helper.modify_latest(add, version=2)
        result = self.preview([self.item_transport()])
        self.assertEqual(result["state"], "unavailable")
        self.assertIn("reference_collection_limit", result["placements"][0]["reasons"])
        self.assertIsNone(result["proposed_tree_sha256"])

    def test_incompatible_plan_values_are_blocked_without_truncation(self):
        selected = deepcopy(self.selection)
        selected["references"][0]["code"] = "N73"
        state = packages.save_attachment_plan(1, 1, selected, self.plan_state["fingerprint"])
        self.plan_state = state
        result = self.preview([self.item_transport()])
        self.assertEqual(result["state"], "unavailable")
        self.assertIn("reference_value_incompatible", result["placements"][0]["reasons"])
        selected = deepcopy(selected)
        selected["references"][0]["code"] = "N730"
        selected["references"][0]["number"] = "X" * 71
        state = packages.save_attachment_plan(1, 1, selected, self.plan_state["fingerprint"])
        self.plan_state = state
        result = self.preview([self.item_transport()])
        self.assertEqual(result["state"], "unavailable")
        self.assertIn("reference_value_incompatible", result["placements"][0]["reasons"])
        selected["references"][0]["number"] = "SYN\x01CMR"
        state = packages.save_attachment_plan(1, 1, selected, self.plan_state["fingerprint"])
        self.plan_state = state
        result = self.preview([self.item_transport()])
        self.assertEqual(result["state"], "unavailable")
        self.assertIn("reference_value_incompatible", result["placements"][0]["reasons"])

    def test_nonportable_parent_paths_fail_request_validation(self):
        for suffix in ("\x00", "\ud800"):
            expected = HTTPException if suffix == "\ud800" else ValidationError
            with self.subTest(suffix=repr(suffix)), self.assertRaises(expected):
                ReferenceProposalIn.model_validate(self.payload([
                    {"reference_index": 3,
                     "parent_path": "/Declaration/GoodsShipment[1]/GoodsItem[1]" + suffix}
                ]))

    def test_bad_parent_duplicate_and_stale_bindings_rejected(self):
        initial = self.payload([self.item_transport()])
        for changed in ({"expected_dataset_id": initial["expected_dataset_id"] + 1},
                        {"expected_dataset_sha256": "0" * 64},
                        {"expected_preflight_fingerprint": "0" * 64},
                        {"expected_plan_fingerprint": "0" * 64}):
            with self.subTest(changed=changed), self.assertRaises(packages.DeclarationAttachmentError):
                self.preview(payload=dict(initial, **changed))
        with self.assertRaises(packages.DeclarationAttachmentValidationError):
            self.preview([self.item_transport(), self.item_transport()])
        with self.assertRaises(packages.DeclarationAttachmentValidationError):
            self.preview([{"reference_index": 1, "parent_path": "/Declaration/Unknown[1]"}])

    def test_foreign_or_noneditable_record_and_source_drift_rejected(self):
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            self.preview([self.item_transport()], actor=2)
        with self.fixture.sessions() as db:
            path = self.fixture.root / db.get(DraftDocument, 1).storage_key
        path.write_bytes(path.read_bytes() + b"changed")
        result = self.preview([self.item_transport()])
        self.assertEqual(result["state"], "unavailable")
        self.assertIn("selected_source_unavailable", result["placements"][0]["reasons"])
        with self.fixture.sessions() as db:
            db.execute(text("UPDATE records SET is_archived=:archived WHERE id=:id"),
                       {"id": self.record_id, "archived": True})
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.preview([self.item_transport()])

    def test_selected_file_changes_during_preview_rejects_final_binding(self):
        with self.fixture.sessions() as db:
            path = self.fixture.root / db.get(DraftDocument, 1).storage_key
            audit_count = db.execute(text("SELECT COUNT(*) FROM audit_log")).scalar_one()
        original = reference_proposal._selected_sources
        calls = 0

        def change_after_first_proof(*args):
            nonlocal calls
            proof = original(*args)
            calls += 1
            if calls == 1:
                path.write_bytes(path.read_bytes() + b"changed-during-preview")
            return proof

        with patch.object(reference_proposal, "_selected_sources", side_effect=change_after_first_proof):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.preview([self.item_transport()])
        self.assertEqual(calls, 1)
        with self.fixture.sessions() as db:
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM audit_log")).scalar_one(), audit_count)


if __name__ == "__main__":
    unittest.main()
