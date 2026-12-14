"""Synthetic, read-only saved-form attachment reference preview."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from sqlalchemy import text

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation.attachment_preflight import inspect_attachment_preflight_in_session
from app.domain.preparation.record_adapter import reference_occurrences
from app.models import OrderDraft
import test_preparation_form_preflight as fixtures


class PreparationAttachmentPreflightTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.PreparationFormPreflightTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture = self.helper.fixture
        self.record_id = self.helper.record_id

    def inspect(self, actor=1):
        return self.helper.inspect(actor=actor)["attachment_preflight"]

    def selection(self):
        selected = self.helper.helper.helper.fixture.selection()
        with self.fixture.sessions() as db:
            selected["lrn"] = db.execute(text("SELECT lrn FROM records WHERE id=:id"),
                                         {"id": self.record_id}).scalar_one()
        return selected

    def prepare(self, selected=None):
        with patch.object(packages, "SessionLocal", self.fixture.sessions):
            state = packages.save_attachment_plan(1, 1, selected or self.selection())
            result = packages.build_declaration_attachment_package(1, 1)
            path = packages.get_declaration_attachment_package_path(1, 1)
        return state, result, path

    def set_canonical_references(self):
        def change(data):
            tree = data["metadata"]["declaration_template"]
            ship = next(c for c in tree["children"] if c["tag"] == "GoodsShipment")
            item = next(c for c in ship["children"] if c["tag"] == "GoodsItem")
            consignment = next(c for c in ship["children"] if c["tag"] == "Consignment")
            for parent, tag, code, number in (
                (ship, "SupportingDocument", "N380", "SYN-INV"),
                (item, "SupportingDocument", "N380", "SYN-INV"),
                (consignment, "TransportDocument", "N730", "SYN-CMR"),
            ):
                parent["children"].append({"tag": tag, "text": "", "children": [
                    {"tag": "type", "text": code, "children": []},
                    {"tag": "referenceNumber", "text": number, "children": []},
                ]})
        self.helper.modify_latest(change, version=2)

    def test_no_plan_is_unavailable_and_read_only(self):
        with self.fixture.sessions() as db:
            before = [db.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
                      for table in ("records", "record_datasets", "audit_log")]
        first = self.inspect()
        self.assertEqual(first, self.inspect())
        self.assertEqual(first["state"], "unavailable")
        self.assertIn("attachment_plan_missing", first["issues"])
        self.assertEqual(first["canonical_occurrences"], [])
        self.assertFalse(first["changed"] or first["ready_for_submission"]
                         or first["handoff_available"])
        with self.fixture.sessions() as db:
            after = [db.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
                     for table in ("records", "record_datasets", "audit_log")]
        self.assertEqual(before, after)

    def test_repeated_goods_reference_matches_once_in_presence_set(self):
        self.set_canonical_references()
        self.prepare()
        report = self.inspect()
        self.assertEqual(report["state"], "matched")
        self.assertTrue(report["comparison"]["matches"])
        self.assertEqual(len(report["canonical_occurrences"]), 3)
        self.assertEqual(len(report["plan_references"]), 3)
        self.assertEqual(report["plan_references"][2]["kind"], "additional")
        self.assertNotEqual(report["canonical_occurrences"][0]["path"],
                            report["canonical_occurrences"][2]["path"])
        self.assertEqual(report["package"]["state"], "prepared")
        self.assertEqual(len(report["package"]["zip_sha256"]), 64)
        self.assertEqual(report["unresolved_scopes"], ["reference_level_and_goods_membership",
            "date_and_page_binding", "business_rules"])

    def test_item_only_transport_matches_plan_with_indexed_path(self):
        self.set_canonical_references()
        self.prepare()
        def move(data):
            ship = next(c for c in data["metadata"]["declaration_template"]["children"]
                        if c["tag"] == "GoodsShipment")
            consignment = next(c for c in ship["children"] if c["tag"] == "Consignment")
            item = next(c for c in ship["children"] if c["tag"] == "GoodsItem")
            transport = next(c for c in consignment["children"] if c["tag"] == "TransportDocument")
            consignment["children"].remove(transport)
            item["children"].append(transport)
        self.helper.modify_latest(move, version=3)
        report = self.inspect()
        self.assertEqual(report["state"], "matched")
        self.assertTrue(report["comparison"]["matches"])
        self.assertIn("/GoodsItem[1]/TransportDocument[1]",
                      [r["path"][-len("/GoodsItem[1]/TransportDocument[1]"):]
                       for r in report["canonical_occurrences"]])

    def test_unplanned_item_transport_is_visible_mismatch(self):
        self.set_canonical_references()
        self.prepare()
        def add(data):
            ship = next(c for c in data["metadata"]["declaration_template"]["children"]
                        if c["tag"] == "GoodsShipment")
            item = next(c for c in ship["children"] if c["tag"] == "GoodsItem")
            item["children"].append({"tag": "TransportDocument", "text": "", "children": [
                {"tag": "type", "text": "N730", "children": []},
                {"tag": "referenceNumber", "text": "UNPLANNED", "children": []},
            ]})
        self.helper.modify_latest(add, version=3)
        report = self.inspect()
        self.assertEqual(report["state"], "mismatch")
        self.assertFalse(report["comparison"]["matches"])
        self.assertEqual(report["comparison"]["missing_in_plan"],
                         [{"kind": "transport", "code": "N730", "number": "UNPLANNED"}])

    def test_same_transport_at_consignment_and_two_items_keeps_all_paths(self):
        self.set_canonical_references()
        self.prepare()
        def repeat(data):
            ship = next(c for c in data["metadata"]["declaration_template"]["children"]
                        if c["tag"] == "GoodsShipment")
            consignment = next(c for c in ship["children"] if c["tag"] == "Consignment")
            item = next(c for c in ship["children"] if c["tag"] == "GoodsItem")
            transport = next(c for c in consignment["children"] if c["tag"] == "TransportDocument")
            item["children"].append(deepcopy(transport))
            ship["children"].append(deepcopy(item))
        self.helper.modify_latest(repeat, version=3)
        report = self.inspect()
        self.assertEqual(report["state"], "matched")
        self.assertTrue(report["comparison"]["matches"])
        paths = [r["path"] for r in report["canonical_occurrences"] if r["kind"] == "transport"]
        self.assertEqual(len(paths), 3)
        self.assertTrue(any(path.endswith("/Consignment[1]/TransportDocument[1]") for path in paths))
        self.assertTrue(any(path.endswith("/GoodsItem[1]/TransportDocument[1]") for path in paths))
        self.assertTrue(any(path.endswith("/GoodsItem[2]/TransportDocument[1]") for path in paths))

    def test_transport_under_other_parent_is_not_a_supported_occurrence(self):
        tree = {"tag": "Declaration", "text": "", "children": [{"tag": "Other", "text": "",
            "children": [{"tag": "TransportDocument", "text": "", "children": [
                {"tag": "type", "text": "N730", "children": []},
                {"tag": "referenceNumber", "text": "SYN-CMR", "children": []},
            ]}]}]}
        self.assertEqual(reference_occurrences(tree), [])

    def test_missing_form_references_and_wrong_lrn_are_mismatch(self):
        selected = self.selection()
        selected["lrn"] = "WRONG-LRN"
        self.prepare(selected)
        report = self.inspect()
        self.assertEqual(report["state"], "mismatch")
        self.assertFalse(report["identity"]["lrn_matches"])
        self.assertEqual(len(report["comparison"]["missing_in_form"]), 2)
        self.assertEqual(len(report["plan_references"]), 3)

    def test_stale_plan_after_source_change_is_unavailable_and_changes_fingerprint(self):
        self.set_canonical_references()
        self.prepare()
        original = self.inspect()
        with self.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            draft.extracted_data = dict(draft.extracted_data, summary={"changed": "synthetic"})
            db.commit()
        current = self.inspect()
        self.assertEqual(current["state"], "unavailable")
        self.assertIsNone(current["plan"])
        self.assertNotEqual(original["fingerprint"], current["fingerprint"])

    def test_missing_or_changed_package_is_unavailable(self):
        self.set_canonical_references()
        self.prepare()
        with self.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            draft.extracted_data = dict(draft.extracted_data,
                _attachment_package=None)
            db.commit()
        missing = self.inspect()
        self.assertEqual(missing["state"], "unavailable")
        self.assertTrue(missing["comparison"]["matches"])
        self.assertIn("attachment_package_unavailable", missing["issues"])

    def test_changed_package_bytes_are_unavailable(self):
        self.set_canonical_references()
        _, _, path = self.prepare()
        original = self.inspect()
        path.write_bytes(path.read_bytes() + b"changed")
        changed = self.inspect()
        self.assertEqual(changed["state"], "unavailable")
        self.assertNotEqual(original["fingerprint"], changed["fingerprint"])

    def test_foreign_client_cannot_inspect(self):
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            self.inspect(actor=2)

    def test_malformed_plan_fingerprint_is_diagnostic(self):
        with self.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            draft.extracted_data = dict(draft.extracted_data,
                                        _attachment_plan={"fingerprint": {"invalid": True}})
            db.commit()
        report = self.inspect()
        self.assertEqual(report["state"], "unavailable")
        self.assertIn("attachment_plan_unavailable", report["issues"])

    def test_nonfinite_fingerprint_is_diagnostic_without_persisting_invalid_json(self):
        with self.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            record = db.execute(text("SELECT lrn,mrn FROM records WHERE id=:id"),
                                {"id": self.record_id}).mappings().one()
            raw = db.execute(text("SELECT dataset_json FROM record_datasets WHERE record_id=:id "
                                  "ORDER BY version_no DESC LIMIT 1"),
                             {"id": self.record_id}).scalar_one()
            tree = json.loads(raw)["metadata"]["declaration_template"]
            draft.extracted_data = dict(draft.extracted_data,
                                        _attachment_plan={"fingerprint": float("nan")})
            with db.no_autoflush:
                report = inspect_attachment_preflight_in_session(db, draft, 1, record, tree)
            self.assertEqual(report["state"], "unavailable")
            self.assertIn("attachment_plan_unavailable", report["issues"])
            db.rollback()


if __name__ == "__main__":
    unittest.main()
