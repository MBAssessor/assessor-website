"""Private PG13: independent panel reads preserve mutation/CAS protections."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch
import os
import unittest

from sqlalchemy import event, select
from app.models import OrderDraft, User
from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import service
from test_document_register_reviews import DocumentRegisterReviewTests


class PreparationPanelReadConcurrencyTests(unittest.TestCase):
    def setUp(self):
        if not os.environ.get('DOCUMENT_PIPELINE_TEST_PG_DSN'):
            self.skipTest('Requires isolated laptop PG13 fixture')
        self.base = DocumentRegisterReviewTests()
        self.base.setUp()
        self.addCleanup(self.base.doCleanups)
        self.fixture = self.base.fixture

    def overlap(self, readiness, change=None):
        entered, release = Event(), Event()
        actual = service.inspect_sources_in_session if readiness else packages._state
        def slow(*args, **kwargs):
            entered.set()
            if not release.wait(10):
                raise AssertionError('reader not released')
            return actual(*args, **kwargs)
        sql = []
        def observe(connection, cursor, statement, parameters, context, executemany):
            if 'FOR UPDATE' in statement.upper():
                sql.append(statement)
        event.listen(self.fixture.engine, 'before_cursor_execute', observe)
        self.addCleanup(event.remove, self.fixture.engine, 'before_cursor_execute', observe)
        target, name = (service, 'inspect_sources_in_session') if readiness else (packages, '_state')
        function = service.inspect_preparation if readiness else packages.get_attachment_plan
        with patch.object(target, name, side_effect=slow), ThreadPoolExecutor(1) as pool:
            reading = pool.submit(function, 1, 1)
            try:
                self.assertTrue(entered.wait(5))
                # NOWAIT proves that the paused reader holds no mutation lock.
                with self.fixture.sessions() as db:
                    draft = db.scalar(select(OrderDraft).where(OrderDraft.id == 1).with_for_update(nowait=True))
                    if change == 'source':
                        draft.extracted_data = {**draft.extracted_data, 'operator_note': 'concurrent operator input'}
                    elif change == 'access':
                        db.get(User, 1).is_active = False
                    elif change == 'clarification':
                        draft.extracted_data = {**draft.extracted_data, '_preparation_clarifications': {'changed': True}}
                    db.commit()
                release.set()
                if change:
                    with self.assertRaises((packages.DeclarationAttachmentConflictError, packages.DeclarationAttachmentAccessError)):
                        reading.result(timeout=10)
                else:
                    value = reading.result(timeout=10)
                    self.assertFalse(value.get('ready_for_submission', False))
            finally:
                release.set()
        # Only our deliberate writer takes a row lock.
        self.assertEqual(len(sql), 1)

    def test_plan_reader_does_not_hold_a_mutation_lock(self):
        self.overlap(False)

    def test_readiness_reader_does_not_hold_a_mutation_lock(self):
        self.overlap(True)

    def test_plan_source_change_is_rejected(self):
        self.overlap(False, 'source')

    def test_readiness_access_revoked_during_read_is_rejected(self):
        self.overlap(True, 'access')

    def test_readiness_clarification_changed_during_read_is_rejected(self):
        self.overlap(True, 'clarification')
