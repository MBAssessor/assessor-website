"""Revision v2 links on a real synthetic saved form; v1 contracts retained."""
import os
from copy import deepcopy
from uuid import uuid4
import unittest
from unittest.mock import patch
from pydantic import ValidationError
from sqlalchemy import create_engine, text, select, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import description_revision_links as v2, description_revision_binding as binding
from app.domain.preparation import description_links as v1, description_sources as sources
from app.domain.preparation.ingest_history_bootstrap_plan import build_ingest_history_bootstrap_plan
from app.models.document_ingest import DocumentIngest
import test_preparation_description_links as fixtures


class RevisionLinkDtoTests(unittest.TestCase):
    def test_version_is_required_and_rejects_float_bool_and_text(self):
        base = dict(expected_dataset_id=1, expected_dataset_sha256='a'*64, expected_preflight_fingerprint='b'*64,
            target_goods_item_number=1, expected_target_sha256='c'*64, expected_content_receipt_sha256='d'*64,
            expected_revision_receipt_sha256='e'*64, property='material', claimed_source_kind='manufacturer_spec',
            evidence={'kind':'text','request':dict(document_id=1,expected_original_sha256='a'*64,
                expected_extraction_sha256='b'*64,start=0,end=5,quote='steel',literal='steel')})
        self.assertEqual(v2.RevisionDescriptionLinkIn.model_validate({**base,'contract_version':2}).contract_version, 2)
        for version in (None, 1, True, '2', 2.0):
            payload = {**base} if version is None else {**base, 'contract_version':version}
            with self.assertRaises(ValidationError):
                v2.RevisionDescriptionLinkIn.model_validate(payload)


@unittest.skipUnless(os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'), 'private PostgreSQL only')
class RevisionLinkTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.DescriptionLinkTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture, self.record_id = self.helper.fixture, self.helper.record_id
        self.engine = self.fixture.engine
        self.owner, self.app = 'wa_link_owner_'+uuid4().hex, 'wa_link_app_'+uuid4().hex
        with self.engine.begin() as c:
            self.schema = c.execute(text('SELECT current_schema()')).scalar_one()
            c.exec_driver_sql(f'CREATE ROLE "{self.app}" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS')
            c.exec_driver_sql(f'GRANT USAGE ON SCHEMA "{self.schema}" TO "{self.app}"')
            c.exec_driver_sql(f'GRANT SELECT ON ALL TABLES IN SCHEMA "{self.schema}" TO "{self.app}"')
            c.exec_driver_sql(f'GRANT UPDATE ON "{self.schema}".order_drafts,"{self.schema}".records, '
                              f'"{self.schema}".record_datasets,"{self.schema}".document_ingests TO "{self.app}"')
            for sql in build_ingest_history_bootstrap_plan(schema=self.schema,owner_role=self.owner,app_role=self.app)['statements']:
                with c.connection.driver_connection.cursor() as cursor:
                    cursor.execute(sql)
        url = make_url(os.environ['DOCUMENT_PIPELINE_TEST_PG_DSN'])
        if (not str(url.query.get('host','')).startswith('/tmp/wa-doc-pipeline-')
                or str(url.query.get('port'))!='55495' or url.database!='postgres'):
            raise AssertionError('private local PG only')
        self.app_engine = create_engine(url.set(username=self.app),connect_args={
            'options':f'-csearch_path={self.schema} -clock_timeout=3000 -cstatement_timeout=15000'})
        self.addCleanup(self.app_engine.dispose)
        self.fixture.add_document(2,b'Synthetic revision link original','new.txt')
        artifact = {'method':'utf8_text','text':'Model A123 material steel','warnings':[]}
        with self.fixture.sessions() as db:
            job = db.scalar(select(DocumentIngest).where(DocumentIngest.draft_document_id==2))
            job.extraction=artifact
            self.ingest_id=job.id
            source={**self.helper.source,'document_id':2,'expected_original_sha256':job.sha256,
                    'expected_extraction_sha256':sources.artifact_digest(artifact)}
            db.commit()
        targets=self.helper.targets()
        with Session(self.app_engine) as db:
            bound=binding.bind_description_revision_in_session(db,schema=self.schema,draft_id=1,actor_user_id=1,payload=source)
        self.payload={**self.helper.payload,'contract_version':2,'evidence':{'kind':'text','request':source},
            'expected_content_receipt_sha256':bound['receipt']['content']['receipt_sha256'],
            'expected_revision_receipt_sha256':bound['receipt_sha256'],
            'expected_dataset_id':targets['dataset_id'],'expected_dataset_sha256':targets['dataset_sha256'],
            'expected_preflight_fingerprint':targets['preflight_fingerprint'],
            'expected_target_sha256':targets['targets'][0]['target_sha256']}

    def preview(self,payload=None,actor=1):
        with Session(self.app_engine) as db:
            return v2.preview_revision_description_link_in_session(db,schema=self.schema,draft_id=1,actor_id=actor,
                record_id=self.record_id,payload=self.payload if payload is None else payload)

    def test_actual_saved_target_and_observed_revision_bound_without_writes(self):
        writes=[]
        def capture(_c,_cursor,sql,_parameters,_context,_many):
            if sql.lstrip().upper().startswith(('INSERT','UPDATE','DELETE','REPLACE')):
                writes.append(sql)
        event.listen(self.app_engine,'before_cursor_execute',capture)
        try:
            result=self.preview()
            self.assertEqual(result,self.preview())
        finally:
            event.remove(self.app_engine,'before_cursor_execute',capture)
        self.assertEqual(writes,[])
        self.assertEqual(result['contract_version'],2)
        self.assertEqual(result['target']['goods_item_number'],1)
        self.assertEqual(result['content_revision_sha256'],self.payload['expected_revision_receipt_sha256'])
        for key in ('protection_verified','source_change_history_verified','approved','eligible_for_mapping',
                    'same_item_verified','source_role_verified','semantic_fact_verified','ready_for_submission'):
            self.assertFalse(result[key])

    def test_change_restore_rejects_old_revision_even_when_content_matches(self):
        before=self.preview()
        for value in ('synthetic-changed',None):
            with self.app_engine.begin() as c:
                c.execute(text('UPDATE document_ingests SET scanner_version=:value WHERE id=:id'),
                          {'value':value,'id':self.ingest_id})
        with self.assertRaises(packages.DeclarationAttachmentConflictError) as stale:
            self.preview()
        self.assertIn('description_revision_link_source_stale',str(stale.exception))
        with Session(self.app_engine) as db:
            fresh=binding.bind_description_revision_in_session(db,schema=self.schema,draft_id=1,actor_user_id=1,
                payload=self.payload['evidence']['request'])
        refreshed=self.preview({**self.payload,'expected_revision_receipt_sha256':fresh['receipt_sha256']})
        self.assertEqual(before['content'],refreshed['content'])
        self.assertNotEqual(before['fingerprint'],refreshed['fingerprint'])

    def test_unauthorized_actor_precedes_original_and_revision(self):
        with patch.object(sources,'verified_bytes') as read, patch.object(v2,'bind_description_revision_in_session') as revision:
            with self.assertRaises(packages.DeclarationAttachmentAccessError):
                self.preview(actor=2)
            read.assert_not_called();revision.assert_not_called()

    def test_v1_request_is_not_implicitly_upgraded(self):
        payload={k:v for k,v in self.payload.items() if k not in {'contract_version','expected_revision_receipt_sha256'}}
        with self.assertRaises(ValidationError):
            self.preview(payload)
        with Session(self.app_engine) as db:
            old=v1.preview_description_link_in_session(db,1,1,self.record_id,payload)
        self.assertEqual(old['contract_version'],1)
        self.assertNotIn('content_revision',old)

    def test_target_and_dataset_preconditions_still_reject_changes(self):
        for field,value in [('expected_dataset_sha256','a'*64),('expected_target_sha256','b'*64),
                            ('target_goods_item_number',2),('expected_content_receipt_sha256','c'*64)]:
            with self.subTest(field=field), self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.preview({**self.payload,field:value})

    def test_repeatable_read_rejected_before_v1_original_access(self):
        with Session(self.app_engine) as db:
            db.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
            with patch.object(sources,'verified_bytes') as original:
                with self.assertRaises(packages.DeclarationAttachmentConflictError):
                    v2.preview_revision_description_link_in_session(db,schema=self.schema,draft_id=1,actor_id=1,
                        record_id=self.record_id,payload=self.payload)
                original.assert_not_called()

    def test_dataset_checked_again_after_final_source_binding(self):
        real=v2.bind_description_revision_in_session
        def change_after_binding(db,**kwargs):
            result=real(db,**kwargs)
            db.execute(text("UPDATE record_datasets SET status='submitted' WHERE id=:id"),
                       {'id':self.payload['expected_dataset_id']})
            return result
        with patch.object(v2,'bind_description_revision_in_session',side_effect=change_after_binding):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.preview()
        with self.engine.connect() as c:
            self.assertEqual(c.execute(text('SELECT status FROM record_datasets WHERE id=:id'),
                {'id':self.payload['expected_dataset_id']}).scalar_one(),'draft')
