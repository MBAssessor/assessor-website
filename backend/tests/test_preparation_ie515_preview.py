"""Full pinned IE515 XSD preview of a linked draft, without export authority."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from sqlalchemy import text

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import form_preflight
from app.domain.preparation.ie515_preview import preview_ie515
from app.models import DraftDocument
from app.services import ex_xsd_check, ie515_export
import test_ie515_export as export_fixture
import test_preparation_form_preflight as fixtures


class PreparationIe515PreviewTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.PreparationFormPreflightTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture = self.helper.fixture
        self.record_id = self.helper.record_id
        self.enterContext(patch.object(packages, "SessionLocal", self.fixture.sessions))

    def set_full_tree(self):
        full = export_fixture.dataset()["metadata"]["declaration_template"]
        self.helper.modify_latest(
            lambda data: data["metadata"].update(declaration_template=deepcopy(full)), version=2)

    def preflight(self):
        return self.helper.inspect()

    def payload(self, report=None, role="declarant"):
        report = report or self.preflight()
        return {"expected_dataset_id": report["dataset_id"],
                "expected_dataset_sha256": report["dataset_sha256"],
                "expected_preflight_fingerprint": report["fingerprint"],
                "sender_role": role}

    def preview(self, payload, actor=1):
        return preview_ie515(1, actor, self.record_id, **payload)

    def test_full_pinned_schema_checks_current_draft_without_writes(self):
        self.set_full_tree()
        report = self.preflight()
        with self.fixture.sessions() as db:
            before = [db.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
                      for table in ("records", "record_datasets", "audit_log")]
            original = db.execute(text("SELECT dataset_json,dataset_sha256,status FROM record_datasets "
                                       "WHERE id=:id"), {"id": report["dataset_id"]}).one()
        first = self.preview(self.payload(report))
        second = self.preview(self.payload(report))
        self.assertEqual(first["state"], "valid")
        self.assertTrue(first["checked"] and first["valid"] and first["full_scope"])
        self.assertTrue(first["envelope_checked"])
        self.assertEqual(first["xsd_scope"], "IE515_FULL_DOCUMENT")
        self.assertEqual(len(first["schema_hashes"]), 4)
        self.assertEqual(first["issues"], [])
        self.assertEqual(len(first["xml_sha256"]), 64)
        self.assertNotEqual(first["xml_sha256"], second["xml_sha256"])
        self.assertNotEqual(first["envelope_sha256"], second["envelope_sha256"])
        self.assertNotEqual(first["preview_fingerprint"], second["preview_fingerprint"])
        self.assertFalse(first["changed"] or first["business_rules_checked"]
                         or first["ready_for_submission"] or first["handoff_available"])
        self.assertEqual(self.preflight()["fingerprint"], report["fingerprint"])
        with self.fixture.sessions() as db:
            after = [db.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
                     for table in ("records", "record_datasets", "audit_log")]
            self.assertEqual(before, after)
            self.assertEqual(db.execute(text("SELECT dataset_json,dataset_sha256,status "
                                             "FROM record_datasets WHERE id=:id"),
                                           {"id": report["dataset_id"]}).one(), original)

    def test_invalid_saved_value_produces_full_schema_diagnostics(self):
        self.set_full_tree()
        def invalid(data):
            ship = next(c for c in data["metadata"]["declaration_template"]["children"]
                        if c["tag"] == "GoodsShipment")
            item = next(c for c in ship["children"] if c["tag"] == "GoodsItem")
            next(c for c in item["children"] if c["tag"] == "netMass")["text"] = "BAD"
        self.helper.modify_latest(invalid, version=3)
        result = self.preview(self.payload())
        self.assertEqual(result["state"], "invalid")
        self.assertTrue(result["checked"] and result["full_scope"])
        self.assertFalse(result["valid"])
        self.assertTrue(any("netMass" in issue["path"] or "netMass" in issue["message"]
                            for issue in result["issues"]))

    def test_missing_selected_sender_identity_is_bound_unavailable(self):
        self.set_full_tree()
        result = self.preview(self.payload(role="representative"))
        self.assertEqual(result["state"], "unavailable")
        self.assertFalse(result["checked"])
        self.assertEqual(result["issues"], [{"path": "/IE515/Declaration/Representative/identificationNumber",
                                              "message": "sender_identity_required"}])
        self.assertIsNone(result["xml_sha256"])
        self.assertEqual(result["base_preflight_fingerprint"], self.preflight()["fingerprint"])

    def test_corrupt_pin_is_unavailable_not_valid(self):
        self.set_full_tree()
        with patch.object(ex_xsd_check, "PINS", {"IE515.xsd": "0" * 64}):
            result = self.preview(self.payload())
        self.assertEqual(result["state"], "unavailable")
        self.assertFalse(result["checked"] or result["valid"] or result["full_scope"])
        self.assertTrue(result["issues"])

    def test_envelope_check_is_required_for_valid_full_scope(self):
        self.set_full_tree()
        original_check = ie515_export.check_ie515_document

        def unchecked_envelope(xml):
            result = original_check(xml)
            result["envelope_checked"] = False
            return result

        with patch.object(ie515_export, "check_ie515_document", side_effect=unchecked_envelope):
            result = self.preview(self.payload())
        self.assertEqual(result["state"], "unavailable")
        self.assertFalse(result["valid"] or result["full_scope"] or result["envelope_checked"])

    def test_stale_dataset_sha_or_preflight_fingerprint_rejected(self):
        self.set_full_tree()
        report = self.preflight()
        for changed in ({"expected_dataset_id": report["dataset_id"] + 1},
                        {"expected_dataset_sha256": "0" * 64},
                        {"expected_preflight_fingerprint": "0" * 64}):
            with self.subTest(changed=changed):
                with self.assertRaises(packages.DeclarationAttachmentConflictError):
                    self.preview(dict(self.payload(report), **changed))
        self.helper.modify_latest(lambda data: data["metadata"].update(source_name="edited"), version=3)
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.preview(self.payload(report))

    def test_source_change_during_generator_fails_final_recheck_and_rolls_back(self):
        self.set_full_tree()
        report = self.preflight()
        with self.fixture.sessions() as db:
            original_name = db.get(DraftDocument, 1).filename
            audit_count = db.execute(text("SELECT COUNT(*) FROM audit_log")).scalar_one()
        original_inspect = form_preflight.inspect_saved_form_preflight_in_session
        original_build = ie515_export.build_ie515_export
        session = {}

        def inspected(db, *args):
            session["db"] = db
            return original_inspect(db, *args)

        def changed_build(*args, **kwargs):
            built = original_build(*args, **kwargs)
            session["db"].get(DraftDocument, 1).filename = "changed-during-preview.pdf"
            session["db"].flush()
            return built

        with patch.object(form_preflight, "inspect_saved_form_preflight_in_session",
                          side_effect=inspected), patch.object(ie515_export, "build_ie515_export",
                                                         side_effect=changed_build):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.preview(self.payload(report))
        with self.fixture.sessions() as db:
            self.assertEqual(db.get(DraftDocument, 1).filename, original_name)
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM audit_log")).scalar_one(), audit_count)
        self.assertEqual(self.preflight()["fingerprint"], report["fingerprint"])

    def test_foreign_actor_and_noneditable_record_are_rejected(self):
        self.set_full_tree()
        payload = self.payload()
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            self.preview(payload, actor=2)
        with self.fixture.sessions() as db:
            db.execute(text("UPDATE records SET is_archived=:archived WHERE id=:id"),
                       {"id": self.record_id, "archived": True})
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.preview(payload)

    def test_mrn_and_frozen_dataset_cannot_preview(self):
        self.set_full_tree()
        payload = self.payload()
        with self.fixture.sessions() as db:
            db.execute(text("UPDATE records SET mrn='SYN-MRN' WHERE id=:id"),
                       {"id": self.record_id})
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.preview(payload)
        with self.fixture.sessions() as db:
            db.execute(text("UPDATE records SET mrn=NULL WHERE id=:id"), {"id": self.record_id})
            db.execute(text("UPDATE record_datasets SET status='frozen' WHERE record_id=:id"),
                       {"id": self.record_id})
            db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            self.preview(payload)


if __name__ == "__main__":
    unittest.main()
