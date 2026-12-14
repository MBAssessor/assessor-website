"""Shipment proposal through the existing Records/dataset/LRN/audit save transaction."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch
from uuid import uuid4
from sqlalchemy import Table,Column,MetaData,Integer,String,Text,Boolean,DateTime,text
from fastapi import HTTPException
from starlette.requests import Request

from app.api.v1.endpoints import record_templates as api
from app.domain.document_register import shipment,goods
from app.models import User,OrderDraft
import test_document_shipment as fixtures


def record_tables(engine):
    # Shipment proposals now read the existing per-worker partial defaults.
    # Include that real model in the isolated fixture; never bypass the read.
    from app.models.staff_declaration_preference import StaffDeclarationPreference
    StaffDeclarationPreference.__table__.create(engine,checkfirst=True)
    metadata=MetaData()
    Table('lrn_sequences',metadata,Column('year_yy',String,primary_key=True),
        Column('user_code',String,primary_key=True),Column('last_seq',Integer))
    Table('order_submissions',metadata,Column('id',Integer,primary_key=True),Column('lrn',String))
    Table('records',metadata,Column('id',Integer,primary_key=True),Column('client_id',Integer),
        Column('record_type',String),Column('status',String),Column('lrn',String),Column('mrn',String),
        Column('declarant_snapshot_json',Text),Column('created_at',DateTime),Column('updated_at',DateTime),
        Column('is_archived',Boolean,default=False))
    Table('record_links',metadata,Column('record_id',Integer,primary_key=True),Column('representative_name',String),
        Column('representative_eori',String),Column('representation_status',String),Column('order_id',Integer),Column('version',Integer),
        Column('updated_at',DateTime),Column('updated_by_user_id',Integer))
    Table('record_datasets',metadata,Column('id',Integer,primary_key=True),Column('record_id',Integer),
        Column('version_no',Integer),Column('dataset_json',Text),Column('dataset_sha256',String),Column('status',String),
        Column('created_at',DateTime),Column('created_by_user_id',Integer))
    Table('record_template_copies',metadata,Column('request_id',String,primary_key=True),
        Column('user_id',Integer,primary_key=True),Column('record_id',Integer),Column('payload_hash',String))
    for name,kind in [('archived_at',DateTime),('reference_no',String),('consignor_snapshot_json',Text),
            ('consignee_snapshot_json',Text),('carrier_snapshot_json',Text),('customs_office_code',String),
            ('procedure_code',String),('last_message_type',String),('last_message_at',DateTime)]:
        metadata.tables['records'].append_column(Column(name,kind))
    metadata.create_all(engine)
    if hasattr(api, 'persist_for_save'):
        # The Linux save path persists XML receipts in the same transaction.
        # Reproduce its existing table in the private fixture instead of
        # disabling that real behaviour or using a production schema.
        with engine.begin() as connection:
            connection.execute(text('''CREATE TABLE IF NOT EXISTS record_dataset_xml_artifacts(
                dataset_id INTEGER PRIMARY KEY,record_id INTEGER,dataset_version INTEGER,dataset_sha256 TEXT,
                source_snapshot_sha256 TEXT,sender_role TEXT,status TEXT,reason TEXT,document_id INTEGER,
                xml_sha256 TEXT,xml_size_bytes INTEGER,download_filename TEXT,envelope_json JSON,xsd_json JSON,
                created_by_user_id INTEGER,created_at TIMESTAMP)'''))


class ShipmentSaveTests(unittest.TestCase):
    def setUp(self):
        self.base=fixtures.ShipmentTests();self.base.setUp();self.addCleanup(self.base.doCleanups)
        self.fx=self.base.fx;record_tables(self.fx.engine)
        self.state=shipment.apply_shipment(1,1,self.base.payload())
        self.proposal=shipment.build_shipment_proposal(1,1,{'expected_revision':1,'reviewed':True})
        b=self.proposal['binding']
        self.reference={'source_kind':'document_register_shipment','draft_id':1,
            'expected_shipment_revision':b['shipment_revision'],'expected_shipment_receipt_sha256':b['shipment_receipt_sha256'],
            'expected_source_fingerprint':b['source_fingerprint'],'expected_proposal_fingerprint':self.proposal['proposal_fingerprint'],
            'reviewed_scope':True}
        self.payload=api.CustomsFormIn(profile_id=self.proposal['profile_id'],declaration=deepcopy(self.proposal['declaration']),
            request_id=uuid4(),preparation_source=self.reference,
            goods_identity_v1=self.proposal['initial_goods_identity'],mif_item_invoice_v1=self.proposal['initial_mif_invoice'])

    def save(self,db,payload=None):
        req=Request({'type':'http','headers':[],'client':('127.0.0.1',1234)})
        return api.save_customs_form(payload or self.payload,req,db,db.get(User,1))

    def test_actual_form_save_source_and_mif_proof_replay_one_draft(self):
        with self.fx.sessions() as db:
            result=self.save(db)
            dataset=json.loads(db.execute(text('select dataset_json from record_datasets')).scalar_one())
            source=dataset['metadata']['preparation_source_v1']
            self.assertEqual(source['source_kind'],'document_register_shipment')
            self.assertEqual(source['document_register_shipment']['binding'],self.proposal['binding'])
            self.assertEqual(source['document_register_shipment']['mif_item_invoice'][0]['state'],'preserved')
            self.assertTrue(all(f['state']=='preserved' for f in source['applied_fields']))
            self.assertTrue(dataset['metadata']['template_review_required'])
            self.assertEqual(result['status'],'draft');self.assertIsNone(result['mrn'])
            again=self.save(db);self.assertTrue(again['replayed']);self.assertEqual(again['id'],result['id'])
            self.assertEqual(db.execute(text('select count(*) from records')).scalar_one(),1)

    def test_audit_failure_rolls_back_record_dataset_link_and_lrn_receipt(self):
        with self.fx.sessions() as db:
            before=deepcopy(db.get(OrderDraft,1).extracted_data)
            with patch.object(api,'log_event',side_effect=RuntimeError('shipment save audit failure')):
                with self.assertRaisesRegex(RuntimeError,'shipment save audit failure'):self.save(db)
            db.rollback()
            self.assertEqual(db.execute(text('select count(*) from records')).scalar_one(),0)
            self.assertEqual(db.execute(text('select count(*) from record_datasets')).scalar_one(),0)
            self.assertEqual(db.execute(text('select count(*) from record_template_copies')).scalar_one(),0)
            self.assertEqual(db.get(OrderDraft,1).extracted_data,before)

    def test_saved_field_and_mif_override_not_claimed_as_source_fact(self):
        changed=deepcopy(self.proposal['declaration'])
        next(n for n in changed['children'] if n['tag']=='invoiceCurrency')['text']='USD'
        payload=self.payload.model_copy(update={'declaration':changed,
            'mif_item_invoice_v1':[{'goods_id':self.proposal['initial_goods_identity'][0]['goods_id'],'invoice_amount_text':'1.00'}]})
        with self.fx.sessions() as db:
            self.save(db,payload)
            metadata=json.loads(db.execute(text('select dataset_json from record_datasets')).scalar_one())['metadata']['preparation_source_v1']
            self.assertEqual(next(f for f in metadata['applied_fields'] if f['field']=='currency')['state'],'manual_override')
            self.assertEqual(metadata['document_register_shipment']['mif_item_invoice'][0]['state'],'manual_override')

    def test_goods_change_before_save_rejected_without_record(self):
        goods.save_goods(1,1,self.base.base.payload(expected_revision=1))
        with self.fx.sessions() as db:
            with self.assertRaises(HTTPException) as error:self.save(db)
            self.assertEqual(error.exception.status_code,409);db.rollback()
            self.assertEqual(db.execute(text('select count(*) from records')).scalar_one(),0)

    def test_new_uuid_cannot_duplicate_same_proposal(self):
        with self.fx.sessions() as db:self.save(db)
        with self.fx.sessions() as db:
            with self.assertRaises(HTTPException) as error:self.save(db,self.payload.model_copy(update={'request_id':uuid4()}))
            self.assertEqual(error.exception.status_code,409);db.rollback()
            self.assertEqual(db.execute(text('select count(*) from records')).scalar_one(),1)


if __name__=='__main__':unittest.main()
