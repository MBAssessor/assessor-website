"""Staff HTTP surface for current claim previews and compact editorial choices."""
import json
import os
from time import monotonic
import unittest
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import event, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from app.api.v1.endpoints import order_drafts
from app.core.deps import get_current_user, get_db
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import description_access as access
from app.domain.preparation import description_sources as sources
from app.models import User
import test_preparation_description_choices as fixtures


class ChoiceRouteShapeTests(unittest.TestCase):
    def test_five_new_routes_are_staff_scoped_and_have_no_schema_argument(self):
        suffixes = {'/description/facts', '/description/composition',
                    '/description/choices', '/description/choices/{receipt_sha256}/freshness'}
        routes = [route for route in order_drafts.router.routes
                  if any(route.path.endswith(suffix) for suffix in suffixes)]
        self.assertEqual(len(routes), 5)
        self.assertEqual(sum(route.path.endswith('/description/choices')
                             for route in routes), 2)
        for route in routes:
            self.assertTrue(route.dependant.dependencies)
            self.assertNotIn('schema', {item.name for item in route.dependant.query_params})
            self.assertNotIn('schema', {item.name for item in route.dependant.path_params})


@unittest.skipUnless(os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN') and os.name != 'nt',
                     'HTTP verified only in private local WSL PostgreSQL')
class ChoiceApiPgTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.ChoicePgTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.enterContext(patch.object(packages, 'SessionLocal', self.fixture.sessions))
        self.actor, self.role = 1, None

        def user():
            if self.actor is None:
                raise HTTPException(401, 'authentication_required')
            with self.fixture.sessions() as db:
                value = db.get(User, self.actor)
                _ = value.role
                db.expunge(value)
                if self.role is not None:
                    value.role.name = self.role
                return value

        def database():
            with self.fixture.sessions() as db:
                yield db

        app = FastAPI()
        app.include_router(order_drafts.router)
        app.dependency_overrides[get_current_user] = user
        app.dependency_overrides[get_db] = database
        self.client = self.enterContext(TestClient(app))
        self.root = '/admin/order_drafts/1/preparation/description'
        self.saved = (f'/admin/order_drafts/1/preparation/saved_forms/'
                      f'{self.fixture.record_id}/description')

    def request(self, method, path, payload=None):
        return (self.client.request(method, path, json=payload) if payload is not None
                else self.client.request(method, path))

    def test_full_http_chain_measured_current_and_historical(self):
        metrics = {}
        reads = []
        writes = []
        original = sources.verified_bytes
        def verify(job):
            reads.append(job.id)
            return original(job)
        def capture(_c, _cur, statement, _params, _ctx, _many):
            if statement.lstrip().upper().startswith(('INSERT', 'UPDATE', 'DELETE')):
                writes.append(statement)
        def measured(label, method, path, payload=None):
            before = len(reads)
            start = monotonic()
            result = self.request(method, path, payload)
            metrics[label] = {'seconds': round(monotonic() - start, 3),
                              'verified_original_calls': len(reads) - before,
                              'http_status': result.status_code}
            self.assertEqual(result.status_code, 200, result.text)
            return result.json()

        event.listen(self.fixture.engine, 'before_cursor_execute', capture)
        try:
            with patch.object(sources, 'verified_bytes', side_effect=verify):
                facts = measured('facts', 'POST', self.saved + '/facts',
                                 self.fixture.composition_request['review_selection'])
                self.assertEqual(facts['result_sha256'],
                                 self.fixture.composition_request['expected_review_policy_sha256'])
                self.assertEqual(writes, [])
                composition = measured('composition', 'POST', self.saved + '/composition',
                                       self.fixture.composition_request)
                self.assertEqual(composition['state'], 'editorial_candidate_requires_review')
                self.assertEqual(composition['proposed_wording'],
                                 self.fixture.preview['proposed_wording'])
                self.assertEqual(writes, [])
                journal = measured('choice_write', 'POST', self.saved + '/choices',
                                   self.fixture.payload)
                self.assertEqual(journal['revision'], 1)
                self.assertTrue(journal['changed'])
                receipt = journal['entries'][0]['receipt_sha256']
                self.assertNotIn(composition['proposed_wording'], str(journal))
                writes.clear()
                historical = measured('choice_list', 'GET', self.root + '/choices')
                self.assertEqual(historical['state'], 'historical_untrusted')
                self.assertIsNone(historical['proposed_wording'])
                current = measured('choice_freshness', 'GET',
                                   self.root + f'/choices/{receipt}/freshness')
                self.assertEqual(current['state'],
                                 'current_editorial_candidate_requires_review')
                self.assertEqual(current['proposed_wording'], composition['proposed_wording'])
                self.assertIsNone(current['approved_final_text'])
                for flag in fixtures.choices._FALSE_PREVIEW_FLAGS:
                    self.assertIs(current[flag], False)
                self.assertEqual(writes, [])
                replay = measured('exact_retry', 'POST', self.saved + '/choices',
                                  self.fixture.payload)
                self.assertTrue(replay['replayed'])
                self.assertEqual(replay['entries'], journal['entries'])
                self.assertEqual(metrics['exact_retry']['verified_original_calls'], 0)
                self.assertEqual(writes, [])
            for step, count in (('facts', 4), ('composition', 4),
                                ('choice_write', 8), ('choice_freshness', 4)):
                self.assertEqual(metrics[step]['verified_original_calls'], count)
            with self.fixture.sessions() as db:
                count = db.execute(text(
                    "SELECT count(*) FROM audit_log WHERE event_type="
                    "'preparation_description_choice_recorded'"
                )).scalar_one()
            self.assertEqual(count, 1)
            # Observed synthetic-fixture timings/counts, with no SLA claim.
            print('DESCRIPTION_CHOICES_HTTP_OBSERVATIONS ' +
                  json.dumps(metrics, sort_keys=True))
            with self.fixture.sessions() as db:
                original_name = db.execute(text(
                    'SELECT filename_original FROM order_documents WHERE id=1'
                )).scalar_one()
            for value in ('synthetic-http-context-change', original_name):
                with self.fixture.engine.begin() as db:
                    db.execute(text('UPDATE order_documents SET filename_original=:v '
                                    'WHERE id=1'), {'v': value})
            stale = self.request('GET', self.root + f'/choices/{receipt}/freshness')
            self.assertEqual(stale.status_code, 200, stale.text)
            self.assertEqual(stale.json()['state'], 'stale_or_unavailable')
            self.assertIsNone(stale.json()['proposed_wording'])
        finally:
            event.remove(self.fixture.engine, 'before_cursor_execute', capture)

    def test_new_routes_deny_cross_tenant_viewer_and_anonymous_before_original(self):
        paths = [('POST', self.saved + '/facts',
                  self.fixture.composition_request['review_selection']),
                 ('POST', self.saved + '/composition', self.fixture.composition_request),
                 ('GET', self.root + '/choices', None),
                 ('POST', self.saved + '/choices', self.fixture.payload),
                 ('GET', self.root + '/choices/' + 'a' * 64 + '/freshness', None)]
        for actor, role, expected in ((2, None, 403), (1, 'viewer', 403),
                                      (None, None, 401)):
            self.actor, self.role = actor, role
            with patch.object(sources, 'verified_bytes') as original, patch.object(
                    access, '_schema_for_journal', wraps=access._schema_for_journal) as schema, patch.object(
                    access, '_authorized_schema', wraps=access._authorized_schema) as resolve:
                for method, path, body in paths:
                    with self.subTest(actor=actor, role=role, path=path):
                        result = self.request(method, path, body)
                        self.assertEqual(result.status_code, expected, result.text)
                original.assert_not_called()
                if actor is None or role == 'viewer':
                    schema.assert_not_called()
                    resolve.assert_not_called()

    def test_strict_input_stale_blocked_and_safe_errors(self):
        selection = self.fixture.composition_request['review_selection']
        for path, payload in ((self.saved + '/facts', {**selection, 'schema': 'public'}),
                              (self.saved + '/composition', {
                                  **self.fixture.composition_request, 'schema': 'public'}),
                              (self.saved + '/choices', {
                                  **self.fixture.payload, 'schema': 'public'})):
            self.assertEqual(self.request('POST', path, payload).status_code, 422)
        stale_composition = {**self.fixture.composition_request,
                             'expected_review_policy_sha256': '0' * 64}
        self.assertEqual(self.request('POST', self.saved + '/composition',
                                      stale_composition).status_code, 409)
        for payload in ({**self.fixture.payload, 'expected_revision': 1},
                        {**self.fixture.payload, 'expected_composition_sha256': '0' * 64}):
            self.assertEqual(self.request('POST', self.saved + '/choices', payload).status_code,
                             409)
        blocked_request = {**self.fixture.composition_request, 'selections': []}
        blocked = self.request('POST', self.saved + '/composition', blocked_request)
        self.assertEqual(blocked.status_code, 200, blocked.text)
        self.assertIsNone(blocked.json()['proposed_wording'])
        blocked_choice = {**self.fixture.payload, 'composition': blocked_request,
                          'expected_composition_sha256': blocked.json()['result_sha256']}
        self.assertEqual(self.request('POST', self.saved + '/choices',
                                      blocked_choice).status_code, 409)
        foreign = self.saved.replace(f'/{self.fixture.record_id}/',
                                     f'/{self.fixture.record_id + 999}/')
        denied = self.request('POST', foreign + '/facts', selection)
        self.assertIn(denied.status_code, (404, 409, 422))
        with patch.object(access, 'record_choice',
                          side_effect=SQLAlchemyError('synthetic private SQL diagnostic')):
            unavailable = self.request('POST', self.saved + '/choices', self.fixture.payload)
        self.assertEqual(unavailable.status_code, 503)
        self.assertEqual(unavailable.json(), {'detail': 'description_unavailable'})
        self.assertNotIn('private SQL', unavailable.text)
        real_choice = access.record_choice
        def committed_then_uncertain(*args):
            real_choice(*args)
            raise SQLAlchemyError('synthetic acknowledgement lost after commit')
        with patch.object(access, 'record_choice', side_effect=committed_then_uncertain):
            uncertain = self.request('POST', self.saved + '/choices', self.fixture.payload)
        self.assertEqual(uncertain.status_code, 503)
        self.assertEqual(uncertain.json(), {'detail': 'description_unavailable'})
        self.assertNotIn('acknowledgement lost', uncertain.text)
        with patch.object(sources, 'verified_bytes') as original:
            replay = self.request('POST', self.saved + '/choices', self.fixture.payload)
            original.assert_not_called()
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertTrue(replay.json()['replayed'])
        changed_intent = {**self.fixture.payload, 'reason': 'Different explicit choice intent'}
        self.assertEqual(self.request('POST', self.saved + '/choices',
                                      changed_intent).status_code, 409)
        with self.fixture.sessions() as db:
            audit_count = db.execute(text(
                "SELECT count(*) FROM audit_log WHERE event_type="
                "'preparation_description_choice_recorded'"
            )).scalar_one()
        self.assertEqual(audit_count, 1)

    def test_unavailable_older_candidate_is_not_auto_installed(self):
        import test_preparation_description_revision_links as oldfixtures
        old = oldfixtures.RevisionLinkTests()
        old.setUp()
        self.addCleanup(old.doCleanups)
        with old.engine.connect() as db:
            before = db.execute(text("SELECT pg_catalog.to_regclass("
                                     "'preparation_document_context_events')")).scalar_one()
        self.assertIsNone(before)
        old_saved = (f'/admin/order_drafts/1/preparation/saved_forms/'
                     f'{old.record_id}/description')
        with patch.object(packages, 'SessionLocal', sessionmaker(bind=old.app_engine)):
            result = self.request('POST', old_saved + '/facts',
                                  self.fixture.composition_request['review_selection'])
        # The older candidate cannot serve this route; this does not claim
        # which downstream history checkpoint rejected the request.
        self.assertEqual(result.status_code, 409, result.text)
        with old.engine.connect() as db:
            after = db.execute(text("SELECT pg_catalog.to_regclass("
                                    "'preparation_document_context_events')")).scalar_one()
        self.assertIsNone(after)


if __name__ == '__main__':
    unittest.main()
