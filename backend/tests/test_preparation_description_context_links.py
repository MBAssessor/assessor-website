"""Saved-item v3 binds observed ingest and document-context revisions together."""
import os
from copy import deepcopy
import unittest
from unittest.mock import patch
from pydantic import ValidationError
from sqlalchemy import text,event
from sqlalchemy.orm import Session
from app.domain.preparation import description_context_links as v3, description_revision_links as v2
from app.domain.preparation import description_revision_binding as ingest, description_sources as sources
from app.domain.declarations import attachment_packager as packages
import test_preparation_description_context_binding as fixtures


class ContextLinkDtoTests(unittest.TestCase):
    def test_only_actual_integer_three_contract_is_accepted(self):
        base=dict(expected_dataset_id=1,expected_dataset_sha256='a'*64,expected_preflight_fingerprint='b'*64,
            target_goods_item_number=1,expected_target_sha256='c'*64,expected_content_receipt_sha256='d'*64,
            expected_revision_receipt_sha256='e'*64,expected_context_receipt_sha256='f'*64,
            property='material',claimed_source_kind='manufacturer_spec',evidence={'kind':'text','request':{
                'document_id':1,'expected_original_sha256':'a'*64,'expected_extraction_sha256':'b'*64,
                'start':0,'end':5,'quote':'steel','literal':'steel'}})
        self.assertEqual(v3.ContextDescriptionLinkIn.model_validate({**base,'contract_version':3}).contract_version,3)
        for version in (None,True,2,3.0,'3'):
            value=base if version is None else {**base,'contract_version':version}
            with self.assertRaises(ValidationError):
                v3.ContextDescriptionLinkIn.model_validate(value)


@unittest.skipUnless(os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'),'private PostgreSQL only')
class ContextLinkTests(unittest.TestCase):
    def setUp(self):
        self.helper=fixtures.ContextBindingTests();self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.base=self.helper.helper
        self.schema=self.helper.schema
        self.record_id=self.base.record_id
        with Session(self.base.app_engine) as db:
            revision=ingest.bind_description_revision_in_session(db,schema=self.schema,draft_id=1,
                actor_user_id=1,payload=self.helper.payload)
        context=self.helper.bind()
        target=self.base.helper.targets()
        self.payload={**self.base.payload,'contract_version':3,'evidence':{'kind':'text','request':self.helper.payload},
            'expected_content_receipt_sha256':revision['receipt']['content']['receipt_sha256'],
            'expected_revision_receipt_sha256':revision['receipt_sha256'],
            'expected_context_receipt_sha256':context['receipt_sha256'],
            'expected_dataset_id':target['dataset_id'],'expected_dataset_sha256':target['dataset_sha256'],
            'expected_preflight_fingerprint':target['preflight_fingerprint'],
            'expected_target_sha256':target['targets'][0]['target_sha256']}

    def preview(self,payload=None,actor=1):
        with Session(self.base.app_engine) as db:
            return v3.preview_context_description_link_in_session(db,schema=self.schema,draft_id=1,actor_id=actor,
                record_id=self.record_id,payload=self.payload if payload is None else payload)

    def test_actual_target_and_both_full_receipts_are_read_only(self):
        writes=[]
        def capture(_c,_cursor,sql,_params,_ctx,_many):
            if sql.lstrip().upper().startswith(('INSERT','UPDATE','DELETE')):writes.append(sql)
        event.listen(self.base.app_engine,'before_cursor_execute',capture)
        try:
            result=self.preview();self.assertEqual(result,self.preview())
        finally:event.remove(self.base.app_engine,'before_cursor_execute',capture)
        self.assertEqual(writes,[])
        self.assertEqual(result['contract_version'],3)
        self.assertEqual(result['target']['goods_item_number'],1)
        self.assertEqual(result['content'],result['content_revision']['content'])
        self.assertEqual(result['content'],result['content_context']['content'])
        for flag in ('protection_verified','source_change_history_verified','context_change_history_verified',
                'same_item_verified','semantic_fact_verified','approved','ready_for_submission'):
            self.assertFalse(result[flag])

    def test_context_change_restore_rejects_old_context_even_same_ingest_receipt(self):
        before=self.preview()
        for value in ('synthetic-change','context.txt'):
            with self.base.app_engine.begin() as c:
                c.execute(text('UPDATE order_documents SET filename_original=:v WHERE id=1'),{'v':value})
        with self.assertRaises(packages.DeclarationAttachmentConflictError):self.preview()
        context=self.helper.bind()
        after=self.preview({**self.payload,'expected_context_receipt_sha256':context['receipt_sha256']})
        self.assertEqual(before['content_revision'],after['content_revision'])
        self.assertNotEqual(before['fingerprint'],after['fingerprint'])

    def test_ingest_change_restore_rejects_old_ingest_even_same_context_receipt(self):
        before=self.preview()
        with self.base.fixture.sessions() as db:
            from app.models.document_ingest import DocumentIngest
            from sqlalchemy import select
            identity=db.scalar(select(DocumentIngest.id).where(DocumentIngest.draft_document_id==3))
        for value in ('synthetic-change',None):
            with self.base.app_engine.begin() as c:
                c.execute(text('UPDATE document_ingests SET scanner_version=:v WHERE id=:id'),{'v':value,'id':identity})
        with self.assertRaises(packages.DeclarationAttachmentConflictError):self.preview()
        with Session(self.base.app_engine) as db:
            revision=ingest.bind_description_revision_in_session(db,schema=self.schema,draft_id=1,
                actor_user_id=1,payload=self.helper.payload)
        after=self.preview({**self.payload,'expected_revision_receipt_sha256':revision['receipt_sha256']})
        self.assertEqual(before['content_context'],after['content_context'])
        self.assertNotEqual(before['fingerprint'],after['fingerprint'])

    def test_auth_rejected_before_originals_and_context(self):
        with patch.object(sources,'verified_bytes') as original, patch.object(v3,'bind_description_context_in_session') as context:
            with self.assertRaises(packages.DeclarationAttachmentAccessError):self.preview(actor=2)
            original.assert_not_called();context.assert_not_called()

    def test_v2_request_remains_v2_and_cannot_implicitly_upgrade(self):
        old={k:v for k,v in self.payload.items() if k!='expected_context_receipt_sha256'}
        old['contract_version']=2
        with self.assertRaises(ValidationError):self.preview(old)
        with Session(self.base.app_engine) as db:
            result=v2.preview_revision_description_link_in_session(db,schema=self.schema,draft_id=1,actor_id=1,
                record_id=self.record_id,payload=old)
        self.assertEqual(result['contract_version'],2)
        self.assertNotIn('content_context',result)

    def test_repeatable_read_precedes_original(self):
        with Session(self.base.app_engine) as db:
            db.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
            with patch.object(sources,'verified_bytes') as original:
                with self.assertRaises(packages.DeclarationAttachmentConflictError):
                    v3.preview_context_description_link_in_session(db,schema=self.schema,draft_id=1,actor_id=1,
                        record_id=self.record_id,payload=self.payload)
                original.assert_not_called()

    def test_dataset_mutation_after_last_context_binding_is_rejected(self):
        real=v3.bind_description_context_in_session
        calls=0
        def mutate(db,**kwargs):
            nonlocal calls
            result=real(db,**kwargs);calls+=1
            if calls==2:
                db.execute(text("UPDATE record_datasets SET status='submitted' WHERE id=:id"),
                    {'id':self.payload['expected_dataset_id']})
            return result
        with patch.object(v3,'bind_description_context_in_session',side_effect=mutate):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):self.preview()
        with self.base.engine.connect() as c:
            self.assertEqual(c.execute(text('SELECT status FROM record_datasets WHERE id=:id'),
                {'id':self.payload['expected_dataset_id']}).scalar_one(),'draft')
