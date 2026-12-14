"""Real independent connections, retained SQLite file or private guarded PG schema."""
from copy import deepcopy
import threading
import time
from uuid import uuid4
import unittest
from unittest.mock import patch
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.orm import sessionmaker
from app.domain.preparation import description_reviews as reviews
from app.domain.declarations import attachment_packager as packages
from app.models.audit_log import AuditLog
import test_preparation_description_reviews as fixtures


class DescriptionReviewConcurrencyTests(unittest.TestCase):
    def setUp(self):
        self.helper = fixtures.DescriptionReviewTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture = self.helper.fixture
        if self.fixture.engine.dialect.name == 'sqlite':
            path = self.fixture.root / 'description-review-independent-connections.sqlite'
            engine = create_engine('sqlite:///' + path.as_posix(),
                                   connect_args={'check_same_thread': False, 'timeout': 10})
            with self.fixture.engine.connect() as source, engine.connect() as target:
                source.connection.driver_connection.backup(target.connection.driver_connection)
            self.addCleanup(engine.dispose)
            self.fixture.engine = engine
            self.fixture.sessions = sessionmaker(bind=engine)
            self.enterContext(patch.object(packages, 'SessionLocal', self.fixture.sessions))
        self.record_id = self.helper.record_id
        self.payload = deepcopy(self.helper.payload)

    def race(self, *, same_request=False, rollback_first=False):
        first_paused, second_attempt, release = threading.Event(), threading.Event(), threading.Event()
        sqlite_begin_returned, injected_audit_failure = threading.Event(), threading.Event()
        backend_pids = {}
        connections, results, conflicts, errors = {}, {}, {}, {}
        real = reviews.links.preview_description_link_in_session
        def preview(*args, **kwargs):
            if threading.current_thread().name == 'review-A':
                first_paused.set()
                if not release.wait(10):
                    raise RuntimeError('test coordinator did not release writer')
            return real(*args, **kwargs)
        def sql(connection, _cursor, statement, _parameters, _context, _many):
            name = threading.current_thread().name
            if name not in {'review-A', 'review-B'}:
                return
            connections.setdefault(name, set()).add(id(connection.connection.driver_connection))
            driver = connection.connection.driver_connection
            if self.fixture.engine.dialect.name == 'postgresql':
                backend_pids[name] = driver.get_backend_pid() if hasattr(driver, 'get_backend_pid') else driver.info.backend_pid
            begin = statement.strip().upper() == 'BEGIN IMMEDIATE'
            lock = 'FOR UPDATE' in statement.upper() and 'order_drafts' in statement
            if name == 'review-B' and first_paused.is_set() and (begin or lock):
                second_attempt.set()
            if rollback_first and name == 'review-A' and statement.lstrip().upper().startswith('INSERT INTO AUDIT_LOG'):
                injected_audit_failure.set()
                raise RuntimeError('synthetic first writer audit failure')
        def after_sql(_connection, _cursor, statement, _parameters, _context, _many):
            if threading.current_thread().name == 'review-B' and statement.strip().upper() == 'BEGIN IMMEDIATE':
                sqlite_begin_returned.set()
        def run(name, payload):
            try:
                results[name] = reviews.record_description_review(1, 1, self.record_id, payload)
            except packages.DeclarationAttachmentConflictError as exc:
                conflicts[name] = str(exc)
            except Exception as exc:
                errors[name] = exc
        second = deepcopy(self.payload)
        if not same_request:
            second['request_id'] = str(uuid4())
        threads = [threading.Thread(name='review-A', target=run, args=('A', self.payload)),
                   threading.Thread(name='review-B', target=run, args=('B', second))]
        event.listen(self.fixture.engine, 'before_cursor_execute', sql)
        event.listen(self.fixture.engine, 'after_cursor_execute', after_sql)
        try:
            with patch.object(reviews.links, 'preview_description_link_in_session', side_effect=preview):
                threads[0].start()
                try:
                    self.assertTrue(first_paused.wait(10), 'first writer never held its lock')
                    threads[1].start()
                    self.assertTrue(second_attempt.wait(10), 'second connection did not contend')
                    self.assertNotIn('B', results)
                    if self.fixture.engine.dialect.name == 'postgresql':
                        deadline = time.monotonic() + 5
                        observed_block = False
                        with self.fixture.engine.connect() as observer:
                            while time.monotonic() < deadline:
                                blockers = observer.execute(text('SELECT pg_blocking_pids(:pid)'),
                                    {'pid': backend_pids['review-B']}).scalar_one()
                                if backend_pids['review-A'] in blockers:
                                    observed_block = True
                                    break
                                release.wait(.02)
                        self.assertTrue(observed_block, 'database did not report A blocking B')
                    else:
                        self.assertFalse(sqlite_begin_returned.wait(.15), 'BEGIN IMMEDIATE returned while A held write lock')
                finally:
                    release.set()
                    for thread in threads:
                        if thread.ident is not None:
                            thread.join(25)
                self.assertFalse(any(t.is_alive() for t in threads))
        finally:
            release.set()
            event.remove(self.fixture.engine, 'before_cursor_execute', sql)
            event.remove(self.fixture.engine, 'after_cursor_execute', after_sql)
        self.assertTrue(connections['review-A'].isdisjoint(connections['review-B']), 'same DBAPI connection reused')
        with self.fixture.sessions() as db:
            audit = list(db.scalars(select(AuditLog).where(AuditLog.event_type == 'preparation_description_review_recorded')))
            datasets = db.execute(text('SELECT COUNT(*) FROM record_datasets')).scalar_one()
        self.assertEqual(len(audit), 1)
        self.assertEqual(datasets, 2)
        ledger = reviews.inspect_description_reviews(1, 1)
        self.assertEqual(ledger['revision'], 1)
        self.assertEqual(len(ledger['entries']), 1)
        if rollback_first:
            self.assertEqual(set(errors), {'A'})
            self.assertIsInstance(errors['A'], RuntimeError)
            self.assertEqual(str(errors['A']), 'synthetic first writer audit failure')
            self.assertTrue(injected_audit_failure.is_set())
            self.assertEqual(set(results), {'B'})
            self.assertEqual(conflicts, {})
            self.assertEqual(ledger['entries'][0]['request']['request_id'], second['request_id'])
        elif same_request:
            self.assertEqual(errors, {})
            self.assertEqual(conflicts, {})
            self.assertEqual(set(results), {'A', 'B'})
            self.assertTrue(results['A']['changed'])
            self.assertTrue(results['B']['replayed'])
            self.assertEqual(results['A']['entries'], results['B']['entries'])
        else:
            self.assertEqual(errors, {})
            self.assertEqual(set(results), {'A'})
            self.assertEqual(conflicts, {'B': 'description_review_revision_changed'})

    def test_different_requests_serialize_without_lost_update(self):
        self.race()

    def test_same_request_contends_then_replays_one_receipt(self):
        self.race(same_request=True)

    def test_failed_audit_rolls_back_and_waiting_writer_can_commit(self):
        self.race(rollback_first=True)
