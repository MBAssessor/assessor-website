"""Read-only cross-record/tenant, mixed-version, artifact and receipt snapshot checks."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from app.domain.document_register import attachment_binding as binding, attachment_jobs as jobs
from app.domain.declarations import attachment_packager as packages
from app.api.v1.endpoints.document_register import router
from app.core.deps import get_current_user
from app.models import User, Role, OrderDraft, DraftDocument
import test_document_shipment_context as fixtures


class AttachmentBindingTests(unittest.TestCase):
    def setUp(self):
        self.base = fixtures.ShipmentContextTests(); self.base.setUp(); self.addCleanup(self.base.doCleanups)
        self.fx = self.base.fx
        with self.fx.sessions() as db:
            row = db.execute(text('SELECT id,record_id,version_no,dataset_sha256 FROM record_datasets')).mappings().one()
            self.record_id = row['record_id']; self.dataset = dict(row)

    def inspect(self, **kw):
        return binding.inspect_binding(1, 1, self.record_id, **kw)

    def test_historical_jobs_do_not_invalidate_complete_current_coverage(self):
        a={'document_id':1,'candidate_id':'a'*64,'source_sha256':'b'*64,'pages':[1]}
        ready={**a,'source_current':True,'state':'needs_review','output_sha256':'c'*64,'output_size':10}
        stale={**ready,'source_current':False,'state':'stale'}
        summary=binding._copy_summary([a],[ready,stale,stale])
        self.assertEqual(summary,{'copy_candidate_count':1,'current_copy_receipt_count':1,'historical_job_count':2})

    def test_duplicate_receipts_cannot_cover_another_candidate(self):
        a={'document_id':1,'candidate_id':'a'*64,'source_sha256':'b'*64,'pages':[1]}
        b={**a,'candidate_id':'d'*64,'pages':[2]}
        ready={**a,'source_current':True,'state':'needs_review','output_sha256':'c'*64,'output_size':10}
        summary=binding._copy_summary([a,b],[ready,ready])
        self.assertEqual(summary['current_copy_receipt_count'],1)
        self.assertEqual(summary['copy_candidate_count'],2)

    def artifact(self, **changes):
        with self.fx.sessions() as db:
            db.execute(text('''CREATE TABLE IF NOT EXISTS record_dataset_xml_artifacts(
                dataset_id INTEGER PRIMARY KEY, record_id INTEGER, dataset_version INTEGER,
                dataset_sha256 TEXT, xml_sha256 TEXT, status TEXT, xsd_json TEXT)'''))
            db.execute(text('DELETE FROM record_dataset_xml_artifacts WHERE dataset_id=:id'), {'id': self.dataset['id']})
            values = {'dataset_id': self.dataset['id'], 'record_id': self.record_id, 'dataset_version': 1,
                      'dataset_sha256': self.dataset['dataset_sha256'], 'xml_sha256': 'a'*64,
                      'status': 'STORED_XSD_INVALID', 'xsd_json': json.dumps({'checked': True, 'valid': False, 'scope': 'IE515_FULL_DOCUMENT', 'total_issues': 9})}
            values.update(changes)
            db.execute(text('INSERT INTO record_dataset_xml_artifacts(dataset_id,record_id,dataset_version,dataset_sha256,xml_sha256,status,xsd_json) '
                            'VALUES(:dataset_id,:record_id,:dataset_version,:dataset_sha256,:xml_sha256,:status,:xsd_json)'), values); db.commit()

    def test_snapshot_is_read_only_and_never_delivery_ready(self):
        before = self.base.snapshot(); value = self.inspect()
        self.assertEqual(before, self.base.snapshot())
        self.assertEqual(value['record']['latest_dataset_id'], self.dataset['id'])
        self.assertEqual(value['scope'], 'attachment_dataset_review_snapshot')
        for flag in ['changed','can_build','can_send','ready_for_submission','bytes_verified','final_binding_persisted']:
            self.assertIs(value[flag], False)
        self.assertIn('official_attachment_rules_unknown', value['blockers'])
        self.assertEqual(self.inspect()['fingerprint'], value['fingerprint'])

    def test_expected_fingerprint_changes_are_visible(self):
        value = self.inspect()
        self.assertTrue(self.inspect(expected_fingerprint=value['fingerprint'])['matches_expected'])
        self.assertFalse(self.inspect(expected_fingerprint='0'*64)['matches_expected'])
        with self.assertRaises(packages.DeclarationAttachmentValidationError): self.inspect(expected_fingerprint='bad')

    def test_unlinked_and_cross_client_rejected_before_source_io(self):
        with patch.object(binding.preview, 'inspect_register_in_session', side_effect=AssertionError('source I/O forbidden')):
            with self.assertRaises(packages.DeclarationAttachmentAccessError): binding.inspect_binding(1, 1, 999)
            with self.assertRaises(packages.DeclarationAttachmentAccessError): binding.inspect_binding(1, 2, self.record_id)

    def test_invalid_identity_rejected(self):
        for identity in [True, 0, -1, '1']:
            with self.subTest(identity=identity), self.assertRaises(packages.DeclarationAttachmentValidationError):
                binding.inspect_binding(1, 1, identity)

    def test_dataset_tampering_rejected(self):
        with self.fx.sessions() as db:
            db.execute(text('UPDATE record_datasets SET dataset_sha256=:sha'), {'sha':'f'*64}); db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError): self.inspect()

    def test_xml_is_bound_to_exact_version_and_hash(self):
        self.artifact(); value=self.inspect()
        self.assertTrue(value['xml']['metadata_current']); self.assertFalse(value['xml']['xsd_valid'])
        self.assertEqual(value['xml']['xsd_issue_count'],9)
        old=value['fingerprint'];self.artifact(dataset_sha256='f'*64)
        changed=self.inspect();self.assertFalse(changed['xml']['metadata_current']);self.assertIsNone(changed['xml']['xml_sha256'])
        self.assertNotEqual(old,changed['fingerprint'])

    def test_xml_foreign_record_version_and_bad_hash_fail_closed(self):
        for changes in [{'record_id':99},{'dataset_version':2},{'xml_sha256':'bad'}]:
            with self.subTest(changes=changes):
                self.artifact(**changes);self.assertFalse(self.inspect()['xml']['metadata_current'])

    def test_valid_xsd_still_grants_no_approval(self):
        self.artifact(status='STORED_XSD_VALID',xsd_json=json.dumps({'checked':True,'valid':True,'scope':'IE515_FULL_DOCUMENT'}))
        value=self.inspect();self.assertTrue(value['xml']['xsd_valid']);self.assertFalse(value['can_send'])
        self.assertFalse(value['xml']['bytes_verified']);self.assertIn('final_binding_not_persisted',value['blockers'])

    def test_jobs_change_fingerprint_without_claiming_file_verification(self):
        first=self.inspect()
        jobs.queue_jobs(1,1,{'request_id':'f41e665e-1809-405c-9ac3-bfa13398b508','expected_source_fingerprint':first['source_fingerprint']})
        later=self.inspect();self.assertNotEqual(first['fingerprint'],later['fingerprint'])
        self.assertTrue(later['copies']);self.assertFalse(later['bytes_verified']);self.assertFalse(later['can_build'])

    def test_archived_record_is_blocked(self):
        with self.fx.sessions() as db:
            db.execute(text('UPDATE records SET is_archived=TRUE WHERE id=:id'),{'id':self.record_id});db.commit()
        value=self.inspect();self.assertIn('record_not_editable_draft',value['blockers'])

    def test_registry_or_policy_change_inside_observation_rejected(self):
        observe=binding._observe;calls=[]
        def changing(*args, **kwargs):
            value=observe(*args, **kwargs);calls.append(1)
            if len(calls)==2:value={**value,'registry_revision':value['registry_revision']+1}
            return value
        with patch.object(binding,'_observe',side_effect=changing):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):self.inspect()

    def test_new_dataset_inside_get_rejected_instead_of_mixed_snapshot(self):
        observe=binding._observe;calls=[]
        def changing(*args, **kwargs):
            value=observe(*args, **kwargs);calls.append(1)
            if len(calls)==1:
                with self.fx.sessions() as db:
                    row=db.execute(text('SELECT * FROM record_datasets WHERE id=:id'),{'id':self.dataset['id']}).mappings().one()
                    db.execute(text('INSERT INTO record_datasets(id,record_id,version_no,dataset_json,dataset_sha256,status) VALUES(99,:record,2,:raw,:sha,\'draft\')'),
                               {'record':self.record_id,'raw':row['dataset_json'],'sha':row['dataset_sha256']});db.commit()
            return value
        with patch.object(binding,'_observe',side_effect=changing):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):self.inspect()

    def test_http_role_no_store_and_query_validation(self):
        app=FastAPI();app.include_router(router,prefix='/api/admin/order_drafts')
        with self.fx.sessions() as db:
            actor=db.get(User,1);_=actor.role;db.expunge(actor)
        app.dependency_overrides[get_current_user]=lambda:actor
        url=f'/api/admin/order_drafts/1/document_register/attachment_binding?record_id={self.record_id}'
        with TestClient(app) as client:
            result=client.get(url);self.assertEqual(result.status_code,200);self.assertEqual(result.headers['cache-control'],'no-store')
            self.assertEqual(client.get(url+'&expected_fingerprint=bad').status_code,422)
            actor.role=Role(name='client');self.assertEqual(client.get(url).status_code,403)
