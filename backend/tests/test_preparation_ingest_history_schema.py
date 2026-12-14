"""Explicit isolated schema preparation; no deletion/truncate executed."""
from pathlib import Path
import unittest
from uuid import uuid4
from sqlalchemy import text, select
from sqlalchemy.exc import DBAPIError
from app.models.document_ingest import DocumentIngest
from app.db.migrations.runner import discover_migration_files
import test_attachment_packages as fixtures


class IngestHistorySchemaTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.AttachmentPackageTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.engine = self.fixture.engine
        self.schema_dir = Path(__file__).resolve().parents[1] / 'app/db/preparation_schemas'

    def install(self, *, seed=True):
        name = 'postgresql' if self.engine.dialect.name == 'postgresql' else 'sqlite'
        sql = (self.schema_dir / f'ingest_history_{name}.sql').read_text()
        if not seed:
            sql = '\n'.join(line for line in sql.splitlines()
                            if not line.startswith('INSERT INTO preparation_ingest_history_epoch VALUES'))
        with self.engine.begin() as connection:
            if name == 'sqlite':
                connection.connection.driver_connection.executescript(sql)
            else:
                # Raw schema has PostgreSQL format('%I', ...) placeholders,
                # not DBAPI parameters. Pass no second argument to execute.
                with connection.connection.driver_connection.cursor() as cursor:
                    cursor.execute(sql)

    def add_new(self):
        self.fixture.add_document(2, b'Synthetic retained history original', 'synthetic.txt')
        with self.fixture.sessions() as db:
            return db.scalar(select(DocumentIngest.id).where(DocumentIngest.draft_document_id == 2))

    def events(self, identity):
        with self.engine.connect() as connection:
            return list(connection.execute(text('SELECT revision,epoch,operation,token FROM preparation_ingest_events '
                                                'WHERE ingest_id=:id ORDER BY revision'), {'id': identity}))

    def update(self, identity, value, *, commit=True):
        with self.engine.connect() as connection:
            connection.execute(text('UPDATE document_ingests SET work_status=:value WHERE id=:id'),
                               {'value': value, 'id': identity})
            if commit:
                connection.commit()
            else:
                connection.rollback()

    def status(self, identity):
        with self.engine.connect() as connection:
            return connection.execute(text('SELECT work_status FROM document_ingests WHERE id=:id'), {'id': identity}).scalar_one()

    def test_existing_rows_not_backfilled_new_insert_has_event(self):
        self.install()
        with self.fixture.sessions() as db:
            legacy = db.scalar(select(DocumentIngest.id))
        self.assertEqual(self.events(legacy), [])
        self.update(legacy, 'COMPLETE')
        self.assertEqual([e.operation for e in self.events(legacy)], ['UPDATE'])
        identity = self.add_new()
        new = self.events(identity)
        self.assertEqual([e.operation for e in new], ['INSERT'])
        self.assertRegex(new[0].epoch, '^[0-9a-f]{32}$')

    def test_direct_sql_change_and_restore_cannot_restore_old_revision(self):
        self.install()
        identity = self.add_new()
        initial = self.events(identity)[-1].revision
        self.update(identity, 'QUEUED')
        changed = self.events(identity)[-1].revision
        self.update(identity, 'COMPLETE')
        restored = self.events(identity)[-1].revision
        self.assertEqual(self.status(identity), 'COMPLETE')
        self.assertLess(initial, changed)
        self.assertLess(changed, restored)
        self.assertEqual([e.operation for e in self.events(identity)], ['INSERT', 'UPDATE', 'UPDATE'])

    def test_rolled_back_source_update_does_not_commit_event(self):
        self.install()
        identity = self.add_new()
        before = self.events(identity)
        self.update(identity, 'QUEUED', commit=False)
        self.assertEqual(self.status(identity), 'COMPLETE')
        self.assertEqual(self.events(identity), before)

    def test_event_or_epoch_update_is_rejected_without_changes(self):
        self.install()
        identity = self.add_new()
        before = self.events(identity)
        for sql in ('UPDATE preparation_ingest_events SET operation=operation',
                    'UPDATE preparation_ingest_history_epoch SET contract_version=contract_version'):
            with self.assertRaises(DBAPIError):
                with self.engine.begin() as connection:
                    connection.execute(text(sql))
        self.assertEqual(self.events(identity), before)

    def test_source_identity_updates_are_rejected(self):
        self.install()
        identity = self.add_new()
        before = self.events(identity)
        with self.assertRaises(DBAPIError):
            with self.engine.begin() as connection:
                connection.execute(text('UPDATE document_ingests SET token=:token WHERE id=:id'),
                                   {'token': 'b' * 32, 'id': identity})
        self.assertEqual(self.events(identity), before)

    def test_event_insert_failure_aborts_source_update(self):
        self.install()
        identity = self.add_new()
        before = self.events(identity)
        with self.engine.begin() as connection:
            if self.engine.dialect.name == 'sqlite':
                connection.exec_driver_sql("CREATE TRIGGER synthetic_event_failure BEFORE INSERT ON preparation_ingest_events "
                                           "BEGIN SELECT RAISE(ABORT,'synthetic event failure'); END")
            else:
                connection.exec_driver_sql('CREATE TRIGGER synthetic_event_failure BEFORE INSERT ON preparation_ingest_events '
                                           'FOR EACH STATEMENT EXECUTE FUNCTION preparation_ingest_history_reject()')
        with self.assertRaises(DBAPIError):
            self.update(identity, 'QUEUED')
        self.assertEqual(self.status(identity), 'COMPLETE')
        self.assertEqual(self.events(identity), before)

    def test_missing_epoch_aborts_update_without_deleting_anything(self):
        self.install(seed=False)
        with self.fixture.sessions() as db:
            identity = db.scalar(select(DocumentIngest.id))
        with self.assertRaises(DBAPIError):
            self.update(identity, 'QUEUED')
        self.assertEqual(self.status(identity), 'COMPLETE')
        self.assertEqual(self.events(identity), [])

    def test_other_sources_and_noop_updates_use_source_specific_revision(self):
        self.install()
        identity = self.add_new()
        before = self.events(identity)
        with self.fixture.sessions() as db:
            other = db.scalar(select(DocumentIngest.id).where(DocumentIngest.draft_document_id == 1))
        self.update(other, 'COMPLETE')
        self.assertEqual(self.events(identity), before)
        self.update(identity, 'COMPLETE')
        self.assertGreater(self.events(identity)[-1].revision, before[-1].revision)

    def test_candidates_are_not_automatically_discovered_migrations(self):
        self.assertEqual(discover_migration_files(self.schema_dir), [])

    def test_sqlite_occupied_insert_guards_not_just_unique_constraints(self):
        if self.engine.dialect.name != 'sqlite':
            self.skipTest('SQLite BEFORE INSERT replacement guard; no REPLACE executed')
        self.install()
        identity = self.add_new()
        before = self.events(identity)
        for table, message in [('preparation_ingest_history_epoch', 'epoch'),
                               ('preparation_ingest_events', 'event'), ('document_ingests', 'source')]:
            with self.assertRaises(DBAPIError) as error:
                with self.engine.begin() as connection:
                    connection.execute(text(f'INSERT INTO {table} SELECT * FROM {table}'))
            self.assertIn(f'ingest_history_{message}_identity_occupied', str(error.exception))
        with self.assertRaises(DBAPIError) as error:
            with self.engine.begin() as connection:
                connection.execute(text('UPDATE document_ingests SET storage_path='
                    '(SELECT storage_path FROM document_ingests WHERE draft_document_id=1) WHERE id=:id'),
                    {'id': identity})
        self.assertIn('ingest_history_source_identity_occupied', str(error.exception))
        with self.engine.connect() as connection:
            self.assertEqual(connection.execute(text('SELECT COUNT(*) FROM document_ingests')).scalar_one(), 2)
        self.assertEqual(self.events(identity), before)

    def test_pg_trigger_uses_source_schema_not_callers_search_path(self):
        if self.engine.dialect.name != 'postgresql':
            self.skipTest('PostgreSQL cross-schema trigger binding')
        self.install()
        identity = self.add_new()
        before = self.events(identity)
        decoy = 'test_preparation_decoy_' + uuid4().hex
        with self.engine.begin() as connection:
            actual = connection.execute(text('SELECT current_schema()')).scalar_one()
            quote = self.engine.dialect.identifier_preparer.quote
            connection.exec_driver_sql(f'CREATE SCHEMA {quote(decoy)}')
            connection.exec_driver_sql(f'CREATE TABLE {quote(decoy)}.preparation_ingest_history_epoch (singleton INTEGER, epoch TEXT)')
            connection.exec_driver_sql(f'CREATE TABLE {quote(decoy)}.preparation_ingest_events '
                                       '(revision BIGSERIAL, epoch TEXT, ingest_id BIGINT, token TEXT, operation TEXT)')
            connection.exec_driver_sql(f"INSERT INTO {quote(decoy)}.preparation_ingest_history_epoch VALUES (1, 'decoy')")
            connection.exec_driver_sql(f'SET LOCAL search_path TO {quote(decoy)}')
            connection.execute(text(f'UPDATE {quote(actual)}.document_ingests SET work_status=:value WHERE id=:id'),
                               {'value': 'QUEUED', 'id': identity})
            self.assertEqual(connection.execute(text('SELECT COUNT(*) FROM preparation_ingest_events')).scalar_one(), 0)
        self.assertEqual(len(self.events(identity)), len(before) + 1)
        self.assertEqual(self.events(identity)[-1].epoch, before[-1].epoch)
