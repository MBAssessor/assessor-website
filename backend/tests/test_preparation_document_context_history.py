"""Explicit local candidate installation, synthetic context only; no deletion."""
import os
from pathlib import Path
from uuid import uuid4
import unittest
from unittest.mock import Mock
from sqlalchemy import text, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from sqlalchemy.exc import DBAPIError
from app.models import DraftDocument
from app.models.order import Order
from app.models.order_document import OrderDocument
from app.models.inbound_message import InboundMessage
from app.models.inbound_message_attachment import InboundMessageAttachment
from app.domain.preparation.document_context_history import observe_document_context_revision_in_session as observe
import test_attachment_packages as fixtures


class ContextInputTests(unittest.TestCase):
    def test_strict_inputs_return_unavailable_without_sql(self):
        db = Mock()
        for changed in ({'schema':'x;sql'}, {'source_table':'users'}, {'source_id':True},
                        {'source_id':0}, {'source_id':'1'}, {'source_id':2**63}):
            args = {'schema':'valid', 'source_table':'draft_documents', 'source_id':1, **changed}
            self.assertEqual(observe(db, **args)['state'], 'unavailable')
        db.execute.assert_not_called()


@unittest.skipUnless(os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'), 'private PostgreSQL only')
class ContextHistoryTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.AttachmentPackageTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.engine = self.fixture.engine
        with self.engine.connect() as c:
            self.schema = c.execute(text('SELECT current_schema()')).scalar_one()

    def install(self):
        path = Path(__file__).resolve().parents[1]/'app/db/preparation_schemas/document_context_history_postgresql.sql'
        with self.engine.begin() as c, c.connection.driver_connection.cursor() as cursor:
            cursor.execute(path.read_text(encoding='utf-8'))

    def read(self, table='draft_documents', identity=2, sessions=None):
        with (sessions or self.fixture.sessions)() as db:
            return observe(db, schema=self.schema, source_table=table, source_id=identity)

    def add_all_sources(self):
        self.fixture.add_document(2, b'Synthetic context original', 'synthetic-context.txt')
        with self.fixture.sessions() as db:
            db.add(Order(id=1, client_id=1, order_no='SYN-CONTEXT-1', title='Synthetic', status='draft', created_by_user_id=1))
            db.flush()
            db.add(OrderDocument(id=1, order_id=1, client_id=1, doc_type='OTHER', filename_original='synthetic.txt',
                mime='text/plain', size=1, sha256='a'*64, storage_path='synthetic/not-opened', uploaded_by_user_id=1))
            db.add(InboundMessage(id=1, provider='synthetic', provider_message_id=str(uuid4()),
                from_email='synthetic@example.invalid', client_id=1, status='new'))
            db.flush()
            db.add(InboundMessageAttachment(id=1, inbound_message_id=1, filename='synthetic.txt',
                content_type='text/plain', size=1, sha256='a'*64, storage_path='synthetic/not-opened'))
            db.commit()

    def test_missing_candidate_and_repeatable_read_leave_session_usable(self):
        with self.fixture.sessions() as db:
            result = observe(db, schema=self.schema, source_table='draft_documents', source_id=1)
            self.assertEqual(result['state'], 'unavailable')
            self.assertEqual(db.execute(text('SELECT 1')).scalar_one(), 1)
        self.install()
        with self.fixture.sessions() as db:
            db.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
            result = observe(db, schema=self.schema, source_table='draft_documents', source_id=1)
            self.assertEqual(result['state'], 'unavailable')

    def test_legacy_never_backfilled_or_promoted_after_update(self):
        self.install()
        self.assertEqual(self.read(identity=1)['state'], 'legacy_history_unavailable')
        with self.engine.begin() as c:
            c.execute(text("UPDATE draft_documents SET filename='synthetic-legacy-change' WHERE id=1"))
        result = self.read(identity=1)
        self.assertEqual(result['state'], 'legacy_history_unavailable')
        self.assertIsNone(result['insertion_revision'])

    def test_all_three_sources_change_restore_and_relation_identity(self):
        self.install(); self.add_all_sources()
        for table, identity, column, original in [('draft_documents',2,'filename','synthetic-context.txt'),
                ('order_documents',1,'filename_original','synthetic.txt'),
                ('inbound_message_attachments',1,'filename','synthetic.txt')]:
            before = self.read(table, identity)
            self.assertEqual(before['state'], 'observed_untrusted')
            for value in ('synthetic-changed', original):
                with self.engine.begin() as c:
                    c.execute(text(f'UPDATE {table} SET {column}=:v WHERE id=:id'), {'v':value,'id':identity})
            after = self.read(table, identity)
            self.assertGreater(after['revision'], before['revision'])
            self.assertEqual(after['insertion_revision'], before['insertion_revision'])
            self.assertNotEqual(after['relation_oid'], 0)
            for key in ('protection_verified','source_change_history_verified','approved','eligible_for_mapping'):
                self.assertFalse(after[key])
        self.assertNotEqual(self.read('order_documents',1)['relation_oid'],
                            self.read('inbound_message_attachments',1)['relation_oid'])

    def test_other_source_and_rollback_do_not_change_observation(self):
        self.install(); self.add_all_sources()
        before = self.read()
        with self.engine.begin() as c:
            c.execute(text("UPDATE draft_documents SET filename='synthetic-other-row' WHERE id=1"))
        self.assertEqual(self.read(), before)
        with self.engine.connect() as c:
            c.execute(text("UPDATE draft_documents SET filename='synthetic-rollback' WHERE id=2"))
            c.rollback()
        self.assertEqual(self.read(), before)

    def test_source_identity_and_history_edits_rejected_without_deletion(self):
        self.install(); self.add_all_sources()
        before = self.read()
        for sql in ('UPDATE draft_documents SET id=99 WHERE id=2',
                    'UPDATE preparation_document_context_events SET operation=operation',
                    'UPDATE preparation_document_context_epoch SET epoch=epoch'):
            with self.assertRaises(DBAPIError), self.engine.begin() as c:
                c.execute(text(sql))
        self.assertEqual(self.read(), before)

    def test_dirty_session_does_not_flush_or_discard_caller_edits(self):
        self.install(); self.add_all_sources()
        with self.fixture.sessions() as db:
            row = db.get(DraftDocument, 2)
            row.filename = 'synthetic-uncommitted'
            result = observe(db, schema=self.schema, source_table='draft_documents', source_id=2)
            self.assertEqual(result['state'], 'unavailable')
            self.assertIn(row, db.dirty)

    def test_restricted_login_can_capture_but_cannot_insert_history(self):
        self.install(); self.add_all_sources()
        role = 'wa_context_test_'+uuid4().hex
        with self.engine.begin() as c:
            c.exec_driver_sql(f'CREATE ROLE "{role}" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS')
            c.exec_driver_sql(f'GRANT USAGE ON SCHEMA "{self.schema}" TO "{role}"')
            c.exec_driver_sql(f'GRANT SELECT,UPDATE ON draft_documents TO "{role}"')
            c.exec_driver_sql(f'GRANT SELECT ON preparation_document_context_events,preparation_document_context_epoch TO "{role}"')
        url = make_url(os.environ['DOCUMENT_PIPELINE_TEST_PG_DSN'])
        app = create_engine(url.set(username=role), connect_args={'options':f'-csearch_path={self.schema} -clock_timeout=3000 -cstatement_timeout=15000'})
        self.addCleanup(app.dispose)
        sessions = sessionmaker(bind=app)
        before = self.read(sessions=sessions)
        with app.begin() as c:
            self.assertEqual(c.execute(text('SELECT current_user=session_user')).scalar_one(), True)
            c.execute(text("UPDATE draft_documents SET filename='synthetic-app-change' WHERE id=2"))
        self.assertGreater(self.read(sessions=sessions)['revision'], before['revision'])
        with self.assertRaises(DBAPIError) as denied, app.begin() as c:
            c.execute(text('INSERT INTO preparation_document_context_events '
                '(revision,epoch,relation_oid,source_table,source_id,operation) '
                'SELECT revision+100000,epoch,relation_oid,source_table,source_id,operation '
                'FROM preparation_document_context_events ORDER BY revision DESC LIMIT 1'))
        self.assertEqual(denied.exception.orig.pgcode, '42501')
        self.assertIn('permission denied for table preparation_document_context_events', str(denied.exception))

    def test_candidate_not_discovered_as_migration_and_no_document_values_stored(self):
        from app.db.migrations.runner import discover_migration_files
        self.assertFalse(any('document_context_history' in str(p) for p in discover_migration_files()))
        self.install(); self.add_all_sources()
        with self.engine.connect() as c:
            serialized = c.execute(text('SELECT row_to_json(e)::text FROM preparation_document_context_events e')).scalars().all()
        self.assertTrue(serialized)
        self.assertTrue(all('synthetic' not in value and 'storage_path' not in value for value in serialized))
