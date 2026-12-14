"""Scoped staff export, immutable versions, audit and fail-closed download contract."""
import json
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import text

import test_record_templates as fixtures
import test_ie515_export as synthetic
from test_records_api import _request, _User, _Role
from app.api.v1.endpoints.record_templates import CustomsFormIn, get_template_draft, save_customs_form
from app.api.v1.endpoints.records import export_record_ie515
from app.schemas.record import RecordIe515ExportIn


class TestIe515ExportEndpoint(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.TestTemplates.setUpClass()
        cls.SessionLocal = fixtures.TestTemplates.SessionLocal

    @classmethod
    def tearDownClass(cls):
        fixtures.TestTemplates.tearDownClass()

    def setUp(self):
        self.fixture = fixtures.TestTemplates('test_preview_and_cancel_do_not_consume')
        self.fixture.setUp()
        self.admin = self.fixture.admin
        with self.SessionLocal() as db:
            out = save_customs_form(CustomsFormIn(
                profile_id='ex-ie515-3.10', request_id=uuid4(),
                declaration=synthetic.dataset()['metadata']['declaration_template'],
            ), _request(), db, self.admin)
            self.rid = out['id']
            self.draft = get_template_draft(self.rid, db, self.admin)
            self.did = self.draft['dataset_id']

    def exported(self, db, user=None, rid=None, did=None):
        return export_record_ie515(
            self.rid if rid is None else rid, self.did if did is None else did,
            RecordIe515ExportIn(sender_role='declarant'), _request(), db, user or self.admin,
        )

    def test_full_export_audited_without_dataset_or_identity_mutation(self):
        with self.SessionLocal() as db:
            before = db.execute(text('SELECT dataset_json,dataset_sha256,status FROM record_datasets WHERE id=:id'), {'id': self.did}).one()
            sequence = db.execute(text('SELECT last_seq FROM lrn_sequences')).all()
            out = self.exported(db)
            self.assertTrue(out.xsd_validation['valid'], out.xsd_validation)
            self.assertIsNotNone(out.xml_text)
            self.assertEqual(out.envelope['lrn'], self.draft['lrn'])
            self.assertEqual(out.metadata_origin['messageIdentification'], 'server UUID')
            self.assertFalse(out.ready_for_submission)
            self.assertFalse(out.business_rules_checked)
            after = db.execute(text('SELECT dataset_json,dataset_sha256,status FROM record_datasets WHERE id=:id'), {'id': self.did}).one()
            self.assertEqual(before, after)
            self.assertEqual(sequence, db.execute(text('SELECT last_seq FROM lrn_sequences')).all())
            event = json.loads(db.execute(text("SELECT meta_json FROM audit_log WHERE event_type='dataset.ie515_export_generated'")).scalar_one())
            self.assertEqual(event['dataset_id'], self.did)
            self.assertEqual(event['xml_sha256'], out.xml_sha256)
            self.assertEqual(event['xsd_scope'], 'IE515_FULL_DOCUMENT')
            second = self.exported(db)
            self.assertNotEqual(second.envelope['messageIdentification'], out.envelope['messageIdentification'])
            self.assertEqual(second.envelope['lrn'], out.envelope['lrn'])

    def test_client_role_denied_and_wrong_dataset_record_pair_not_found(self):
        with self.SessionLocal() as db:
            client = _User(id=2, client_id=1, role=_Role('client'))
            with self.assertRaises(HTTPException) as error:
                self.exported(db, user=client)
            self.assertEqual(error.exception.status_code, 403)
            with self.assertRaises(HTTPException) as error:
                self.exported(db, rid=self.fixture.rid)
            self.assertEqual(error.exception.status_code, 404)
            self.assertEqual(db.execute(text("SELECT count(*) FROM audit_log WHERE event_type LIKE 'dataset.ie515_export_%'")).scalar_one(), 0)

    def test_missing_and_client_supplied_envelope_values_rejected(self):
        for values in ({}, {'sender_role': 'auto'},
                       {'sender_role': 'declarant', 'messageIdentification': 'FORGED'},
                       {'sender_role': 'declarant', 'preparationDateAndTime': '2000-01-01T00:00:00Z'}):
            with self.subTest(values=values), self.assertRaises(ValidationError):
                RecordIe515ExportIn(**values)

    def test_invalid_full_xsd_returns_diagnostics_without_download_or_mutation(self):
        with self.SessionLocal() as db:
            raw = db.execute(text('SELECT dataset_json FROM record_datasets WHERE id=:id'), {'id': self.did}).scalar_one()
            data = json.loads(raw)
            shipment = next(c for c in data['metadata']['declaration_template']['children'] if c['tag'] == 'GoodsShipment')
            goods = next(c for c in shipment['children'] if c['tag'] == 'GoodsItem')
            next(c for c in goods['children'] if c['tag'] == 'netMass')['text'] = 'INVALID'
            invalid = json.dumps(data)
            db.execute(text('UPDATE record_datasets SET dataset_json=:json WHERE id=:id'), {'id': self.did, 'json': invalid})
            db.commit()
            out = self.exported(db)
            self.assertTrue(out.xsd_validation['checked'])
            self.assertFalse(out.xsd_validation['valid'])
            self.assertIn('netMass', ' '.join(out.xsd_validation['issues']))
            self.assertIsNone(out.xml_text)
            self.assertIsNone(out.xml_sha256)
            self.assertEqual(db.execute(text('SELECT dataset_json FROM record_datasets WHERE id=:id'), {'id': self.did}).scalar_one(), invalid)
            self.assertEqual(db.execute(text("SELECT count(*) FROM audit_log WHERE event_type='dataset.ie515_export_rejected'")).scalar_one(), 1)

    def test_schema_unavailable_and_audit_failure_do_not_yield_a_download(self):
        with self.SessionLocal() as db:
            with patch('app.services.ie515_export.check_ie515_document', return_value={
                    'checked': False, 'valid': False, 'scope': 'IE515_FULL_DOCUMENT',
                    'issues': ['Unavailable'], 'total_issues': 1}):
                self.assertIsNone(self.exported(db).xml_text)
            with patch('app.api.v1.endpoints.records.log_event', side_effect=RuntimeError('audit unavailable')):
                with self.assertRaises(RuntimeError):
                    self.exported(db)
