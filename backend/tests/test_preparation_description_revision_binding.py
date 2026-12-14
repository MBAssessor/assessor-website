"""Synthetic content/observed-revision binding; no extraction quality claim."""
import os
from copy import deepcopy
import unittest
import threading
import time
from uuid import uuid4
from unittest.mock import patch
from sqlalchemy import text, select
from sqlalchemy.orm import Session
from app.domain.preparation import description_revision_binding as adapter, description_sources as sources
from app.domain.declarations import attachment_packager as packages
from app.models.document_ingest import DocumentIngest
from app.models import DraftDocument
import test_preparation_ingest_history_bootstrap as fixtures


class BindingInputTests(unittest.TestCase):
    def test_invalid_outer_identity_never_connects(self):
        class Unconnected:
            new = dirty = deleted = ()
            def get_bind(self):
                raise AssertionError('must not connect')
        for field, value in [('schema', 'a.b'), ('schema', True), ('draft_id', True),
                             ('actor_user_id', '1'), ('kind', [])]:
            args = dict(schema='synthetic', draft_id=1, actor_user_id=1, payload={})
            args[field] = value
            self.assertEqual(adapter.bind_description_revision_in_session(Unconnected(), **args)['state'], 'unavailable')


@unittest.skipUnless(os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'), 'private PostgreSQL only')
class RevisionBoundContentTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.FreshBootstrapTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.helper.execute()
        self.fixture, self.engine, self.schema = self.helper.fixture, self.helper.engine, self.helper.schema
        self.app_engine = self.helper.app_engine
        self.new_id = self.helper.helper.add_new()
        self.artifact = {'method': 'utf8_text', 'text': 'Prefix Pump A123 suffix', 'warnings': []}
        with self.engine.begin() as c:
            for table in ('users', 'roles', 'clients', 'order_drafts', 'draft_documents', 'orders', 'order_documents',
                          'inbound_messages', 'inbound_message_attachments'):
                c.exec_driver_sql(f'GRANT SELECT ON "{self.schema}"."{table}" TO "{self.helper.app}"')
            c.exec_driver_sql(f'GRANT UPDATE ON "{self.schema}".order_drafts TO "{self.helper.app}"')
        with self.fixture.sessions() as db:
            job = db.get(DocumentIngest, self.new_id)
            job.extraction = deepcopy(self.artifact)
            self.payload = dict(document_id=2, expected_original_sha256=job.sha256,
                expected_extraction_sha256=sources.artifact_digest(self.artifact), start=7, end=16,
                quote='Pump A123', literal='A123')
            db.commit()

    def bind(self, **overrides):
        args = dict(schema=self.schema, draft_id=1, actor_user_id=1, payload=self.payload)
        args.update(overrides)
        with Session(self.app_engine) as db:
            return adapter.bind_description_revision_in_session(db, **args)

    def update(self, identity, value):
        with self.app_engine.begin() as c:
            c.execute(text('UPDATE document_ingests SET scanner_version=:value WHERE id=:id'),
                      {'value': value, 'id': identity})

    def test_revision_content_binding_deterministic_and_never_approval(self):
        result = self.bind()
        self.assertEqual(result['state'], 'revision_bound_untrusted')
        self.assertEqual(result, self.bind())
        self.assertEqual(result['receipt_sha256'], sources.artifact_digest(result['receipt']))
        self.assertEqual(result['receipt']['binding']['ingest_id'], self.new_id)
        for key in ('protection_verified', 'source_change_history_verified', 'approved', 'eligible_for_mapping'):
            self.assertFalse(result[key])
            self.assertFalse(result['receipt'][key])

    def test_change_restore_changes_revision_even_when_content_matches(self):
        before = self.bind()
        self.update(self.new_id, 'synthetic-changed')
        self.update(self.new_id, None)
        restored = self.bind()
        self.assertEqual(before['receipt']['content'], restored['receipt']['content'])
        self.assertNotEqual(before['receipt_sha256'], restored['receipt_sha256'])
        self.assertGreater(restored['receipt']['binding']['revision'], before['receipt']['binding']['revision'])
        self.assertEqual(restored['receipt']['binding']['insertion_revision'], before['receipt']['binding']['insertion_revision'])

    def test_other_source_event_does_not_change_binding(self):
        before = self.bind()
        self.update(1, 'unrelated')
        self.assertEqual(before, self.bind())

    def test_actor_rejected_before_original_or_history_read(self):
        with patch.object(sources, 'verified_bytes') as original, patch.object(adapter, 'observe_ingest_revision_in_session') as history:
            with self.assertRaises(packages.DeclarationAttachmentAccessError):
                self.bind(actor_user_id=2)
            original.assert_not_called()
            history.assert_not_called()

    def test_wrong_schema_cannot_bind_other_relation(self):
        with patch.object(adapter, 'observe_ingest_revision_in_session') as history:
            self.assertEqual(self.bind(schema='pg_catalog')['state'], 'unavailable')
            history.assert_not_called()

    def test_real_orm_search_path_shadow_is_rejected(self):
        shadow = 'wa_source_shadow_' + uuid4().hex
        with self.engine.begin() as c:
            c.exec_driver_sql(f'CREATE SCHEMA "{shadow}"')
            c.exec_driver_sql(f'CREATE TABLE "{shadow}".document_ingests (LIKE "{self.schema}".document_ingests INCLUDING ALL)')
            c.exec_driver_sql(f'INSERT INTO "{shadow}".document_ingests SELECT * FROM "{self.schema}".document_ingests')
            c.exec_driver_sql(f'GRANT USAGE ON SCHEMA "{shadow}" TO "{self.helper.app}"')
            c.exec_driver_sql(f'GRANT SELECT ON "{shadow}".document_ingests TO "{self.helper.app}"')
        with Session(self.app_engine) as db:
            db.execute(text(f'SET LOCAL search_path="{shadow}","{self.schema}"'))
            with patch.object(adapter, 'observe_ingest_revision_in_session') as history:
                result = adapter.bind_description_revision_in_session(db, schema=self.schema, draft_id=1,
                    actor_user_id=1, payload=self.payload)
            self.assertEqual(result['state'], 'unavailable')
            history.assert_not_called()

    def test_conflicting_catalog_relation_identity_is_rejected(self):
        real = adapter.inspect_ingest_protection_snapshot_in_session
        def wrong_identity(*args, **kwargs):
            result = real(*args, **kwargs)
            return {**result, 'identity_binding': {**result['identity_binding'], 'source_relation_oid': 0}}
        with patch.object(adapter, 'inspect_ingest_protection_snapshot_in_session', side_effect=wrong_identity):
            result = self.bind()
        self.assertEqual(result['state'], 'unavailable')
        self.assertIsNone(result['receipt'])

    def test_old_repeatable_snapshot_rejected_before_original_read(self):
        with Session(self.app_engine) as db:
            db.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
            with patch.object(sources, 'verified_bytes') as original:
                result = adapter.bind_description_revision_in_session(db, schema=self.schema, draft_id=1,
                    actor_user_id=1, payload=self.payload)
            self.assertEqual(result['state'], 'unavailable')
            original.assert_not_called()

    def test_legacy_source_gets_no_revision_bound_receipt(self):
        with self.fixture.sessions() as db:
            old = db.get(DocumentIngest, 1)
            old.extraction = deepcopy(self.artifact)
            payload = {**self.payload, 'document_id': 1, 'expected_original_sha256': old.sha256}
            db.commit()
        result = self.bind(payload=payload)
        self.assertEqual(result['state'], 'legacy_or_unavailable_history')
        self.assertIsNone(result['receipt'])

    def test_cell_evidence_uses_same_revision_binding(self):
        from test_preparation_invoice_lines import row
        artifact = {'method': 'xlsx_cells', 'text': 'Synthetic cell evidence', 'warnings': [],
            'structured_rows_limited': False, 'structured_rows': [row(2, ['Pump A123', 'steel'])]}
        with self.fixture.sessions() as db:
            db.get(DraftDocument, 2).filename = 'synthetic.xlsx'
            job = db.get(DocumentIngest, self.new_id)
            job.extraction = artifact
            db.commit()
        payload = dict(document_id=2, expected_original_sha256=self.payload['expected_original_sha256'],
            expected_extraction_sha256=sources.artifact_digest(artifact), quote='steel', literal='steel',
            source={'kind': 'xlsx', 'sheet': 'Invoice', 'row': 2}, column=2)
        result = self.bind(kind='cell', payload=payload)
        self.assertEqual(result['state'], 'revision_bound_untrusted')
        self.assertEqual(result['receipt']['content']['location']['kind'], 'cell')

    def test_source_writer_waits_through_locked_content_reverification(self):
        locked, release, writer_started, writer_done = (threading.Event() for _ in range(4))
        state = {}
        real_read = sources.verified_bytes
        def read_original(job):
            state['reads'] = state.get('reads', 0) + 1
            if state['reads'] == 2:
                locked.set()
                if not release.wait(10):
                    raise AssertionError('reader release timeout')
            return real_read(job)
        def reader():
            try:
                with self.app_engine.begin() as c:
                    state['reader_pid'] = c.execute(text('SELECT pg_backend_pid()')).scalar_one()
                    with Session(bind=c) as db:
                        state['receipt'] = adapter.bind_description_revision_in_session(db, schema=self.schema,
                            draft_id=1, actor_user_id=1, payload=self.payload)
            except BaseException as exc:
                state['reader_error'] = exc
        def writer():
            try:
                with self.app_engine.begin() as c:
                    c.exec_driver_sql("SET LOCAL lock_timeout='10s'")
                    state['writer_pid'] = c.execute(text('SELECT pg_backend_pid()')).scalar_one()
                    writer_started.set()
                    c.execute(text('UPDATE document_ingests SET scanner_version=:value WHERE id=:id'),
                              {'value': 'concurrent-change', 'id': self.new_id})
            except BaseException as exc:
                state['writer_error'] = exc
            finally:
                writer_done.set()
        threads = []
        try:
            with patch.object(sources, 'verified_bytes', side_effect=read_original):
                threads.append(threading.Thread(target=reader)); threads[-1].start()
                self.assertTrue(locked.wait(5))
                threads.append(threading.Thread(target=writer)); threads[-1].start()
                self.assertTrue(writer_started.wait(3))
                blocked, deadline = False, time.monotonic()+3
                with self.engine.connect() as observer:
                    while time.monotonic() < deadline:
                        blockers = observer.execute(text('SELECT pg_catalog.pg_blocking_pids(:pid)'),
                            {'pid': state['writer_pid']}).scalar_one()
                        if state['reader_pid'] in blockers:
                            blocked = True
                            break
                        time.sleep(.02)
                self.assertTrue(blocked)
                self.assertFalse(writer_done.is_set())
                release.set()
                for thread in threads:
                    thread.join(10)
        finally:
            release.set()
            for thread in threads:
                thread.join(10)
        self.assertNotIn('reader_error', state)
        self.assertNotIn('writer_error', state)
        self.assertTrue(writer_done.is_set())
        self.assertEqual(state['receipt']['state'], 'revision_bound_untrusted')
        self.assertNotEqual(state['receipt']['receipt_sha256'], self.bind()['receipt_sha256'])
