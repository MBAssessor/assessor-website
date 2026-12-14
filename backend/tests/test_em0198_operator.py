"""Operator package boundary tests; no database connections."""
import importlib.util
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('em0198_operator', ROOT / 'tools/ops/em0198_operator.py')
operator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(operator)
REQUIRED = ['tools/ops/em0198_operator.py', 'backend/app/db/migrations/controlled_0198.py',
    'backend/app/db/migrations/guard_0198.py',
    'backend/app/db/migrations/postgresql/0198_em_journal_message_reading.sql',
    'backend/app/db/migrations/postgresql/0198_em_journal_message_reading__rollback.sql']


class OperatorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.manifest = self.root / 'manifest.json'
        self.rows = []
        for name in REQUIRED:
            p = self.root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes((ROOT / name).read_bytes())
            self.rows.append({'path': name, 'sha256': hashlib.sha256(p.read_bytes()).hexdigest()})
        self.save()

    def save(self):
        self.manifest.write_text(json.dumps({'format': 'em_operator_source_v1', 'files': self.rows}))

    def test_exact_manifest_verified(self):
        self.assertEqual(len(operator.verify_package(self.root, self.manifest)['files']), 5)

    def test_modified_source_blocks(self):
        (self.root / REQUIRED[0]).write_text('# changed')
        with self.assertRaisesRegex(ValueError, 'HASH'):
            operator.verify_package(self.root, self.manifest)

    def test_parent_path_blocks(self):
        self.rows[0]['path'] = '../outside'
        self.save()
        with self.assertRaisesRegex(ValueError, 'PATH'):
            operator.verify_package(self.root, self.manifest)

    def test_duplicate_path_blocks(self):
        self.rows.append(self.rows[0])
        self.save()
        with self.assertRaisesRegex(ValueError, 'PATH'):
            operator.verify_package(self.root, self.manifest)

    def test_missing_operator_dependency_blocks(self):
        self.rows.pop()
        self.save()
        with self.assertRaisesRegex(ValueError, 'INCOMPLETE'):
            operator.verify_package(self.root, self.manifest)

    def test_verify_only_does_not_import_db_or_read_connection(self):
        import argparse
        with patch.object(operator, 'ROOT', self.root), patch.dict(operator.os.environ, {}, clear=True):
            result = operator.run(argparse.Namespace(manifest=str(self.manifest), action='verify-package'))
        self.assertEqual(result, {'status': 'SOURCE_VERIFIED', 'execution_authorized': False})

    def test_loader_ignores_app_init_and_pyc(self):
        app = self.root / 'backend/app'
        (app / '__init__.py').write_text("raise AssertionError('must never run')")
        cache = app / 'db/migrations/__pycache__'
        cache.mkdir()
        (cache / 'controlled_0198.cpython-312.pyc').write_bytes(b'UNTRUSTED')
        manifest = operator.verify_package(self.root, self.manifest)
        with patch.object(operator, 'ROOT', self.root):
            loaded = operator.controller(manifest)
        self.assertTrue(callable(loaded.execute))

    def test_manifest_digest_uses_verified_bytes(self):
        original = self.manifest.read_bytes()
        manifest = operator.verify_package(self.root, self.manifest)
        self.manifest.write_text('{}')
        self.assertEqual(manifest['_manifest_sha256'], hashlib.sha256(original).hexdigest())

    def test_unknown_cli_verdict_is_not_success(self):
        import io
        with patch.object(operator, 'run', return_value={'verdict': 'UNKNOWN', 'operation': 'synthetic', 'automatic_retry': False}), patch('sys.stdout', new=io.StringIO()):
            result = operator.main(['--manifest', str(self.manifest), '--target', 'unused', '--action', 'reconcile', '--journal', str(self.root), '--operation', 'synthetic'])
        self.assertNotEqual(result, 0)

    def test_other_journal_rejected_before_db_connection(self):
        import argparse
        target = self.root / 'target.json'
        target.write_text(json.dumps({'target': {'database': 'synthetic', 'database_oid': 1,
            'schema': 'synthetic', 'pg_version_num': 130023}, 'system_identifier': '1',
            'schema_oid': 2, 'role': 'synthetic', 'journal': str(self.root / 'journalA')}))
        args = argparse.Namespace(manifest=str(self.manifest), action='apply', target=str(target),
            connection_env='EM0198_TEST_CONNECTION', journal=str(self.root / 'journalB'),
            operation='11111111-1111-4111-8111-111111111111', execute=True, gate='unused')
        with patch.object(operator, 'ROOT', self.root), patch.dict(operator.os.environ, {'EM0198_TEST_CONNECTION': 'not-a-real-connection'}), patch('sqlalchemy.create_engine', side_effect=AssertionError('must not connect')):
            with self.assertRaisesRegex(ValueError, 'JOURNAL_MISMATCH'):
                operator.run(args)

    def test_expired_gate_rejected_before_db_connection(self):
        import argparse
        target = self.root / 'target.json'
        journal = str(self.root / 'journal')
        bound = {'target': {'database': 'synthetic', 'database_oid': 1, 'schema': 'synthetic',
            'pg_version_num': 130023}, 'system_identifier': '1', 'schema_oid': 2, 'role': 'synthetic'}
        target.write_text(json.dumps({**bound, 'journal': journal}))
        evidence = self.root / 'synthetic-evidence.json'
        evidence.write_text('{"scope":"synthetic"}')
        item = {'path': str(evidence), 'sha256': hashlib.sha256(evidence.read_bytes()).hexdigest()}
        gate = self.root / 'gate.json'
        operation = '11111111-1111-4111-8111-111111111111'
        gate.write_text(json.dumps({'target': bound, 'journal': journal,
            'source_manifest_sha256': hashlib.sha256(self.manifest.read_bytes()).hexdigest(),
            'accepted_action': 'apply', 'operation': operation,
            'valid_from': '2020-01-01T00:00:00+00:00', 'valid_until': '2020-01-02T00:00:00+00:00',
            **{k: item for k in ['backup_restore_evidence', 'exclusive_ddl_window_evidence', 'operator_acl_evidence']}}))
        args = argparse.Namespace(manifest=str(self.manifest), action='apply', target=str(target),
            connection_env='EM0198_TEST_CONNECTION', journal=journal, operation=operation,
            execute=True, gate=str(gate))
        with patch.object(operator, 'ROOT', self.root), patch.dict(operator.os.environ, {'EM0198_TEST_CONNECTION': 'not-a-real-connection'}), patch('sqlalchemy.create_engine', side_effect=AssertionError('must not connect')):
            with self.assertRaisesRegex(ValueError, 'WINDOW_NOT_ACTIVE'):
                operator.run(args)
