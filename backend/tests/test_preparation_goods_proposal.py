"""Synthetic reviewed Office rows into a bounded EX goods description draft."""
from copy import deepcopy
import unittest

from sqlalchemy import event, select

import test_preparation_invoice_lines as line_fixtures
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation.contracts import DeclarationProposalIn
from app.domain.preparation.declaration_proposal import build_declaration_proposal
from app.domain.preparation.declaration_proposal import build_declaration_proposal_in_session
from app.domain.preparation.form_source import validate_form_source
from app.domain.preparation.invoice_lines import inspect_invoice_lines
from app.models import DraftDocument, OrderDraft
from app.models.document_ingest import DocumentIngest


def child(node, tag):
    return next(item for item in node["children"] if item["tag"] == tag)


def goods(tree):
    return [item for item in child(tree, "GoodsShipment")["children"] if item["tag"] == "GoodsItem"]


class GoodsProposalTests(unittest.TestCase):
    def setUp(self):
        self.helper = line_fixtures.InvoiceLineTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture = self.helper.fixture

    def selection(self, order=(0, 1)):
        evidence = inspect_invoice_lines(1, 1)
        ids = [evidence["candidates"][index]["candidate_id"] for index in order]
        return evidence, ids

    def build(self, evidence, ids, *, fields=None, actor=1):
        return build_declaration_proposal(1, actor, [] if fields is None else fields,
            evidence["evidence_fingerprint"], True, ids, evidence["line_evidence_fingerprint"])

    def reference(self, evidence, ids, proposal):
        return {"draft_id": 1, "fields": [], "goods_candidate_ids": ids,
                "expected_evidence_fingerprint": evidence["evidence_fingerprint"],
                "expected_line_evidence_fingerprint": evidence["line_evidence_fingerprint"],
                "expected_proposal_fingerprint": proposal["proposal_fingerprint"],
                "reviewed_scope": True}

    def test_removed_and_renumbered_item_has_unresolved_source_attribution(self):
        evidence, ids = self.selection()
        proposal = self.build(evidence, ids)
        saved = deepcopy(proposal["declaration"])
        shipment = child(saved, "GoodsShipment")
        first, second = goods(saved)
        shipment["children"].remove(first)
        child(second, "goodsItemNumber")["text"] = "1"
        with self.fixture.sessions() as db:
            result = validate_form_source(db, 1, 1, "ex-ie515-3.10", saved, self.reference(evidence, ids, proposal))
        self.assertEqual([item["state"] for item in result["applied_goods"]], ["unresolved", "unresolved"])

    def test_artifact_change_during_catalog_inspection_is_read_fresh(self):
        from unittest.mock import patch
        from app.domain.preparation import declaration_proposal as module
        evidence, ids = self.selection()
        original = module.inspect
        def inspect_and_change(*args):
            result = original(*args)
            self.helper.mutate_artifact(lambda artifact: artifact["structured_rows"][1]["cells"][0].update(text="Changed during inspection"))
            return result
        with patch.object(module, "inspect", side_effect=inspect_and_change):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.build(evidence, ids)

    def test_exact_literal_descriptions_follow_explicit_order_only(self):
        evidence, ids = self.selection((1, 0))
        self.assertTrue(all(item["description_transfer_available"] for item in evidence["candidates"]))
        payload = DeclarationProposalIn(fields=[], goods_candidate_ids=ids,
            expected_evidence_fingerprint=evidence["evidence_fingerprint"],
            expected_line_evidence_fingerprint=evidence["line_evidence_fingerprint"], reviewed_scope=True)
        with self.fixture.sessions() as db:
            before = deepcopy(db.get(OrderDraft, 1).extracted_data)
        proposal = build_declaration_proposal(1, 1, **payload.model_dump())
        items = goods(proposal["declaration"])
        self.assertEqual(len(items), 2)
        self.assertEqual([child(item, "goodsItemNumber")["text"] for item in items], ["1", "2"])
        self.assertEqual([child(item, "descriptionOfGoods")["text"] for item in items],
                         ["Synthetic goods B", "Synthetic goods A"])
        for item in items:
            self.assertEqual(child(item, "netMass")["text"], "")
            self.assertEqual(child(item, "supplementaryUnits")["text"], "")
        self.assertEqual(proposal["goods_candidate_ids"], ids)
        self.assertEqual([item["order"] for item in proposal["applied_goods"]], [1, 2])
        self.assertEqual(proposal["line_evidence_fingerprint"], evidence["line_evidence_fingerprint"])
        self.assertFalse(proposal["ready_for_submission"] or proposal["record_created"])
        with self.fixture.sessions() as db:
            self.assertEqual(db.get(OrderDraft, 1).extracted_data, before)

    def test_proposal_and_save_read_same_transaction_without_writes(self):
        evidence, ids = self.selection()
        writes = []

        def capture_write(_conn, _cursor, statement, _params, _context, _many):
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE", "REPLACE")):
                writes.append(statement.split(None, 1)[0])

        event.listen(self.fixture.engine, "before_cursor_execute", capture_write)
        try:
            with self.fixture.sessions() as db:
                proposal = build_declaration_proposal_in_session(db, 1, 1, [],
                    evidence["evidence_fingerprint"], True, ids, evidence["line_evidence_fingerprint"])
                provenance = validate_form_source(db, 1, 1, "ex-ie515-3.10",
                    proposal["declaration"], self.reference(evidence, ids, proposal))
        finally:
            event.remove(self.fixture.engine, "before_cursor_execute", capture_write)
        self.assertEqual(writes, [])
        self.assertEqual(provenance["applied_goods"][0]["state"], "preserved")

    def test_save_provenance_preserved_override_removed_and_number_ambiguity(self):
        evidence, ids = self.selection()
        proposal = self.build(evidence, ids)
        reference = self.reference(evidence, ids, proposal)
        with self.fixture.sessions() as db:
            preserved = validate_form_source(db, 1, 1, "ex-ie515-3.10", proposal["declaration"], reference)
        self.assertEqual([item["state"] for item in preserved["applied_goods"]], ["preserved", "preserved"])
        self.assertEqual([item["source"]["document_id"] for item in preserved["applied_goods"]], [1, 1])
        self.assertEqual(preserved["goods_candidate_ids"], ids)
        changed = deepcopy(proposal["declaration"])
        child(goods(changed)[0], "descriptionOfGoods")["text"] = "Employee correction"
        child(goods(changed)[1], "descriptionOfGoods")["text"] = ""
        with self.fixture.sessions() as db:
            result = validate_form_source(db, 1, 1, "ex-ie515-3.10", changed, reference)
        self.assertEqual([item["state"] for item in result["applied_goods"]], ["manual_override", "removed"])
        reordered = deepcopy(proposal["declaration"])
        goods_nodes = goods(reordered)
        shipment = child(reordered, "GoodsShipment")
        first = shipment["children"].index(goods_nodes[0])
        shipment["children"][first:first + 2] = list(reversed(goods_nodes))
        with self.fixture.sessions() as db:
            ambiguous = validate_form_source(db, 1, 1, "ex-ie515-3.10", reordered, reference)
        self.assertEqual([item["state"] for item in ambiguous["applied_goods"]], ["unresolved", "unresolved"])
        self.assertEqual([item["number_state"] for item in ambiguous["applied_goods"]],
                         ["manual_override", "manual_override"])
        self.assertTrue(all(item["attribution_issue"] == "goods_item_order_or_number_ambiguous"
                            for item in ambiguous["applied_goods"]))

    def test_artifact_change_rejected_during_proposal_and_save(self):
        evidence, ids = self.selection()
        proposal = self.build(evidence, ids)
        reference = self.reference(evidence, ids, proposal)
        self.helper.mutate_artifact(lambda artifact: artifact["structured_rows"][1]["cells"][0].update(text="Changed"))
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.build(evidence, ids)
        with self.fixture.sessions() as db:
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                validate_form_source(db, 1, 1, "ex-ie515-3.10", proposal["declaration"], reference)

    def test_other_cached_duplicate_and_multi_document_are_rejected(self):
        evidence, ids = self.selection()
        with self.assertRaises(packages.DeclarationAttachmentValidationError):
            self.build(evidence, [ids[0], ids[0]])
        with self.fixture.sessions() as db:
            db.get(DraftDocument, 1).doc_code = "OTHER"
            db.commit()
        other = inspect_invoice_lines(1, 1)
        self.assertFalse(other["candidates"][0]["description_transfer_available"])
        with self.assertRaises(packages.DeclarationAttachmentValidationError):
            self.build(other, [other["candidates"][0]["candidate_id"]])
        with self.fixture.sessions() as db:
            doc = db.get(DraftDocument, 1)
            doc.doc_code = "INV"
            doc.filename = "synthetic-invoice.xls"
            job = db.scalar(select(DocumentIngest))
            artifact = deepcopy(job.extraction)
            artifact["method"] = "xls_cells"
            for row in artifact["structured_rows"]:
                row["source"] = {"kind": "xls", "sheet": row["source"]["sheet"], "row": row["source"]["row"]}
                for cell in row["cells"]:
                    cell["kind"] = "cached_or_literal"
                    cell.pop("coordinate", None)
            job.extraction = artifact
            db.commit()
        cached = inspect_invoice_lines(1, 1)
        self.assertFalse(cached["candidates"][0]["description_transfer_available"])
        with self.assertRaises(packages.DeclarationAttachmentValidationError):
            self.build(cached, [cached["candidates"][0]["candidate_id"]])

        with self.fixture.sessions() as db:
            db.get(DraftDocument, 1).filename = "synthetic-invoice.xlsx"
            job = db.scalar(select(DocumentIngest))
            artifact = deepcopy(job.extraction)
            artifact["method"] = "xlsx_cells"
            artifact["structured_rows"] = line_fixtures.rows()
            job.extraction = artifact
            db.commit()
        self.fixture.add_document(2, b"synthetic second invoice", "second.xlsx")
        with self.fixture.sessions() as db:
            db.get(DraftDocument, 2).doc_code = "PROFORMA"
            job = db.scalar(select(DocumentIngest).where(DocumentIngest.draft_document_id == 2))
            job.extraction = {"method": "xlsx_cells", "text": "Synthetic",
                              "structured_rows": line_fixtures.rows()[:2], "structured_rows_limited": False}
            db.commit()
        multi = inspect_invoice_lines(1, 1)
        mixed_ids = [next(item["candidate_id"] for item in multi["candidates"] if item["document_id"] == doc_id)
                     for doc_id in (1, 2)]
        with self.assertRaises(packages.DeclarationAttachmentValidationError):
            self.build(multi, mixed_ids)

    def test_contract_empty_fields_requires_goods_and_foreign_actor_denied(self):
        evidence, ids = self.selection()
        with self.assertRaises(ValueError):
            DeclarationProposalIn(fields=[], expected_evidence_fingerprint=evidence["evidence_fingerprint"], reviewed_scope=True)
        with self.assertRaises(ValueError):
            DeclarationProposalIn(fields=[], goods_candidate_ids=[ids[0], ids[0]],
                expected_line_evidence_fingerprint=evidence["line_evidence_fingerprint"],
                expected_evidence_fingerprint=evidence["evidence_fingerprint"], reviewed_scope=True)
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            self.build(evidence, ids, actor=2)

    def test_overlong_description_and_unresolved_formula_do_not_transfer(self):
        self.helper.mutate_artifact(lambda artifact: artifact["structured_rows"][1]["cells"][0].update(text="X" * 513))
        long_view = inspect_invoice_lines(1, 1)
        self.assertFalse(long_view["candidates"][0]["description_transfer_available"])
        with self.assertRaises(packages.DeclarationAttachmentValidationError):
            self.build(long_view, [long_view["candidates"][0]["candidate_id"]])
        self.helper.mutate_artifact(lambda artifact: artifact["structured_rows"][1]["cells"][0].update(
            text="", kind="formula_unresolved"))
        formula_view = inspect_invoice_lines(1, 1)
        self.assertFalse(any(item["location"]["row"] == 2 for item in formula_view["candidates"]))


if __name__ == "__main__":
    unittest.main()
