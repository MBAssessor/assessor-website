"""Local candidate HTTP routes against real restricted PostgreSQL fixtures."""
import os
from copy import deepcopy
import unittest
from unittest.mock import patch
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import text
from app.api.v1.endpoints import order_drafts
from app.core.deps import get_current_user, get_db
from app.models import User
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import description_sources as sources
import test_preparation_description_context_reviews as fixtures


class DescriptionRouteTests(unittest.TestCase):
    def test_fourteen_routes_require_a_role_dependency_and_accept_no_schema_parameter(self):
        routes=[r for r in order_drafts.router.routes if '/description/' in r.path]
        self.assertEqual(len(routes),14)
        for route in routes:
            self.assertTrue(route.dependant.dependencies)
            self.assertNotIn('schema',{p.name for p in route.dependant.query_params})
            self.assertNotIn('schema',{p.name for p in route.dependant.path_params})


@unittest.skipUnless(os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN') and os.name!='nt',
                     'HTTP verified only in private local WSL PostgreSQL')
class DescriptionApiTests(unittest.TestCase):
    def setUp(self):
        self.helper=fixtures.RevisionReviewTests();self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.enterContext(patch.object(packages,'SessionLocal',self.helper.sessions))
        self.actor,self.role=1,None
        def user():
            if self.actor is None:raise HTTPException(401,'authentication_required')
            with self.helper.sessions() as db:
                value=db.get(User,self.actor);_=value.role
                db.expunge(value)
                if self.role is not None:value.role.name=self.role
                return value
        def database():
            with self.helper.sessions() as db:yield db
        app=FastAPI();app.include_router(order_drafts.router)
        app.dependency_overrides[get_current_user]=user
        app.dependency_overrides[get_db]=database
        self.client=self.enterContext(TestClient(app))
        self.root='/admin/order_drafts/1/preparation/description'
        self.saved=f'/admin/order_drafts/1/preparation/saved_forms/{self.helper.record_id}/description'
        self.review=deepcopy(self.helper.payload)
        self.link=deepcopy(self.review['link'])
        self.evidence={'evidence':deepcopy(self.link['evidence'])}

    def test_complete_http_evidence_preview_review_retry_and_stale_context(self):
        catalog=self.client.get(self.root+'/documents')
        self.assertEqual(catalog.status_code,200,catalog.text)
        doc=next(d for d in catalog.json()['documents'] if d['document_id']==3)
        self.assertTrue(doc['available'])
        self.assertEqual(doc['text'],'Model A123 material steel')
        self.assertNotIn('storage_path',doc)
        targets=self.client.get(self.saved+'/targets')
        self.assertEqual(targets.status_code,200,targets.text)
        evidence=self.client.post(self.root+'/evidence',json=self.evidence)
        self.assertEqual(evidence.status_code,200,evidence.text)
        observed=evidence.json()
        self.assertEqual(observed['content_revision_sha256'],self.link['expected_revision_receipt_sha256'])
        self.assertEqual(observed['content_context_sha256'],self.link['expected_context_receipt_sha256'])
        preview=self.client.post(self.saved+'/preview',json=self.link)
        self.assertEqual(preview.status_code,200,preview.text)
        self.assertEqual(preview.json()['fingerprint'],self.review['expected_link_fingerprint'])
        self.assertEqual(self.client.get(self.root+'/reviews').json()['revision'],0)
        saved=self.client.post(self.saved+'/reviews',json=self.review)
        self.assertEqual(saved.status_code,200,saved.text)
        retry=self.client.post(self.saved+'/reviews',json=self.review)
        self.assertEqual(retry.status_code,200,retry.text)
        self.assertTrue(retry.json()['replayed'])
        receipt=saved.json()['entries'][0]['receipt_sha256']
        fresh=self.client.get(self.root+f'/reviews/{receipt}/freshness')
        self.assertEqual(fresh.status_code,200,fresh.text)
        self.assertEqual(fresh.json()['state'],'snapshot_matches_requires_history_review')
        for value in ('synthetic-http-change','context.txt'):
            with self.helper.helper.base.app_engine.begin() as c:
                c.execute(text('UPDATE order_documents SET filename_original=:v WHERE id=1'),{'v':value})
        self.assertEqual(self.client.post(self.saved+'/preview',json=self.link).status_code,409)
        self.assertIn('stale',self.client.get(self.root+f'/reviews/{receipt}/freshness').json()['state'])
        self.assertFalse(saved.json()['approved'])

    def test_cross_tenant_all_routes_before_original(self):
        self.actor=2
        with patch.object(sources,'verified_bytes') as original:
            for method,path,payload in [('GET',self.root+'/documents',None),('GET',self.saved+'/targets',None),('POST',self.root+'/evidence',self.evidence),
                    ('POST',self.saved+'/preview',self.link),('GET',self.root+'/reviews',None),
                    ('POST',self.saved+'/reviews',self.review),('GET',self.root+'/reviews/'+'a'*64+'/freshness',None)]:
                response=self.client.request(method,path,json=payload) if payload is not None else self.client.request(method,path)
                self.assertEqual(response.status_code,403,response.text)
            original.assert_not_called()

    def test_catalog_denies_cross_case_job_before_original_and_never_truncates(self):
        from app.models.document_ingest import DocumentIngest
        from sqlalchemy import select
        with self.helper.fixture.sessions() as db:
            job=db.scalar(select(DocumentIngest).where(DocumentIngest.draft_document_id==3))
            identity=job.id;job.client_id=2;db.commit()
        calls=[];real=sources.verified_bytes
        def capture(job):
            calls.append(job.id)
            return real(job)
        with patch.object(sources,'verified_bytes',side_effect=capture):
            result=self.client.get(self.root+'/documents')
        self.assertEqual(result.status_code,200,result.text)
        self.assertNotIn(identity,calls)
        doc=next(d for d in result.json()['documents'] if d['document_id']==3)
        self.assertFalse(doc['available']);self.assertIsNone(doc['text'])
        with self.helper.fixture.sessions() as db:
            job=db.get(DocumentIngest,identity);job.client_id=1
            job.extraction={'method':'utf8_text','text':'x'*100001,'warnings':[]};db.commit()
        result=self.client.get(self.root+'/documents')
        self.assertEqual(result.status_code,200,result.text)
        doc=next(d for d in result.json()['documents'] if d['document_id']==3)
        self.assertFalse(doc['available']);self.assertIsNone(doc['text'])

    def test_extra_schema_contract_and_reason_dto_are_rejected(self):
        for path,payload in [(self.root+'/evidence',{**self.evidence,'schema':'public'}),
                (self.saved+'/preview',{**self.link,'schema':'public'}),
                (self.saved+'/reviews',{**self.review,'schema':'public'}),
                (self.saved+'/reviews',{**self.review,'property_reason':' '}),
                (self.saved+'/preview',{**self.link,'contract_version':2})]:
            self.assertEqual(self.client.post(path,json=payload).status_code,422)
        self.assertEqual(self.client.get(self.root+'/reviews').json()['revision'],0)

    def test_stale_intent_and_authentication_or_role_do_not_write(self):
        self.assertEqual(self.client.post(self.saved+'/reviews',json={**self.review,'expected_link_fingerprint':'a'*64}).status_code,409)
        self.role='viewer'
        self.assertEqual(self.client.post(self.saved+'/reviews',json=self.review).status_code,403)
        self.role=None;self.actor=None
        self.assertEqual(self.client.get(self.root+'/reviews').status_code,401)

    def test_database_failure_keeps_uncertain_write_distinct_from_conflict(self):
        from sqlalchemy.exc import SQLAlchemyError
        from app.domain.preparation import description_access
        with patch.object(description_access,'record_review',side_effect=SQLAlchemyError('synthetic private SQL diagnostic')):
            response=self.client.post(self.saved+'/reviews',json=self.review)
        self.assertEqual(response.status_code,503,response.text)
        self.assertEqual(response.json(),{'detail':'description_unavailable'})
        self.assertNotIn('SQL diagnostic',response.text)

    def test_missing_schema_candidate_never_installs_itself(self):
        # A real second retained schema intentionally contains only the old ingest history.
        import test_preparation_description_revision_links as oldfixtures
        old=oldfixtures.RevisionLinkTests();old.setUp();self.addCleanup(old.doCleanups)
        from sqlalchemy.orm import sessionmaker
        with patch.object(packages,'SessionLocal',sessionmaker(bind=old.app_engine)):
            evidence={'evidence':old.payload['evidence']}
            response=self.client.post(self.root+'/evidence',json=evidence)
            self.assertEqual(response.status_code,409,response.text)
        with old.engine.connect() as c:
            self.assertIsNone(c.execute(text("SELECT pg_catalog.to_regclass('preparation_document_context_events')")).scalar_one())
