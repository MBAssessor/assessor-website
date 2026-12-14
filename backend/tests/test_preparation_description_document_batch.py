"""Actual private PG document grouping; synthetic originals and schemas retained."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
import os
from threading import Event
from time import monotonic, sleep
import unittest
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import event, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import description_document_batch as batch
from app.domain.preparation import description_sources as sources
from app.domain.preparation import description_revision_binding as revisions
from app.domain.preparation import description_context_binding as contexts
from app.domain.preparation import description_context_links as v3
from app.domain.preparation import description_links as links
from app.domain.preparation import description_context_reviews as reviews
from app.domain.preparation import description_review_bundle as bundles
from app.models.document_ingest import DocumentIngest
import test_preparation_description_context_links as fixtures
from test_preparation_description_link_builders import _pinned_modules
from test_preparation_invoice_lines import row


@unittest.skipUnless(os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'), 'private PostgreSQL only')
class DocumentBatchPgTests(unittest.TestCase):
    def setUp(self):
        self.h = fixtures.ContextLinkTests()
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)
        self.engine = self.h.base.app_engine
        self.fixture = self.h.base.fixture
        self.schema = self.h.schema
        self.record_id = self.h.record_id
        self.first = {'record_id': self.record_id, 'request': {'link': deepcopy(self.h.payload)},
                      'link_receipt': self.h.preview()}

    def observe(self, db, entries=None):
        return batch._observe_document_batch_in_session(
            db, schema=self.schema, draft_id=1, actor_id=1,
            record_id=self.record_id, entries=entries or [self.first])

    def refresh_entries(self, entries):
        # Adding another actual document changes the case preflight. Bind each
        # saved link to the final case, rather than masking that freshness gate.
        with Session(self.engine) as db:
            report, targets = links._context(db, 1, 1, self.record_id)
        for entry in entries:
            link = entry['request']['link']
            link.update(expected_dataset_id=report['dataset_id'],
                        expected_dataset_sha256=report['dataset_sha256'],
                        expected_preflight_fingerprint=report['fingerprint'],
                        expected_target_sha256=targets[0]['target_sha256'])
            entry['link_receipt'] = self.h.preview(link)

    def add_entry(self, identity, artifact, filename, selector):
        # The exact bytes and supplied extraction are independently bound. This
        # fixture tests location/receipt orchestration, not extractor accuracy.
        data = ('Synthetic retained original ' + str(identity)).encode()
        path = self.fixture.add_document(identity, data, filename)
        with self.fixture.sessions() as db:
            job = db.scalar(select(DocumentIngest).where(DocumentIngest.draft_document_id == identity))
            job.extraction = deepcopy(artifact)
            db.commit()
        evidence = dict(document_id=identity,
                        expected_original_sha256=hashlib.sha256(data).hexdigest(),
                        expected_extraction_sha256=sources.artifact_digest(artifact), **selector)
        kind = 'cell' if 'source' in selector else 'text'
        with Session(self.engine) as db:
            revision = revisions.bind_description_revision_in_session(
                db, schema=self.schema, draft_id=1, actor_user_id=1, payload=evidence, kind=kind)
            context = contexts.bind_description_context_in_session(
                db, schema=self.schema, draft_id=1, actor_user_id=1, payload=evidence, kind=kind)
        link = {**self.h.payload, 'evidence': {'kind': kind, 'request': evidence},
                'expected_content_receipt_sha256': revision['receipt']['content']['receipt_sha256'],
                'expected_revision_receipt_sha256': revision['receipt_sha256'],
                'expected_context_receipt_sha256': context['receipt_sha256']}
        entry = {'record_id': self.record_id, 'request': {'link': link}}
        self.refresh_entries([entry])
        return entry, path

    def test_text_office_full_pinned_equality_and_two_reads_per_distinct_document(self):
        xlsx = {'method': 'xlsx_cells', 'text': 'Synthetic steel', 'warnings': [],
                'structured_rows_limited': False, 'structured_rows': [row(2, ['Pump A123', 'steel'])]}
        xentry, _ = self.add_entry(4, xlsx, 'batch.xlsx', dict(
            source={'kind': 'xlsx', 'sheet': 'Invoice', 'row': 2}, column=2, quote='steel', literal='steel'))
        docx = {'method': 'docx_xml', 'text': 'Synthetic steel', 'warnings': [],
                'structured_rows_limited': False, 'structured_rows_field_detection_version': 2,
                'structured_rows': [{'source': {'kind': 'docx', 'part': 'word/document.xml',
                                                'table': 1, 'row': 2},
                                     'structure_uncertain': False,
                                     'cells': [{'column': 1, 'text': 'steel', 'kind': 'literal'}]}]}
        wentry, _ = self.add_entry(5, docx, 'batch.docx', dict(
            source={'kind': 'docx', 'part': 'word/document.xml', 'table': 1, 'row': 2},
            column=1, quote='steel', literal='steel'))
        # A distinct second selector on the first actual text document.
        evidence = deepcopy(self.h.payload['evidence']['request'])
        evidence.update(start=6, end=10, quote='A123', literal='A123')
        with Session(self.engine) as db:
            rev = revisions.bind_description_revision_in_session(
                db, schema=self.schema, draft_id=1, actor_user_id=1, payload=evidence)
            ctx = contexts.bind_description_context_in_session(
                db, schema=self.schema, draft_id=1, actor_user_id=1, payload=evidence)
        link = {**self.h.payload, 'evidence': {'kind': 'text', 'request': evidence},
                'expected_content_receipt_sha256': rev['receipt']['content']['receipt_sha256'],
                'expected_revision_receipt_sha256': rev['receipt_sha256'],
                'expected_context_receipt_sha256': ctx['receipt_sha256']}
        second = {'record_id': self.record_id, 'request': {'link': link}}
        entries = [wentry, self.first, xentry, second]
        self.refresh_entries(entries)
        baseline = _pinned_modules()
        self.assertIsNotNone(baseline, 'pinned old v3 required')
        writes = []
        def capture(_c, _cur, sql, _p, _ctx, _many):
            if sql.lstrip().upper().startswith(('INSERT', 'UPDATE', 'DELETE', 'REPLACE')):
                writes.append(sql)
        event.listen(self.engine, 'before_cursor_execute', capture)
        try:
            with Session(self.engine) as db:
                with patch.object(sources, 'verified_bytes', wraps=sources.verified_bytes) as original:
                    previews, witness = self.observe(db, entries)
                    self.assertEqual(original.call_count, 6)  # 2*K, K=3; four selectors.
                    self.assertEqual(batch._recheck_document_batch_in_session(db, witness), witness.digest)
                    self.assertEqual(original.call_count, 6)
                for entry, actual in zip(entries, previews):
                    old = baseline['description_context_links'].preview_context_description_link_in_session(
                        db, schema=self.schema, draft_id=1, actor_id=1,
                        record_id=self.record_id, payload=entry['request']['link'])
                    self.assertEqual(actual, old)
                    self.assertEqual(actual['fingerprint'], old['fingerprint'])
                    self.assertIs(actual['approved'], False)
                self.assertNotEqual(previews[1]['content']['receipt_sha256'],
                                    previews[3]['content']['receipt_sha256'])
        finally:
            event.remove(self.engine, 'before_cursor_execute', capture)
        self.assertEqual(writes, [])
        # Now record the exact four links through the actual audited writer.
        # The public grouped path must do 4*K original reads for K=3, N=4.
        with self.h.base.engine.begin() as connection:
            connection.exec_driver_sql(f'GRANT INSERT ON audit_log TO "{self.h.base.app}"')
            connection.exec_driver_sql(f'GRANT USAGE ON SEQUENCE audit_log_id_seq TO "{self.h.base.app}"')
        sessions = sessionmaker(bind=self.engine)
        with patch.object(packages, 'SessionLocal', sessions):
            for index, entry in enumerate(entries):
                ledger = reviews.record_description_context_review(
                    self.schema, 1, 1, self.record_id, dict(
                        request_id=str(uuid4()), expected_revision=index,
                        expected_link_fingerprint=entry['link_receipt']['fingerprint'],
                        link=entry['request']['link'], reviewed_correspondence=True,
                        correspondence_reason='Synthetic exact item correspondence checked',
                        reviewed_source_role=True, source_role_reason='Synthetic source role checked separately',
                        reviewed_property=True, property_reason='Synthetic exact location property checked'))
        link = entries[0]['request']['link']
        selected = {key: link[key] for key in (
            'expected_dataset_id', 'expected_dataset_sha256', 'expected_preflight_fingerprint',
            'target_goods_item_number', 'expected_target_sha256')}
        selected.update(expected_ledger_revision=4,
                        receipt_sha256s=[entry['receipt_sha256'] for entry in ledger['entries']])
        with Session(self.engine) as db, patch.object(
                sources, 'verified_bytes', wraps=sources.verified_bytes) as original:
            result = bundles.observe_description_review_bundle_in_session(
                db, schema=self.schema, draft_id=1, actor_id=1, record_id=self.record_id, payload=selected)
            self.assertEqual(original.call_count, 12)
            self.assertEqual(len(result['observations']), 4)
            self.assertEqual([item['current_preview'] for item in result['observations']], previews)

    def test_unauthorized_second_document_precedes_every_original(self):
        artifact = {'method': 'utf8_text', 'text': 'steel', 'warnings': []}
        second, _ = self.add_entry(4, artifact, 'second.txt', dict(start=0, end=5, quote='steel', literal='steel'))
        self.refresh_entries([self.first, second])
        with self.fixture.sessions() as db:
            db.execute(text('UPDATE document_ingests SET client_id=2 WHERE draft_document_id=4'))
            db.commit()
        with Session(self.engine) as db, patch.object(sources, 'verified_bytes') as original:
            with self.assertRaises(packages.DeclarationAttachmentError), db.begin_nested():
                self.observe(db, [self.first, second])
            original.assert_not_called()
            self.assertEqual(db.execute(text('SELECT 1')).scalar_one(), 1)

    def test_discovery_path_and_link_change_reject_before_original(self):
        real = batch._lock_discovered
        for sql in ("UPDATE document_ingests SET storage_path=storage_path||'-changed' WHERE draft_document_id=3",
                    'UPDATE draft_documents SET order_document_id=NULL WHERE id=3'):
            with self.subTest(sql=sql), Session(self.engine) as db:
                def mutate(*args, **kwargs):
                    real(*args, **kwargs)
                    db.execute(text(sql))
                with patch.object(batch, '_lock_discovered', side_effect=mutate), \
                        patch.object(sources, 'verified_bytes') as original:
                    with self.assertRaises(packages.DeclarationAttachmentError), db.begin_nested():
                        self.observe(db)
                    original.assert_not_called()
                self.assertEqual(db.execute(text('SELECT 1')).scalar_one(), 1)

    def test_changed_original_between_passes_rejected_without_database_update(self):
        entry, path = self.add_entry(4, {'method': 'utf8_text', 'text': 'steel', 'warnings': []},
                                   'tamper.txt', dict(start=0, end=5, quote='steel', literal='steel'))
        # Retain pre-tamper bytes beside the owned synthetic original; no delete.
        path.with_name('before-batch-tamper').write_bytes(path.read_bytes())
        real = batch._content_pass
        count = 0
        def mutate(*args, **kwargs):
            nonlocal count
            value = real(*args, **kwargs)
            count += 1
            if count == 1:
                path.write_bytes(b'Synthetic changed original')
            return value
        with Session(self.engine) as db, patch.object(batch, '_content_pass', side_effect=mutate):
            with self.assertRaises(packages.DeclarationAttachmentConflictError), db.begin_nested():
                self.observe(db, [entry])
            self.assertEqual(db.execute(text('SELECT 1')).scalar_one(), 1)

    def test_invalid_second_selector_and_file_errors_are_controlled(self):
        invalid = deepcopy(self.first)
        invalid['request']['link']['evidence']['request'].update(start=0, end=5, quote='steel', literal='steel')
        with Session(self.engine) as db:
            with self.assertRaises(packages.DeclarationAttachmentConflictError), db.begin_nested():
                self.observe(db, [self.first, invalid])
            self.assertEqual(db.execute(text('SELECT 1')).scalar_one(), 1)
        for error in (FileNotFoundError('synthetic absent original'), PermissionError('synthetic denied original')):
            with self.subTest(error=type(error).__name__), Session(self.engine) as db:
                with patch.object(sources, 'verified_bytes', side_effect=error):
                    with self.assertRaises(packages.DeclarationAttachmentConflictError), db.begin_nested():
                        self.observe(db)
                self.assertEqual(db.execute(text('SELECT 1')).scalar_one(), 1)

    def test_ingest_and_context_change_restore_rejected_and_rolled_back(self):
        real = batch._content_pass
        for table, column, identity in (('document_ingests', 'scanner_version', None),
                                        ('order_documents', 'filename_original', 1)):
            with self.subTest(table=table), Session(self.engine) as db:
                where = 'draft_document_id=3' if identity is None else 'id=1'
                before = db.execute(text(f'SELECT {column} FROM {table} WHERE {where}')).scalar_one()
                history_table = ('preparation_ingest_events' if table == 'document_ingests'
                                 else 'preparation_document_context_events')
                history_before = db.execute(text(
                    f'SELECT count(*),max(revision) FROM {history_table}')).one()
                def mutate(*args, **kwargs):
                    value = real(*args, **kwargs)
                    db.execute(text(f'UPDATE {table} SET {column}=:v WHERE {where}'), {'v': 'synthetic-change'})
                    db.execute(text(f'UPDATE {table} SET {column}=:v WHERE {where}'), {'v': before})
                    return value
                with patch.object(batch, '_content_pass', side_effect=mutate):
                    with self.assertRaises(packages.DeclarationAttachmentError), db.begin_nested():
                        self.observe(db)
                self.assertEqual(db.execute(text(f'SELECT {column} FROM {table} WHERE {where}')).scalar_one(), before)
                self.assertEqual(db.execute(text(
                    f'SELECT count(*),max(revision) FROM {history_table}')).one(), history_before)
                self.assertEqual(db.execute(text('SELECT 1')).scalar_one(), 1)

    def test_fresh_session_holds_actual_ingest_and_context_locks_until_rollback(self):
        # No public verifier runs in the holder Session before the batch.
        for table, where, column in (('document_ingests', 'draft_document_id=3', 'scanner_version'),
                                     ('order_documents', 'id=1', 'filename_original')):
            with self.subTest(table=table), Session(self.engine) as holder:
                self.observe(holder)
                holder_pid = holder.execute(text('SELECT pg_backend_pid()')).scalar_one()
                started, done = Event(), Event()
                writer_pid = []
                def writer():
                    with self.engine.connect() as connection:
                        writer_pid.append(connection.execute(text('SELECT pg_backend_pid()')).scalar_one())
                        started.set()
                        try:
                            connection.execute(text(f'UPDATE {table} SET {column}={column} WHERE {where}'))
                        finally:
                            connection.rollback()
                            done.set()
                with ThreadPoolExecutor(max_workers=1) as executor:
                    future = executor.submit(writer)
                    try:
                        self.assertTrue(started.wait(2))
                        blocked = False
                        deadline = monotonic() + 2
                        with self.h.base.engine.connect() as inspector:
                            while monotonic() < deadline:
                                blockers = inspector.execute(text('SELECT pg_blocking_pids(:pid)'),
                                                             {'pid': writer_pid[0]}).scalar_one()
                                if holder_pid in blockers:
                                    blocked = True
                                    break
                                sleep(.02)
                        self.assertTrue(blocked)
                        self.assertFalse(done.is_set())
                    finally:
                        holder.rollback()
                    future.result(timeout=5)
                    self.assertTrue(done.is_set())


if __name__ == '__main__':
    unittest.main()
