"""Authenticated three-source context observation on retained synthetic originals."""
import hashlib
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4
from sqlalchemy import select, text, event
from sqlalchemy.orm import Session
from app.domain.preparation import description_context_binding as binding, description_sources as sources
from app.domain.declarations import attachment_packager as packages
from app.models import DraftDocument, OrderDraft
from app.models.document_ingest import DocumentIngest
from app.models.order import Order
from app.models.order_document import OrderDocument
from app.models.inbound_message import InboundMessage
from app.models.inbound_message_attachment import InboundMessageAttachment
import test_preparation_description_revision_links as fixtures


class ContextBindingInputTests(unittest.TestCase):
    def test_invalid_identifiers_fail_before_sql_or_original(self):
        db = Mock()
        for change in ({'schema':'bad;sql'},{'draft_id':True},{'actor_user_id':0},{'kind':'unknown'}):
            with patch.object(sources, 'verified_bytes') as original:
                result = binding.bind_description_context_in_session(db, **{
                    'schema':'valid','draft_id':1,'actor_user_id':1,'payload':{}, **change})
                self.assertEqual(result['state'], 'unavailable')
                original.assert_not_called()
        db.execute.assert_not_called()


@unittest.skipUnless(os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'), 'private PostgreSQL only')
class ContextBindingTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.RevisionLinkTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture, self.schema = self.helper.fixture, self.helper.schema
        sql = (Path(__file__).resolve().parents[1]/'app/db/preparation_schemas/document_context_history_postgresql.sql').read_text(encoding='utf-8')
        with self.helper.engine.begin() as c:
            with c.connection.driver_connection.cursor() as cursor:
                cursor.execute(sql)
            c.exec_driver_sql(f'GRANT SELECT ON preparation_document_context_events,preparation_document_context_epoch TO "{self.helper.app}"')
            c.exec_driver_sql(f'GRANT UPDATE ON draft_documents,inbound_message_attachments,order_documents TO "{self.helper.app}"')
        data = b'Synthetic authenticated context original'
        path = self.fixture.add_document(3, data, 'context.txt')
        sha = hashlib.sha256(data).hexdigest()
        artifact = {'method':'utf8_text','text':'Model A123 material steel','warnings':[]}
        with self.fixture.sessions() as db:
            db.add(Order(id=1,client_id=1,order_no='SYN-CONTEXT-BIND',title='Synthetic',status='draft',created_by_user_id=1))
            db.flush()
            db.add(OrderDocument(id=1,order_id=1,client_id=1,doc_type='OTHER',filename_original='context.txt',
                mime='text/plain',size=len(data),sha256=sha,storage_path=str(path),uploaded_by_user_id=1))
            db.add(InboundMessage(id=1,provider='synthetic',provider_message_id=str(uuid4()),
                from_email='synthetic@example.invalid',client_id=1,status='new'))
            db.flush()
            db.add(InboundMessageAttachment(id=1,inbound_message_id=1,filename='context.txt',content_type='text/plain',
                size=len(data),sha256=sha,storage_path=str(path),linked_document_id=1,attached_order_id=1))
            db.flush()
            draft = db.get(OrderDraft,1)
            draft.order_id, draft.inbound_message_id = 1,1
            doc = db.get(DraftDocument,3)
            doc.order_document_id, doc.inbound_message_attachment_id = 1,1
            job = db.scalar(select(DocumentIngest).where(DocumentIngest.draft_document_id==3))
            job.extraction=artifact
            db.commit()
        self.payload={**self.helper.payload['evidence']['request'],'document_id':3,
            'expected_original_sha256':sha,'expected_extraction_sha256':sources.artifact_digest(artifact)}

    def bind(self, actor=1, **changes):
        with Session(self.helper.app_engine) as db:
            return binding.bind_description_context_in_session(db, **{'schema':self.schema,'draft_id':1,
                'actor_user_id':actor,'payload':self.payload,**changes})

    def test_three_linked_sources_bound_without_dml_or_approval(self):
        writes=[]
        def capture(_c,_cursor,sql,_params,_ctx,_many):
            if sql.lstrip().upper().startswith(('INSERT','UPDATE','DELETE')):
                writes.append(sql)
        event.listen(self.helper.app_engine,'before_cursor_execute',capture)
        try:
            result=self.bind()
            self.assertEqual(result,self.bind())
        finally:
            event.remove(self.helper.app_engine,'before_cursor_execute',capture)
        self.assertEqual(writes,[])
        self.assertEqual(result['state'],'context_bound_untrusted')
        receipt=result['receipt']
        self.assertEqual(result['receipt_sha256'],sources.artifact_digest(receipt))
        self.assertEqual({o['source_table'] for o in receipt['binding']['context_observations']},
            {'draft_documents','inbound_message_attachments','order_documents'})
        for flag in ('approved','protection_verified','source_change_history_verified','context_change_history_verified',
                     'ready_for_submission','handoff_available'):
            self.assertFalse(result[flag])

    def test_linked_document_change_restore_changes_only_context_revision(self):
        before=self.bind()
        for filename in ('synthetic-changed','context.txt'):
            with self.helper.app_engine.begin() as c:
                c.execute(text('UPDATE order_documents SET filename_original=:v WHERE id=1'),{'v':filename})
        after=self.bind()
        self.assertEqual(before['receipt']['content'],after['receipt']['content'])
        self.assertNotEqual(before['receipt_sha256'],after['receipt_sha256'])

    def test_auth_and_cross_case_rejected_before_context_metadata(self):
        with patch.object(sources,'verified_bytes') as original, patch.object(binding,'observe_document_context_revision_in_session') as observe:
            with self.assertRaises(packages.DeclarationAttachmentAccessError):
                self.bind(actor=2)
            original.assert_not_called();observe.assert_not_called()
        with self.fixture.sessions() as db:
            db.get(OrderDocument,1).client_id=2
            db.commit()
        with patch.object(binding,'observe_document_context_revision_in_session') as observe:
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.bind()
            observe.assert_not_called()
        with self.fixture.sessions() as db:
            document=db.get(OrderDocument,1)
            document.client_id=1
            db.add(OrderDocument(id=2,order_id=1,client_id=1,doc_type='OTHER',filename_original='other.txt',
                mime='text/plain',size=document.size,sha256=document.sha256,storage_path='synthetic/other',uploaded_by_user_id=1))
            db.flush()
            db.get(InboundMessageAttachment,1).linked_document_id=2
            db.commit()
        with patch.object(binding,'observe_document_context_revision_in_session') as observe:
            self.assertEqual(self.bind()['state'],'unavailable')
            observe.assert_not_called()

    def test_legacy_document_never_gets_context_receipt(self):
        result=self.bind(payload=self.helper.payload['evidence']['request'])
        self.assertEqual(result['state'],'legacy_or_unavailable_context')
        self.assertIsNone(result['receipt'])

    def test_repeatable_read_and_dirty_session_precede_originals(self):
        with Session(self.helper.app_engine) as db:
            db.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
            with patch.object(sources,'verified_bytes') as original:
                result=binding.bind_description_context_in_session(db,schema=self.schema,draft_id=1,actor_user_id=1,payload=self.payload)
                self.assertEqual(result['state'],'unavailable');original.assert_not_called()
        with Session(self.helper.app_engine) as db:
            doc=db.get(DraftDocument,3);doc.filename='uncommitted'
            with patch.object(sources,'verified_bytes') as original:
                result=binding.bind_description_context_in_session(db,schema=self.schema,draft_id=1,actor_user_id=1,payload=self.payload)
                self.assertEqual(result['state'],'unavailable');original.assert_not_called()
                self.assertIn(doc,db.dirty)

    def test_decoy_schema_never_reads_context_history(self):
        with patch.object(binding,'observe_document_context_revision_in_session') as observe:
            result=self.bind(schema='pg_catalog')
            self.assertEqual(result['state'],'unavailable')
            observe.assert_not_called()

    def test_missing_context_ledger_leaves_caller_transaction_usable(self):
        # Existing ingest-only fixture has no context tables in another retained schema.
        other=fixtures.RevisionLinkTests();other.setUp();self.addCleanup(other.doCleanups)
        with Session(other.app_engine) as db:
            result=binding.bind_description_context_in_session(db,schema=other.schema,draft_id=1,actor_user_id=1,
                payload=other.payload['evidence']['request'])
            self.assertIsNone(result['receipt'])
            self.assertEqual(db.execute(text('SELECT 1')).scalar_one(),1)
