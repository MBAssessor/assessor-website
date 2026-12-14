"""Synthetic saved-form attribution against current preparation evidence."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from sqlalchemy import event, inspect as inspect_db

import test_preparation_declaration_proposal as proposal_fixtures
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation.form_source import validate_form_source
from app.models import DraftDocument, OrderDraft


def mapped_node(tree, *path):
    node = tree
    for tag in path:
        node = next(child for child in node["children"] if child["tag"] == tag)
    return node


class FormSourceTests(unittest.TestCase):
    def setUp(self):
        # Reuse the proposal suite's synthetic fixture setup, not its test cases.
        self.helper = proposal_fixtures.DeclarationProposalTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture = self.helper.fixture

    def proposal_and_reference(self, fields=None):
        fields = fields or ["currency", "total_amount"]
        evidence = self.helper.choose(fields)
        proposal = self.helper.build(fields, evidence)
        reference = {
            "draft_id": 1, "fields": fields,
            "expected_evidence_fingerprint": evidence["evidence_fingerprint"],
            "expected_proposal_fingerprint": proposal["proposal_fingerprint"],
            "reviewed_scope": True,
        }
        return proposal, reference

    def validate(self, declaration, reference, *, client_id=1, profile_id="ex-ie515-3.10"):
        with self.fixture.sessions() as db:
            return validate_form_source(db, 1, client_id, profile_id, declaration, reference)

    def test_current_unchanged_fields_are_preserved_and_deterministic_without_writes(self):
        proposal, reference = self.proposal_and_reference()
        with self.fixture.sessions() as db:
            before = deepcopy(db.get(OrderDraft, 1).extracted_data)
        writes = []

        def capture_write(_conn, _cursor, statement, _params, _context, _many):
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE", "REPLACE")):
                writes.append(statement.split(None, 1)[0])

        event.listen(self.fixture.engine, "before_cursor_execute", capture_write)
        try:
            with self.fixture.sessions() as db, patch.object(db, "commit", side_effect=AssertionError("commit called")):
                first = validate_form_source(db, 1, 1, "ex-ie515-3.10", proposal["declaration"], reference)
                second = validate_form_source(db, 1, 1, "ex-ie515-3.10", proposal["declaration"], reference)
        finally:
            event.remove(self.fixture.engine, "before_cursor_execute", capture_write)
        self.assertEqual(writes, [])
        self.assertEqual(first, second)
        self.assertEqual([item["state"] for item in first["applied_fields"]], ["preserved", "preserved"])
        self.assertEqual(first["proposal_fingerprint"], proposal["proposal_fingerprint"])
        self.assertEqual(first["catalog_sha256"], proposal["catalog_sha256"])
        self.assertEqual(first["saved_declaration_sha256"], packages._digest(proposal["declaration"]))
        self.assertEqual(first["scope_reviewed_by"], 1)
        self.assertEqual(first["snapshot_scope"], "initial_save_only")
        self.assertEqual(first["applied_fields"][0]["choice"], proposal["applied_fields"][0]["choice"])
        self.assertNotIn("ready_for_submission", first)
        with self.fixture.sessions() as db:
            self.assertEqual(db.get(OrderDraft, 1).extracted_data, before)
        self.assertNotIn("records", inspect_db(self.fixture.engine).get_table_names())

    def test_manual_override_and_removed_field_keep_original_choice_distinct(self):
        proposal, reference = self.proposal_and_reference()
        tree = deepcopy(proposal["declaration"])
        mapped_node(tree, "invoiceCurrency")["text"] = "USD"
        mapped_node(tree, "totalAmountInvoiced")["text"] = ""
        result = self.validate(tree, reference)
        fields = {item["field"]: item for item in result["applied_fields"]}
        self.assertEqual((fields["currency"]["state"], fields["currency"]["saved_value"]),
                         ("manual_override", "USD"))
        self.assertEqual((fields["total_amount"]["state"], fields["total_amount"]["saved_value"]),
                         ("removed", ""))
        self.assertEqual(fields["currency"]["value"], "EUR")
        self.assertNotEqual(result["saved_declaration_sha256"], packages._digest(proposal["declaration"]))

    def test_all_five_reviewed_paths_are_preserved_without_cross_field_inference(self):
        self.helper.delivery_instruction("VILNIUS")
        fields = ["currency", "total_amount", "incoterm", "incoterm_place", "gross_weight"]
        proposal, reference = self.proposal_and_reference(fields)
        result = self.validate(proposal["declaration"], reference)
        self.assertEqual({item["field"] for item in result["applied_fields"]}, set(fields))
        self.assertTrue(all(item["state"] == "preserved" and item["saved_value"] == item["value"]
                            for item in result["applied_fields"]))
        self.assertEqual({item["path"] for item in result["applied_fields"]},
                         {item["path"] for item in proposal["applied_fields"]})

    def test_absent_path_is_removed_and_other_edit_changes_only_saved_digest(self):
        proposal, reference = self.proposal_and_reference(["currency"])
        tree = deepcopy(proposal["declaration"])
        tree["children"] = [node for node in tree["children"] if node["tag"] != "invoiceCurrency"]
        self.assertEqual(self.validate(tree, reference)["applied_fields"][0]["state"], "removed")
        other = deepcopy(proposal["declaration"])
        mapped_node(other, "GoodsShipment", "GoodsItem")["children"].append(
            {"tag": "descriptionOfGoods", "text": "Employee entry", "children": []})
        result = self.validate(other, reference)
        self.assertEqual(result["applied_fields"][0]["state"], "preserved")
        self.assertNotEqual(result["saved_declaration_sha256"], packages._digest(proposal["declaration"]))

    def test_repeated_mapped_component_fails_closed(self):
        proposal, reference = self.proposal_and_reference(["incoterm"])
        tree = deepcopy(proposal["declaration"])
        shipment = mapped_node(tree, "GoodsShipment")
        shipment["children"].append(deepcopy(mapped_node(shipment, "DeliveryTerms")))
        with self.assertRaises(packages.DeclarationAttachmentValidationError) as error:
            self.validate(tree, reference)
        self.assertIn("preparation_form_source_path_ambiguous", error.exception.errors)

    def test_stale_evidence_fails(self):
        proposal, reference = self.proposal_and_reference(["currency"])
        with self.fixture.sessions() as db:
            doc = db.get(DraftDocument, 1)
            doc.extracted_fields = dict(doc.extracted_fields, currency="USD")
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.validate(proposal["declaration"], reference)

    def test_changed_document_bytes_fail_even_if_extracted_values_remain(self):
        proposal, reference = self.proposal_and_reference(["currency"])
        with self.fixture.sessions() as db:
            path = packages.get_imap_storage_dir() / db.get(DraftDocument, 1).storage_key
        path.write_bytes(b"changed synthetic bytes")
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.validate(proposal["declaration"], reference)

    def test_tampered_proposal_fingerprint_is_rejected(self):
        proposal, reference = self.proposal_and_reference(["currency"])
        reference["expected_proposal_fingerprint"] = "0" * 64
        with self.assertRaises(packages.DeclarationAttachmentConflictError) as error:
            self.validate(proposal["declaration"], reference)
        self.assertEqual(str(error.exception), "preparation_form_source_proposal_changed")

    def test_cross_client_and_wrong_profile_fail(self):
        proposal, reference = self.proposal_and_reference(["currency"])
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            self.validate(proposal["declaration"], reference, client_id=2)
        with self.assertRaises(packages.DeclarationAttachmentValidationError):
            self.validate(proposal["declaration"], reference, profile_id="im-invalid")

    def test_reference_contract_rejects_extra_or_unreviewed_input(self):
        proposal, reference = self.proposal_and_reference(["currency"])
        for change in ({"reviewed_scope": False}, {"reviewed_scope": 1}, {"reviewed_scope": 1.0},
                       {"reviewed_scope": "true"}, {"reviewed_scope": None}, {"fields": ["net_weight"]},
                       {"extra": "unsupported"}, {"draft_id": "1"}):
            bad = dict(reference, **change)
            with self.assertRaises(packages.DeclarationAttachmentValidationError):
                self.validate(proposal["declaration"], bad)


if __name__ == "__main__":
    unittest.main()
