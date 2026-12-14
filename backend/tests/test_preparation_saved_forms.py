"""Historical saved-form pointer integrity on a synthetic local database."""
import hashlib
import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from sqlalchemy import text

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import saved_forms
from app.domain.preparation.form_source import validate_form_source
from app.models import OrderDraft
import test_preparation_form_save as fixtures


class SavedFormLinksTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.PreparationFormSaveTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture = self.helper.fixture

    def _record(self, db, record_id=101, client_id=1, proposal_fingerprint=None):
        tree = deepcopy(self.helper.payload.declaration)
        proof = validate_form_source(db, 1, 1, self.helper.proposal["profile_id"],
                                     tree, self.helper.reference)
        if proposal_fingerprint:
            proof["proposal_fingerprint"] = proposal_fingerprint
        proof.update(origin_record_id=record_id, origin_version_no=1)
        db.execute(text("INSERT INTO records(id,client_id,record_type,status,lrn,mrn) "
                        "VALUES(:id,:cid,'EX','draft',:lrn,NULL)"),
                   {"id": record_id, "cid": client_id, "lrn": f"SYN-{record_id}"})
        dataset = {"metadata": {"preparation_source_v1": proof,
                                "declaration_template": tree}}
        encoded = json.dumps(dataset, ensure_ascii=False, sort_keys=True)
        db.execute(text("INSERT INTO record_datasets(record_id,version_no,dataset_json,"
                        "dataset_sha256,status) VALUES(:id,1,:data,:sha,'draft')"),
                   {"id": record_id, "data": encoded,
                    "sha": hashlib.sha256(encoded.encode()).hexdigest()})
        return proof

    def _inspect(self):
        with patch.object(packages, "SessionLocal", self.fixture.sessions):
            return saved_forms.inspect_saved_forms(1, 1)

    def test_link_is_uncommitted_and_inspection_is_read_only(self):
        with self.fixture.sessions() as db:
            proof = self._record(db)
            with patch.object(db, "commit", side_effect=AssertionError("commit forbidden")):
                item = saved_forms.link_saved_form(db, 1, 1, proof, 101)
            self.assertEqual(item["record_id"], 101)
            self.assertEqual(len(db.get(OrderDraft, 1).extracted_data[saved_forms.LEDGER_KEY]["items"]), 1)
            db.rollback()
        self.assertEqual(self._inspect()["items"], [])
        with self.fixture.sessions() as db:
            proof = self._record(db)
            saved_forms.link_saved_form(db, 1, 1, proof, 101)
            db.commit()
        before = self._inspect()
        self.assertEqual(before["items"][0]["lrn"], "SYN-101")
        self.assertEqual(before["items"][0]["latest_version_no"], 1)
        self.assertFalse(before["changed"] or before["ready_for_submission"])
        self.assertEqual(before, self._inspect())

    def test_duplicate_rejected_but_distinct_proposals_remain_separate(self):
        with self.fixture.sessions() as db:
            first = self._record(db)
            saved_forms.link_saved_form(db, 1, 1, first, 101)
            with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError,
                                        "preparation_form_already_saved"):
                saved_forms.ensure_no_duplicate_form(db, 1, 1, first["proposal_fingerprint"])
            second = self._record(db, 102, proposal_fingerprint="a" * 64)
            saved_forms.ensure_no_duplicate_form(db, 1, 1, second["proposal_fingerprint"])
            saved_forms.link_saved_form(db, 1, 1, second, 102)
            db.commit()
        result = self._inspect()
        self.assertEqual([i["record_id"] for i in result["items"]], [101, 102])
        self.assertTrue(all(i["available"] for i in result["items"]))
        self.assertNotIn("associated", result)

    def test_missing_foreign_and_corrupt_origin_are_unavailable_without_details(self):
        with self.fixture.sessions() as db:
            first = self._record(db)
            saved_forms.link_saved_form(db, 1, 1, first, 101)
            second = self._record(db, 102, proposal_fingerprint="a" * 64)
            saved_forms.link_saved_form(db, 1, 1, second, 102)
            third = self._record(db, 103, proposal_fingerprint="b" * 64)
            saved_forms.link_saved_form(db, 1, 1, third, 103)
            db.commit()
        with self.fixture.sessions() as db:
            db.execute(text("DELETE FROM record_datasets WHERE record_id=101"))
            db.execute(text("DELETE FROM records WHERE id=101"))
            db.execute(text("UPDATE records SET client_id=2,lrn='SECRET-FOREIGN' WHERE id=102"))
            db.execute(text("UPDATE record_datasets SET dataset_sha256=:sha WHERE record_id=103"),
                       {"sha": "0" * 64})
            db.commit()
        result = self._inspect()
        self.assertEqual(result["items"], [
            {"record_id": i, "available": False, "issue": "preparation_saved_form_unavailable"}
            for i in (101, 102, 103)])
        self.assertNotIn("SECRET-FOREIGN", repr(result))

    def test_changed_origin_tree_with_recomputed_dataset_sha_is_unavailable(self):
        with self.fixture.sessions() as db:
            proof = self._record(db)
            saved_forms.link_saved_form(db, 1, 1, proof, 101)
            db.commit()
        with self.fixture.sessions() as db:
            row = db.execute(text("SELECT dataset_json FROM record_datasets WHERE record_id=101")).scalar_one()
            dataset = json.loads(row)
            dataset["metadata"]["declaration_template"]["children"][0]["text"] = "tampered"
            encoded = json.dumps(dataset, ensure_ascii=False, sort_keys=True)
            db.execute(text("UPDATE record_datasets SET dataset_json=:data,dataset_sha256=:sha "
                            "WHERE record_id=101"),
                       {"data": encoded, "sha": hashlib.sha256(encoded.encode()).hexdigest()})
            db.commit()
        self.assertEqual(self._inspect()["items"], [{"record_id": 101, "available": False,
                                                      "issue": "preparation_saved_form_unavailable"}])

    def test_ledger_malformed_or_over_limit_fails_closed(self):
        for ledger in ({"version": 2, "items": []},
                       {"version": 1, "items": [{}]},
                       {"version": 1, "items": [{}] * 101}):
            with self.subTest(ledger=ledger):
                with self.fixture.sessions() as db:
                    draft = db.get(OrderDraft, 1)
                    draft.extracted_data = {**draft.extracted_data,
                                            saved_forms.LEDGER_KEY: ledger}
                    db.flush()
                    with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError,
                                                "preparation_form_saves_invalid"):
                        saved_forms.ensure_no_duplicate_form(db, 1, 1, "f" * 64)
                    db.rollback()

    def test_same_client_access_enforced_before_ledger_or_records(self):
        with self.fixture.sessions() as db:
            with self.assertRaises(packages.DeclarationAttachmentAccessError):
                saved_forms.ensure_no_duplicate_form(db, 1, 2, "f" * 64)
        with patch.object(packages, "SessionLocal", self.fixture.sessions):
            with self.assertRaises(packages.DeclarationAttachmentAccessError):
                saved_forms.inspect_saved_forms(1, 2)

    def test_foreign_record_cannot_be_linked(self):
        with self.fixture.sessions() as db:
            proof = self._record(db, client_id=2)
            with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError,
                                        "preparation_form_link_unavailable"):
                saved_forms.link_saved_form(db, 1, 1, proof, 101)
            self.assertNotIn(saved_forms.LEDGER_KEY, db.get(OrderDraft, 1).extracted_data)


if __name__ == "__main__":
    unittest.main()
