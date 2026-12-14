"""Synthetic preparation -> existing Records draft save, no transport or deletion."""
from copy import deepcopy
import json
import unittest
from uuid import uuid4
from unittest.mock import patch
from sqlalchemy import Table, Column, MetaData, Integer, String, Text, Boolean, DateTime, text
from fastapi import HTTPException
from starlette.requests import Request
import test_preparation_declaration_proposal as fixtures
from app.api.v1.endpoints import record_templates as api
from app.models import User, DraftDocument


def request():
    return Request({"type":"http", "headers":[], "client":("127.0.0.1",1234)})


class PreparationFormSaveTests(unittest.TestCase):
    def test_new_uuid_for_same_proposal_is_blocked_and_link_does_not_stale_evidence(self):
        from app.domain.preparation.evidence import inspect_sources
        from app.domain.preparation.saved_forms import inspect_saved_forms
        before=inspect_sources(1,1)
        with self.fixture.sessions() as db:result=self.save(db)
        self.assertEqual(before,inspect_sources(1,1))
        linked=inspect_saved_forms(1,1)
        self.assertEqual(linked["items"][0]["record_id"],result["id"])
        self.assertTrue(linked["items"][0]["available"])
        payload=self.payload.model_copy(update={"request_id":uuid4()})
        with self.fixture.sessions() as db:
            with self.assertRaises(HTTPException) as error:self.save(db,payload)
            self.assertEqual((error.exception.status_code,error.exception.detail),(409,"preparation_form_already_saved"))
            db.rollback()
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM records")).scalar_one(),1)

    def test_audit_failure_rolls_back_case_link_together_with_record(self):
        from app.models import OrderDraft
        with self.fixture.sessions() as db:
            with patch.object(api,"log_event",side_effect=RuntimeError("synthetic_audit_failure")):
                with self.assertRaises(RuntimeError):self.save(db)
            db.rollback()
            self.assertNotIn("_preparation_form_saves",db.get(OrderDraft,1).extracted_data)
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM records")).scalar_one(),0)

    def setUp(self):
        self.helper = fixtures.DeclarationProposalTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture = self.helper.fixture
        metadata = MetaData()
        Table("lrn_sequences",metadata,Column("year_yy",String,primary_key=True),Column("user_code",String,primary_key=True),Column("last_seq",Integer))
        Table("order_submissions",metadata,Column("id",Integer,primary_key=True),Column("lrn",String))
        Table("records",metadata,Column("id",Integer,primary_key=True),Column("client_id",Integer),Column("record_type",String),Column("status",String),Column("lrn",String),Column("mrn",String),Column("declarant_snapshot_json",Text),Column("created_at",DateTime),Column("updated_at",DateTime),Column("is_archived",Boolean,default=False))
        Table("record_links",metadata,Column("record_id",Integer,primary_key=True),Column("order_id",Integer),Column("representative_name",String),Column("representative_eori",String),Column("representation_status",String),Column("version",Integer),Column("updated_at",DateTime),Column("updated_by_user_id",Integer))
        Table("record_datasets",metadata,Column("id",Integer,primary_key=True),Column("record_id",Integer),Column("version_no",Integer),Column("dataset_json",Text),Column("dataset_sha256",String),Column("status",String),Column("created_at",DateTime),Column("created_by_user_id",Integer))
        Table("record_template_copies",metadata,Column("request_id",String,primary_key=True),Column("user_id",Integer,primary_key=True),Column("record_id",Integer),Column("payload_hash",String))
        for name,kind in [("archived_at",DateTime),("reference_no",String),("consignor_snapshot_json",Text),
            ("consignee_snapshot_json",Text),("carrier_snapshot_json",Text),("customs_office_code",String),
            ("procedure_code",String),("last_message_type",String),("last_message_at",DateTime)]:
            metadata.tables["records"].append_column(Column(name,kind))
        Table("record_dataset_xml_artifacts",metadata,
            Column("dataset_id",Integer,primary_key=True),Column("record_id",Integer),
            Column("dataset_version",Integer),Column("dataset_sha256",Text),
            Column("source_snapshot_sha256",Text),Column("sender_role",Text),
            Column("status",Text),Column("reason",Text),Column("document_id",Integer),
            Column("xml_sha256",Text),Column("xml_size_bytes",Integer),Column("download_filename",Text),
            Column("envelope_json",Text),Column("xsd_json",Text),
            Column("created_by_user_id",Integer),Column("created_at",DateTime))
        metadata.create_all(self.fixture.engine)
        evidence = self.helper.choose(["currency","total_amount"])
        self.proposal = self.helper.build(["currency","total_amount"],evidence)
        self.reference = {"draft_id":1,"fields":["currency","total_amount"],"reviewed_scope":True,
            "expected_evidence_fingerprint":self.proposal["evidence_fingerprint"],
            "expected_proposal_fingerprint":self.proposal["proposal_fingerprint"]}
        self.payload = api.CustomsFormIn(profile_id=self.proposal["profile_id"],declaration=deepcopy(self.proposal["declaration"]),request_id=uuid4(),preparation_source=self.reference)

    def save(self, db, payload=None, actor=1):
        return api.save_customs_form(payload or self.payload,request(),db,db.get(User,actor))

    def stored(self, db):
        return json.loads(db.execute(text("SELECT dataset_json FROM record_datasets ORDER BY id DESC LIMIT 1")).scalar_one())

    def test_existing_save_persists_initial_source_and_retry_creates_one_record(self):
        with self.fixture.sessions() as db:
            result=self.save(db)
            data=self.stored(db)
            proof=data["metadata"]["preparation_source_v1"]
            self.assertEqual(proof["origin_record_id"],result["id"])
            self.assertEqual(proof["origin_version_no"],1)
            self.assertEqual(proof["snapshot_scope"],"initial_save_only")
            self.assertTrue(all(item["state"]=="preserved" for item in proof["applied_fields"]))
            self.assertTrue(data["metadata"]["template_review_required"])
            self.assertEqual(result["status"],"draft")
            self.assertIsNone(result["mrn"])
            again=self.save(db)
            self.assertEqual(result["id"],again["id"])
            self.assertTrue(again["replayed"])
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM records")).scalar_one(),1)
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM record_template_copies")).scalar_one(),1)

    def test_employee_override_is_saved_as_override_not_source_fact(self):
        leaf=next(c for c in self.payload.declaration["children"] if c["tag"]=="invoiceCurrency")
        leaf["text"]="USD"
        with self.fixture.sessions() as db:
            self.save(db)
            item=next(i for i in self.stored(db)["metadata"]["preparation_source_v1"]["applied_fields"] if i["field"]=="currency")
            self.assertEqual((item["value"],item["saved_value"],item["state"]),("EUR","USD","manual_override"))

    def test_existing_unbound_save_remains_available_without_preparation_validation(self):
        payload=self.payload.model_copy(update={"preparation_source":None})
        with self.fixture.sessions() as db:
            with patch.object(api,"_preparation_form_source") as validator:
                self.save(db,payload)
                validator.assert_not_called()
            self.assertNotIn("preparation_source_v1",self.stored(db)["metadata"])

    def test_same_request_cannot_save_different_employee_values(self):
        with self.fixture.sessions() as db:self.save(db)
        next(c for c in self.payload.declaration["children"] if c["tag"]=="invoiceCurrency")["text"]="USD"
        with self.fixture.sessions() as db:
            with self.assertRaises(HTTPException) as error:self.save(db)
            self.assertEqual(error.exception.status_code,409)
            db.rollback()
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM records")).scalar_one(),1)

    def test_changed_sources_reject_even_previously_successful_retry(self):
        with self.fixture.sessions() as db:self.save(db)
        with self.fixture.sessions() as db:
            db.get(DraftDocument,1).filename="revised.pdf";db.commit()
        with self.fixture.sessions() as db:
            with self.assertRaises(HTTPException) as error:self.save(db)
            self.assertEqual(error.exception.status_code,409)
            db.rollback()
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM records")).scalar_one(),1)

    def test_final_recheck_failure_rolls_back_record_dataset_receipt_and_lrn(self):
        original=api._preparation_form_source
        calls=[]
        def fail_final(*args):
            calls.append(1)
            if len(calls)==3:raise HTTPException(409,"synthetic_source_changed")
            return original(*args)
        with self.fixture.sessions() as db:
            with patch.object(api,"_preparation_form_source",side_effect=fail_final):
                with self.assertRaises(HTTPException):self.save(db)
            db.rollback()
            for table in ["records","record_datasets","record_template_copies","lrn_sequences"]:
                self.assertEqual(db.execute(text("SELECT COUNT(*) FROM "+table)).scalar_one(),0)

    def test_replay_rechecks_after_sequence_wait(self):
        with self.fixture.sessions() as db:self.save(db)
        original=api._preparation_form_source
        calls=[]
        def fail_after_lock(*args):
            calls.append(1)
            if len(calls)==2:raise HTTPException(409,"synthetic_source_changed_while_waiting")
            return original(*args)
        with self.fixture.sessions() as db:
            with patch.object(api,"_preparation_form_source",side_effect=fail_after_lock):
                with self.assertRaises(HTTPException) as error:self.save(db)
            self.assertEqual(error.exception.status_code,409)
            db.rollback()
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM records")).scalar_one(),1)

    def test_cross_client_and_mixed_import_rejected_without_record(self):
        with self.fixture.sessions() as db:
            with self.assertRaises(HTTPException) as error:self.save(db,actor=2)
            self.assertEqual(error.exception.status_code,403)
            db.rollback()
            bad=self.payload.model_copy(update={"import_source":api.ImportSource(name="synthetic.xml",sha256="0"*64,omitted_paths=[])})
            with self.assertRaises(HTTPException) as error:self.save(db,bad)
            self.assertEqual(error.exception.status_code,422)
            db.rollback()
            self.assertEqual(db.execute(text("SELECT COUNT(*) FROM records")).scalar_one(),0)


if __name__=="__main__":unittest.main()
