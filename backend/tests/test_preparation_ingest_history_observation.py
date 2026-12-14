"""Untrusted revision observations and private-PG genuine restricted session."""
import os
from uuid import uuid4
import unittest
from sqlalchemy import select, text, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from sqlalchemy.exc import DBAPIError
from app.models.document_ingest import DocumentIngest
from app.domain.preparation.ingest_history_observation import observe_ingest_revision_in_session as observe
import test_preparation_ingest_history_schema as fixtures


class IngestHistoryObservationTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.IngestHistorySchemaTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture = self.helper.fixture
        with self.fixture.sessions() as db:
            self.schema = db.execute(text('SELECT current_schema()')).scalar_one() if db.get_bind().dialect.name == 'postgresql' else 'main'
            job = db.scalar(select(DocumentIngest))
            self.legacy, self.legacy_token = job.id, job.token

    def read(self, identity, source_token, sessions=None, **changes):
        with (sessions or self.fixture.sessions)() as db:
            return observe(db, **{'schema': self.schema, 'ingest_id': identity, 'token': source_token, **changes})

    def new(self):
        identity = self.helper.add_new()
        with self.fixture.sessions() as db:
            return identity, db.get(DocumentIngest, identity).token

    def test_missing_schema_is_unavailable_without_poisoning_transaction(self):
        with self.fixture.sessions() as db:
            result = observe(db, schema=self.schema, ingest_id=self.legacy, token=self.legacy_token)
            self.assertEqual(result['state'], 'unavailable')
            self.assertEqual(db.execute(text('SELECT 1')).scalar_one(), 1)

    def test_legacy_and_new_insert_observations_never_prove_protection(self):
        self.helper.install()
        self.assertEqual(self.read(self.legacy, self.legacy_token)['state'], 'legacy_history_unavailable')
        self.helper.update(self.legacy, 'COMPLETE')
        self.assertIsNone(self.read(self.legacy, self.legacy_token)['insertion_revision'])
        identity, token = self.new()
        result = self.read(identity, token)
        self.assertEqual(result['state'], 'observed_untrusted')
        self.assertEqual(result['revision'], result['insertion_revision'])
        for key in ('protection_verified', 'source_change_history_verified', 'approved', 'eligible_for_mapping'):
            self.assertIs(result[key], False)
        if self.schema == 'main':
            self.assertEqual(result['permission_isolation'], 'untrusted_no_role_isolation')

    def test_change_restore_and_other_source_revision_are_distinct(self):
        self.helper.install()
        identity, token = self.new()
        before = self.read(identity, token)
        self.helper.update(self.legacy, 'COMPLETE')
        self.assertEqual(self.read(identity, token), before)
        self.helper.update(identity, 'QUEUED')
        self.helper.update(identity, 'COMPLETE')
        after = self.read(identity, token)
        self.assertGreater(after['revision'], before['revision'])
        self.assertEqual(after['insertion_revision'], before['insertion_revision'])
        self.assertFalse(after['protection_verified'])

    def test_strict_schema_identity_and_pending_changes_fail_closed(self):
        self.helper.install()
        for change in ({'schema': 'bad;sql'}, {'ingest_id': True}, {'token': 'bad'}):
            self.assertEqual(self.read(self.legacy, self.legacy_token, **change)['state'], 'unavailable')
        with self.fixture.sessions() as db:
            job = db.get(DocumentIngest, self.legacy)
            job.error_code = 'synthetic uncommitted edit'
            result = observe(db, schema=self.schema, ingest_id=job.id, token=job.token)
            self.assertEqual(result['state'], 'unavailable')
            self.assertIn(job, db.dirty)

    def test_pg_authenticated_application_session_cannot_forge_events(self):
        if self.fixture.engine.dialect.name != 'postgresql':
            self.skipTest('private PostgreSQL restricted authenticated session')
        self.helper.install()
        identity, token = self.new()
        role = 'wa_history_test_' + uuid4().hex
        quote = self.fixture.engine.dialect.identifier_preparer.quote
        with self.fixture.engine.begin() as connection:
            connection.exec_driver_sql(f'CREATE ROLE {quote(role)} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS')
            connection.exec_driver_sql(f'GRANT USAGE ON SCHEMA {quote(self.schema)} TO {quote(role)}')
            connection.exec_driver_sql(f'GRANT SELECT, UPDATE ON {quote(self.schema)}.document_ingests TO {quote(role)}')
            connection.exec_driver_sql(f'GRANT SELECT ON {quote(self.schema)}.preparation_ingest_events, '
                                       f'{quote(self.schema)}.preparation_ingest_history_epoch TO {quote(role)}')
        url = make_url(os.environ['DOCUMENT_PIPELINE_TEST_PG_DSN'])
        if (not str(url.query.get('host', '')).startswith('/tmp/wa-doc-pipeline-')
                or str(url.query.get('port')) != '55495' or url.database != 'postgres'):
            raise AssertionError('private local PG only')
        engine = create_engine(url.set(username=role), connect_args={'options': f'-csearch_path={self.schema} -clock_timeout=3000 -cstatement_timeout=15000'})
        self.addCleanup(engine.dispose)  # role and synthetic schemas retained, never dropped
        sessions = sessionmaker(bind=engine)
        with sessions() as db:
            self.assertEqual(tuple(db.execute(text('SELECT current_user,session_user')).one()), (role, role))
            db.execute(text('RESET ROLE'))
            self.assertEqual(db.execute(text('SELECT current_user')).scalar_one(), role)
            self.assertFalse(db.execute(text('SELECT rolsuper FROM pg_catalog.pg_roles WHERE rolname=current_user')).scalar_one())
        before = self.read(identity, token, sessions=sessions)
        with engine.begin() as connection:
            connection.execute(text('UPDATE document_ingests SET work_status=:state WHERE id=:id'), {'state': 'QUEUED', 'id': identity})
        after = self.read(identity, token, sessions=sessions)
        self.assertGreater(after['revision'], before['revision'])
        with self.assertRaises(DBAPIError) as denied:
            with engine.begin() as connection:
                connection.execute(text('INSERT INTO preparation_ingest_events(revision,epoch,ingest_id,token,operation) '
                    'SELECT :revision,epoch,:id,:token,\'INSERT\' FROM preparation_ingest_history_epoch'),
                    {'revision': after['revision'] + 10000, 'id': identity, 'token': token})
        self.assertIn('permission denied for table preparation_ingest_events', str(denied.exception))
        with self.assertRaises(DBAPIError) as denied_sequence:
            with engine.begin() as connection:
                connection.execute(text('SELECT pg_catalog.nextval(CAST(:sequence AS regclass))'),
                    {'sequence': self.schema + '.preparation_ingest_events_revision_seq'})
        self.assertIn('permission denied for sequence preparation_ingest_events_revision_seq', str(denied_sequence.exception))
        self.assertEqual(self.read(identity, token, sessions=sessions)['revision'], after['revision'])
