"""Private PG13: slow copy reads must not starve publication or lose TOCTOU guards."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event
from unittest.mock import patch
import os
import unittest

from sqlalchemy import select
from app.models import User, OrderDraft
from app.models.audit_log import AuditLog
from app.models.document_ingest import DocumentIngest
from app.domain.document_register import attachment_jobs as jobs
from app.domain.declarations import attachment_packager as packages
from test_document_attachment_jobs import DocumentAttachmentJobsTests, CleanScanner


class DocumentCopyReadConcurrencyTests(unittest.TestCase):
    def setUp(self):
        if not os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'):
            self.skipTest('Requires isolated PG13 fixture, never application DB')
        self.base = DocumentAttachmentJobsTests()
        self.base.setUp()
        self.addCleanup(self.base.doCleanups)
        self.fixture = self.base.fixture
        self.queued = self.base.queue()
        self.assertEqual(self.base.work()['state'], 'needs_review')
        self.identity = self.queued['jobs'][0]['job_id']

    def audit_count(self):
        with self.fixture.sessions() as db:
            return len(list(db.scalars(select(AuditLog).where(
                AuditLog.event_type == 'document_attachment_copy_viewed'))))

    def overlap(self, *, slow_analysis=False):
        rendered, publish, read_entered, finish_read = (Event() for _ in range(4))
        def prepare(data, sha, pages):
            rendered.set()
            if not publish.wait(12):
                raise AssertionError('worker publication was not released')
            return self.base.copy(data, sha, pages)
        def wait_read():
            read_entered.set()
            if not finish_read.wait(12):
                raise AssertionError('copy read was not released')
        class Scanner(CleanScanner):
            def scan(self, data):
                if not slow_analysis:
                    wait_read()
                return super().scan(data)
        actual_source = jobs._source
        def source(*args, **kwargs):
            if slow_analysis and kwargs.get('lock_context') is False:
                wait_read()
            return actual_source(*args, **kwargs)
        with patch.object(jobs, 'configured_scanner', return_value=Scanner()), \
                patch.object(jobs, '_source', side_effect=source), ThreadPoolExecutor(2) as executor:
            worker = executor.submit(jobs.run_one, scanner=CleanScanner(), prepare_copy=prepare)
            try:
                self.assertTrue(rendered.wait(5))
                reader = executor.submit(jobs.read_copy, 1, 1, self.identity)
                self.assertTrue(read_entered.wait(5))
                publish.set()
                # Fixture lock_timeout is 3 seconds: publication must finish
                # while read validation is deliberately still suspended.
                result = worker.result(timeout=2)
                self.assertEqual(result['state'], 'needs_review')
                self.assertFalse(reader.done())
                finish_read.set()
                output, filename = reader.result(timeout=5)
                self.assertTrue(output.startswith(b'%PDF-'))
                self.assertTrue(filename.endswith('.pdf'))
            finally:
                publish.set()
                finish_read.set()
        self.assertEqual(self.audit_count(), 1)

    def test_av_does_not_block_another_jobs_publication(self):
        self.overlap()

    def test_full_source_analysis_does_not_hold_row_locks(self):
        self.overlap(slow_analysis=True)

    def reject_race(self, mutate, expected=packages.DeclarationAttachmentConflictError):
        before = self.audit_count()
        class Scanner(CleanScanner):
            def scan(self, data):
                mutate()
                return super().scan(data)
        with patch.object(jobs, 'configured_scanner', return_value=Scanner()):
            with self.assertRaises(expected):
                jobs.read_copy(1, 1, self.identity)
        self.assertEqual(self.audit_count(), before)

    def test_source_receipt_change_during_av_is_rejected(self):
        def mutate():
            with self.fixture.sessions() as db:
                db.scalar(select(DocumentIngest)).updated_at += timedelta(seconds=1)
                db.commit()
        self.reject_race(mutate)

    def test_reader_access_revoked_during_av_is_rejected(self):
        def mutate():
            with self.fixture.sessions() as db:
                db.get(User, 1).is_active = False
                db.commit()
        self.reject_race(mutate, packages.DeclarationAttachmentAccessError)

    def test_receipt_owner_changed_during_av_is_rejected(self):
        def mutate():
            with self.fixture.sessions() as db:
                db.scalar(select(DocumentIngest)).client_id = 2
                db.commit()
        self.reject_race(mutate)

    def test_output_tampered_during_av_is_rejected(self):
        with self.fixture.sessions() as db:
            job = jobs._load(db.get(OrderDraft, 1))['jobs'][0]
        self.reject_race(lambda: jobs._path(job).write_bytes(b'%PDF-tampered'))

    def test_original_tampered_during_av_is_rejected(self):
        from pathlib import Path
        with self.fixture.sessions() as db:
            path = Path(db.scalar(select(DocumentIngest)).storage_path)
        # Existing original is synthetic private fixture data, never real PDFs.
        self.reject_race(lambda: path.write_bytes(b'%PDF-tampered'), Exception)
