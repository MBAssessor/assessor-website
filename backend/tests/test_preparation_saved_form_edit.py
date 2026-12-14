"""Case-linked existing form editing, synthetic datasets only."""
from copy import deepcopy
import json
import unittest
from uuid import uuid4
from sqlalchemy import text
from fastapi import HTTPException
from app.models import User
from app.api.v1.endpoints import order_drafts,record_templates as forms
from app.domain.preparation.saved_forms import inspect_saved_forms
import test_preparation_form_save as fixtures


class SavedFormEditTests(unittest.TestCase):
    def setUp(self):
        self.helper=fixtures.PreparationFormSaveTests();self.helper.setUp();self.addCleanup(self.helper.doCleanups)
        self.fixture=self.helper.fixture
        with self.fixture.sessions() as db:self.saved=self.helper.save(db)
        self.record_id=self.saved["id"]

    def load(self,db,actor=1,record=None):
        return order_drafts.admin_load_saved_preparation_form(1,record or self.record_id,db,db.get(User,actor))

    def test_linked_editor_creates_version_two_keeps_origin_and_rejects_stale_save(self):
        with self.fixture.sessions() as db:
            loaded=self.load(db)
            self.assertTrue(loaded["can_edit"])
            original=json.loads(db.execute(text("SELECT dataset_json FROM record_datasets WHERE id=:id"),{"id":loaded["dataset_id"]}).scalar_one())
            tree=deepcopy(loaded["declaration"])
            next(c for c in tree["children"] if c["tag"]=="totalAmountInvoiced")["text"]="125.00"
            payload=forms.CustomsFormEdit(base_dataset_id=loaded["dataset_id"],declaration=tree,reason="Synthetic continuation")
            result=forms.edit_customs_form(self.record_id,payload,fixtures.request(),db,db.get(User,1))
            self.assertEqual(result["version_no"],2)
            self.assertEqual(result["lrn"],loaded["lrn"])
            current=json.loads(db.execute(text("SELECT dataset_json FROM record_datasets WHERE id=:id"),{"id":result["dataset_id"]}).scalar_one())
            self.assertEqual(current["metadata"]["preparation_source_v1"],original["metadata"]["preparation_source_v1"])
            self.assertEqual(current["metadata"]["preparation_source_v1"]["snapshot_scope"],"initial_save_only")
            with self.assertRaises(HTTPException) as error:forms.edit_customs_form(self.record_id,payload,fixtures.request(),db,db.get(User,1))
            self.assertEqual(error.exception.status_code,409);db.rollback()
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM records")).scalar_one(),1)
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM record_datasets")).scalar_one(),2)
        self.assertEqual(inspect_saved_forms(1,1)["items"][0]["latest_version_no"],2)

    def test_existing_mrn_archive_and_frozen_guards_remain_in_force(self):
        for column,value in [("mrn","SYN-MRN"),("is_archived",True)]:
            with self.fixture.sessions() as db:
                db.execute(text("UPDATE records SET "+column+"=:value WHERE id=:id"),{"value":value,"id":self.record_id});db.commit()
                state=self.load(db);self.assertFalse(state["can_edit"])
                payload=forms.CustomsFormEdit(base_dataset_id=state["dataset_id"],declaration=state["declaration"],reason="Synthetic blocked edit")
                with self.assertRaises(HTTPException) as error:forms.edit_customs_form(self.record_id,payload,fixtures.request(),db,db.get(User,1))
                self.assertEqual(error.exception.status_code,409);db.rollback()
                db.execute(text("UPDATE records SET "+column+"=:value WHERE id=:id"),{"value":None if column=="mrn" else False,"id":self.record_id});db.commit()
        with self.fixture.sessions() as db:
            db.execute(text("UPDATE record_datasets SET status='frozen' WHERE record_id=:id"),{"id":self.record_id});db.commit()
            self.assertFalse(self.load(db)["can_edit"])

    def test_unlinked_foreign_and_corrupt_origin_are_not_loadable_from_case(self):
        with self.fixture.sessions() as db:
            generic=self.helper.payload.model_copy(update={"preparation_source":None,"request_id":uuid4()})
            unlinked=self.helper.save(db,generic)
            with self.assertRaises(HTTPException) as error:self.load(db,record=unlinked["id"])
            self.assertEqual(error.exception.status_code,404)
            with self.assertRaises(HTTPException) as error:self.load(db,actor=2)
            self.assertEqual(error.exception.status_code,403)
            db.rollback()
            db.execute(text("UPDATE records SET client_id=2 WHERE id=:id"),{"id":self.record_id});db.commit()
            with self.assertRaises(HTTPException) as error:self.load(db)
            self.assertEqual(error.exception.status_code,404);db.rollback()
            db.execute(text("UPDATE records SET client_id=1 WHERE id=:id"),{"id":self.record_id})
            db.execute(text("UPDATE record_datasets SET dataset_sha256='corrupt' WHERE record_id=:id"),{"id":self.record_id});db.commit()
            with self.assertRaises(HTTPException) as error:self.load(db)
            self.assertEqual(error.exception.status_code,404)


if __name__=="__main__":unittest.main()
