"""Synthetic summary → canonical EX draft proposal; no Records or delivery writes."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from sqlalchemy import inspect as inspect_db
import test_preparation_source_choices as fixtures
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation.declaration_proposal import build_declaration_proposal
from app.domain.preparation.evidence import inspect_sources
from app.domain.preparation.source_choices import apply_source_choices
from app.models import DraftDocument, OrderDraft, InboundMessage
from app.domain.preparation import clarifications


def leaf(tree, *path):
    for tag in path:
        tree = next(child for child in tree["children"] if child["tag"] == tag)
    return tree["text"]


class DeclarationProposalTests(unittest.TestCase):
    def test_reviewed_delivery_place_maps_exactly_without_country_or_unlocode(self):
        self.delivery_instruction("LT VILNIUS ŽIRNIŲ G.")
        evidence = self.choose(["incoterm", "incoterm_place"])
        proposal = self.build(["incoterm", "incoterm_place"], evidence)
        tree = proposal["declaration"]
        self.assertEqual(leaf(tree, "GoodsShipment", "DeliveryTerms", "location"), "LT VILNIUS ŽIRNIŲ G.")
        self.assertEqual(leaf(tree, "GoodsShipment", "DeliveryTerms", "incotermCode"), "FCA")
        self.assertFalse(leaf(tree, "GoodsShipment", "DeliveryTerms", "country"))
        self.assertFalse(leaf(tree, "GoodsShipment", "DeliveryTerms", "unLocode"))
        self.assertFalse(proposal["record_created"] or proposal["ready_for_submission"])

    def test_delivery_place_requires_reviewed_term_and_never_truncates_long_text(self):
        self.delivery_instruction("V" * 36)
        evidence = self.choose(["incoterm_place"])
        with self.assertRaises(packages.DeclarationAttachmentValidationError):
            self.build(["incoterm_place"], evidence)
        with self.assertRaises(packages.DeclarationAttachmentValidationError):
            self.build(["incoterm", "incoterm_place"], evidence)
        evidence = self.choose(["incoterm", "incoterm_place"])
        with self.assertRaises(packages.DeclarationAttachmentValidationError) as error:
            self.build(["incoterm", "incoterm_place"], evidence)
        self.assertIn("proposal_delivery_location_too_long", error.exception.errors)
        with self.fixture.sessions() as db:
            self.assertEqual(db.get(OrderDraft, 1).extracted_data["summary"]["instructions"]["incoterm_place"], "V" * 36)

    def delivery_instruction(self, place):
        self.enterContext(patch.object(clarifications, "get_imap_storage_dir", lambda: self.fixture.root))
        mail = self.fixture.root / "synthetic-delivery.eml"
        mail.write_bytes(("From: synthetic@example.invalid\nContent-Type: text/plain; charset=utf-8\n\nIncoterms: FCA " + place + "\n").encode("utf-8"))
        with self.fixture.sessions() as db:
            doc = db.get(DraftDocument, 1)
            doc.extracted_fields = {key: value for key, value in doc.extracted_fields.items() if key != "incoterm"}
            db.add(InboundMessage(id=10, provider="synthetic", provider_message_id="delivery-10",
                from_email="synthetic@example.invalid", client_id=1, raw_storage_path=str(mail), status="new"))
            db.flush()
            db.get(OrderDraft, 1).inbound_message_id = 10
            db.commit()

    def test_all_five_fields_pass_the_api_contract_and_current_source_checks(self):
        from app.domain.preparation.contracts import DeclarationProposalIn
        self.delivery_instruction("VILNIUS")
        fields = ["currency", "total_amount", "incoterm", "incoterm_place", "gross_weight"]
        evidence = self.choose(fields)
        payload = DeclarationProposalIn(fields=fields, expected_evidence_fingerprint=evidence["evidence_fingerprint"], reviewed_scope=True)
        result = build_declaration_proposal(1, 1, **payload.model_dump())
        self.assertEqual(len(result["applied_fields"]), 5)

    def setUp(self):
        self.helper = fixtures.SourceChoiceTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture = self.helper.fixture
        with self.fixture.sessions() as db:
            doc = db.get(DraftDocument, 1)
            doc.extracted_fields = dict(doc.extracted_fields, gross_weight="24.125", net_weight="22.000",
                                        package_count="10", incoterm="FCA")
            db.commit()

    def choose(self, fields):
        evidence = inspect_sources(1, 1)
        apply_source_choices(1, 1, self.helper.choices(evidence, set(fields)),
                             evidence["evidence_fingerprint"], "Synthetic scope review")
        return inspect_sources(1, 1)

    def build(self, fields, evidence=None, actor=1):
        evidence = evidence or inspect_sources(1, 1)
        return build_declaration_proposal(1, actor, fields, evidence["evidence_fingerprint"], True)

    def test_exact_choices_fill_canonical_paths_without_guessing_or_writes(self):
        fields = ["currency", "total_amount", "incoterm", "gross_weight"]
        evidence = self.choose(fields + ["net_weight", "package_count", "invoice_number"])
        with self.fixture.sessions() as db:
            before = deepcopy(db.get(OrderDraft, 1).extracted_data)
        proposal = self.build(fields, evidence)
        self.assertEqual(proposal["profile_id"], "ex-ie515-3.10")
        tree = proposal["declaration"]
        self.assertEqual(leaf(tree, "invoiceCurrency"), "EUR")
        self.assertEqual(leaf(tree, "totalAmountInvoiced"), "123.45")
        self.assertEqual(leaf(tree, "GoodsShipment", "DeliveryTerms", "incotermCode"), "FCA")
        self.assertEqual(leaf(tree, "GoodsShipment", "Consignment", "grossMass"), "24.125")
        self.assertFalse(leaf(tree, "GoodsShipment", "GoodsItem", "netMass"))
        self.assertFalse(leaf(tree, "GoodsShipment", "GoodsItem", "descriptionOfGoods"))
        self.assertEqual(len(proposal["applied_fields"]), 4)
        self.assertIn("net_weight", proposal["unmapped_summary_fields"])
        self.assertTrue(proposal["inspection"]["issue_count"])
        self.assertFalse(proposal["ready_for_submission"])
        self.assertFalse(proposal["record_created"])
        self.assertEqual(proposal, self.build(fields, evidence))
        with self.fixture.sessions() as db:
            self.assertEqual(before, db.get(OrderDraft, 1).extracted_data)
        self.assertNotIn("records", inspect_db(self.fixture.engine).get_table_names())

    def test_requires_current_explicit_choice_and_full_evidence(self):
        with self.assertRaises(packages.DeclarationAttachmentValidationError):
            self.build(["currency"])
        evidence = self.choose(["currency"])
        with self.fixture.sessions() as db:
            doc = db.get(DraftDocument, 1)
            doc.extracted_fields = dict(doc.extracted_fields, currency="USD")
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.build(["currency"], evidence)
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.build(["currency"])

    def test_manual_summary_change_cannot_masquerade_as_reviewed_source(self):
        self.choose(["total_amount"])
        with self.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            changed = deepcopy(draft.extracted_data)
            changed["summary"]["invoice"]["total_amount"] = "999.00"
            draft.extracted_data = changed
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.build(["total_amount"])

    def test_same_selected_value_after_context_change_needs_fresh_apply(self):
        self.choose(["currency"])
        with self.fixture.sessions() as db:
            doc = db.get(DraftDocument, 1)
            doc.extracted_fields = dict(doc.extracted_fields, total_amount="777.00")
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.build(["currency"])
        evidence = self.choose(["currency"])
        self.assertEqual(leaf(self.build(["currency"], evidence)["declaration"], "invoiceCurrency"), "EUR")

    def test_aggregate_item_mapping_unreviewed_scope_and_other_client_rejected(self):
        evidence = self.choose(["currency", "net_weight"])
        for fields, reviewed in [(["net_weight"], True), (["currency"], False), (["currency", "currency"], True)]:
            with self.assertRaises(packages.DeclarationAttachmentValidationError):
                build_declaration_proposal(1, 1, fields, evidence["evidence_fingerprint"], reviewed)
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            self.build(["currency"], evidence, actor=2)

    def test_changed_bytes_and_receipt_block_proposal_even_if_summary_unchanged(self):
        self.choose(["currency"])
        with self.fixture.sessions() as db:
            path = packages.get_imap_storage_dir() / db.get(DraftDocument, 1).storage_key
        path.write_bytes(b"changed synthetic bytes")
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.build(["currency"])


if __name__ == "__main__":
    unittest.main()
