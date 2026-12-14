"""Bounded GET fan-out and mutation safety in random isolated PG13 schemas."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import timedelta
from inspect import signature
from threading import Barrier, Event, current_thread
from unittest.mock import patch
import os
import unittest

from fastapi import HTTPException
from sqlalchemy import event, select
from sqlalchemy.exc import SQLAlchemyError
from app.models import User, OrderDraft
from app.models.role import Role
from app.models.document_ingest import DocumentIngest
from app.domain.declarations import attachment_packager as packages
from app.domain.document_register import preview, reviews, goods, shipment, attachment_jobs
from app.domain.document_register import reconciliation, reconciliation_jobs, reconciliation_answers, attachment_binding
from app.domain.document_register import descriptions, document_links, shipment_context
from app.domain.preparation import saved_forms
from app.api.v1.endpoints import document_register as api
from test_document_register_reviews import DocumentRegisterReviewTests


class DocumentRegisterReadConcurrencyTests(unittest.TestCase):
    def setUp(self):
        if not os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'):
            self.skipTest('Requires private PG13 fixture, never application DB')
        self.base = DocumentRegisterReviewTests()
        self.base.setUp()
        self.addCleanup(self.base.doCleanups)
        self.fixture = self.base.fixture

    def fanout(self, save=False):
        functions = [preview.inspect_register, reviews.inspect_reviews, goods.inspect_goods,
                     shipment.inspect_shipment, attachment_jobs.inspect_jobs,
                     descriptions.inspect_descriptions, document_links.inspect_links]
        payload = self.base.payload()
        barrier, release = Barrier(len(functions) + 1), Event()
        seen, locked = set(), []
        actual = preview.candidates.analyze_review
        def analyze(*args, **kwargs):
            name = current_thread().name
            if name.startswith('readonly-get') and name not in seen:
                seen.add(name)
                barrier.wait(timeout=8)
                if not release.wait(12):
                    raise AssertionError('GET analysis was not released')
            return actual(*args, **kwargs)
        def observe(connection, cursor, statement, parameters, context, executemany):
            if 'FOR UPDATE' in statement.upper():
                locked.append((current_thread().name, statement))
        event.listen(self.fixture.engine, 'before_cursor_execute', observe)
        self.addCleanup(event.remove, self.fixture.engine, 'before_cursor_execute', observe)
        with patch.object(preview.candidates, 'analyze_review', side_effect=analyze), \
                ThreadPoolExecutor(len(functions), thread_name_prefix='readonly-get') as pool:
            futures = [pool.submit(fn, 1, 1) for fn in functions]
            try:
                # All readers reach expensive analysis simultaneously, even
                # with the fixture's unmodified three-second lock timeout.
                barrier.wait(timeout=8)
                if save:
                    with ThreadPoolExecutor(1, thread_name_prefix='mutation') as writer:
                        result = writer.submit(self.base.save, payload).result(timeout=2)
                    self.assertEqual(result['revision'], 1)
                release.set()
                for future in futures:
                    if save:
                        with self.assertRaises(packages.DeclarationAttachmentConflictError):
                            future.result(timeout=8)
                    else:
                        self.assertIsInstance(future.result(timeout=8), dict)
            finally:
                release.set()
        self.assertFalse([sql for name, sql in locked if name.startswith('readonly-get')])
        if save:
            self.assertTrue([sql for name, sql in locked if name.startswith('mutation')])

    def test_get_fanout_never_takes_mutation_row_locks(self):
        self.fanout()

    def test_saved_forms_read_does_not_take_mutation_row_locks(self):
        locked = []
        def observe(connection, cursor, statement, parameters, context, executemany):
            if 'FOR UPDATE' in statement.upper():
                locked.append(statement)
        event.listen(self.fixture.engine, 'before_cursor_execute', observe)
        try:
            self.assertEqual(saved_forms.inspect_saved_forms(1, 1)['items'], [])
        finally:
            event.remove(self.fixture.engine, 'before_cursor_execute', observe)
        self.assertEqual(locked, [])

    def test_unlinked_context_and_binding_are_denied_before_original_io(self):
        with patch.object(preview, '_source', side_effect=AssertionError('private I/O forbidden')):
            for function in (shipment_context.inspect_context, attachment_binding.inspect_binding):
                with self.subTest(function=function.__name__):
                    with self.assertRaises(packages.DeclarationAttachmentAccessError):
                        function(1, 1, 98765)

    def test_saved_forms_metadata_read_does_not_open_originals(self):
        with patch.object(preview, '_source', side_effect=AssertionError('private I/O forbidden')):
            self.assertEqual(saved_forms.inspect_saved_forms(1, 1)['items'], [])

    def test_human_save_completes_while_five_get_analyses_are_paused(self):
        self.fanout(save=True)

    def race(self, mutate, exception=packages.DeclarationAttachmentConflictError):
        actual = preview.candidates.analyze_review
        changed = False
        def analyze(*args, **kwargs):
            nonlocal changed
            if not changed:
                changed = True
                mutate()
            return actual(*args, **kwargs)
        with patch.object(preview.candidates, 'analyze_review', side_effect=analyze):
            with self.assertRaises(exception):
                preview.inspect_register(1, 1)

    def test_revocation_during_analysis_returns_no_sensitive_preview(self):
        def mutate():
            with self.fixture.sessions() as db:
                db.get(User, 1).is_active = False
                db.commit()
        self.race(mutate, packages.DeclarationAttachmentAccessError)

    def test_role_change_during_analysis_returns_no_preview(self):
        def mutate():
            with self.fixture.sessions() as db:
                db.get(Role, 1).name = 'viewer'
                db.commit()
        self.race(mutate, packages.DeclarationAttachmentAccessError)

    def test_clean_receipt_change_during_analysis_returns_no_preview(self):
        def mutate():
            with self.fixture.sessions() as db:
                db.scalar(select(DocumentIngest)).scan_status = 'FAILED'
                db.commit()
        self.race(mutate)

    def test_source_owner_change_during_analysis_returns_no_preview(self):
        def mutate():
            with self.fixture.sessions() as db:
                db.scalar(select(DocumentIngest)).client_id = 2
                db.commit()
        self.race(mutate)

    def test_original_bytes_change_during_analysis_returns_no_preview(self):
        from pathlib import Path
        def mutate():
            with self.fixture.sessions() as db:
                path = Path(db.scalar(select(DocumentIngest)).storage_path)
            path.write_bytes(b'%PDF-tampered-private-fixture')
        self.race(mutate)

    def test_unrelated_technical_progress_does_not_invalidate_source_preview(self):
        actual = preview.candidates.analyze_review
        changed = False
        def analyze(*args, **kwargs):
            nonlocal changed
            if not changed:
                changed = True
                with self.fixture.sessions() as db:
                    draft = db.get(OrderDraft, 1)
                    draft.extracted_data = {**deepcopy(draft.extracted_data),
                        '_document_attachment_jobs_v1': {'private_fixture_progress': 1}}
                    db.commit()
            return actual(*args, **kwargs)
        with patch.object(preview.candidates, 'analyze_review', side_effect=analyze):
            self.assertEqual(preview.inspect_register(1, 1)['files'][0]['state'], 'available')

    def test_shared_mutation_defaults_remain_locked(self):
        for function, parameter in [(packages._context, 'lock'),
                (preview.inspect_register_in_session, 'lock_context'),
                (attachment_jobs._source, 'lock_context'), (attachment_jobs._source, 'lock_sources'),
                (shipment._states, 'lock_context'),
                (reconciliation.inspect_reconciliation_in_session, 'lock_context'),
                (reconciliation_jobs._context, 'lock_context'),
                (reconciliation_answers._observe, 'lock_context'),
                (attachment_binding._observe, 'lock_context'),
                (descriptions._snapshot, 'lock_context'),
                (document_links._snapshot, 'lock_context'),
                (saved_forms._context, 'lock_context')]:
            self.assertIs(signature(function).parameters[parameter].default, True)

    def test_get_sql_error_is_not_reported_as_unknown_mutation(self):
        def broken():
            raise SQLAlchemyError('synthetic read failure')
        with self.assertRaises(HTTPException) as read:
            api._read_operation(broken)
        self.assertEqual(read.exception.status_code, 503)
        self.assertEqual(read.exception.detail, 'document_register_temporarily_unavailable')
        with self.assertRaises(HTTPException) as mutation:
            api._operation(broken)
        self.assertEqual(mutation.exception.detail, 'document_register_outcome_unknown')
