import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import HTTPException

from app.services import record_attachments


class _Result:
    def __init__(self, rows=(), *, rowcount=-1, scalar=None):
        self.rows = list(rows)
        self.rowcount = rowcount
        self.scalar = scalar

    def mappings(self):
        return self

    def first(self):
        return self.rows[0] if self.rows else None

    def all(self):
        return self.rows

    def scalar_one(self):
        return self.scalar


class _AttachmentDb:
    def __init__(self, *, client_id=2, detached=False):
        self.record = {'id': 9, 'client_id': client_id, 'record_type': 'EX', 'status': 'draft',
                       'is_archived': False, 'mrn': None}
        self.dataset = {'status': 'draft', 'dataset_json': {'metadata': {
            'customs_form_id': 'ex-ie515-3.10', 'declaration_template': {}}}}
        self.attachment = {'record_id': 9, 'document_id': 17, 'document_type_code': 'N380',
                           'description': 'invoice', 'is_detached': detached, 'version': 3,
                           'client_id': client_id, 'filename_original': 'invoice.pdf',
                           'mime': 'application/pdf', 'size_bytes': 12, 'sha256': '0' * 64,
                           'storage_key': f'uploads/record-attachments/{client_id}/9/file.pdf',
                           'updated_at': None, 'uploaded_at': None}
        self.statements = []

    def get_bind(self):
        return SimpleNamespace(dialect=SimpleNamespace(name='sqlite'))

    def get(self, model, identity):
        return object() if identity == self.record['client_id'] else None

    def execute(self, statement, params=None):
        sql = ' '.join(str(statement).split())
        params = dict(params or {})
        self.statements.append((sql, params))
        if sql.startswith('SELECT id,client_id,record_type,status,is_archived,mrn FROM records'):
            return _Result([self.record] if params.get('rid') == self.record['id'] else [])
        if sql.startswith('SELECT status,dataset_json FROM record_datasets'):
            return _Result([self.dataset])
        if sql.startswith('UPDATE records SET id=id'):
            return _Result(rowcount=int(params.get('cid') == self.record['client_id']))
        if sql.startswith('SELECT a.*,d.client_id'):
            return _Result([self.attachment] if params.get('did') == self.attachment['document_id'] else [])
        if sql.startswith('SELECT a.document_id'):
            return _Result([self.attachment] if self.attachment else [])
        if sql.startswith('INSERT INTO documents'):
            return _Result(rowcount=1)
        if sql == 'SELECT last_insert_rowid()':
            return _Result(scalar=17)
        if sql.startswith('INSERT INTO record_file_attachments'):
            allowed = self._tenant_bound(sql, params)
            if allowed:
                if self.attachment is None:
                    self.attachment = {
                        'record_id': params['rid'], 'document_id': params['did'],
                        'document_type_code': params['code'], 'description': params['description'],
                        'is_detached': False, 'version': 1, 'client_id': params['cid'],
                        'filename_original': 'invoice.pdf', 'mime': 'application/pdf',
                        'size_bytes': 11, 'sha256': '0' * 64, 'updated_at': None,
                        'uploaded_at': None,
                    }
                else:
                    self.attachment.update(document_id=params['did'], document_type_code=params['code'],
                                           description=params['description'], is_detached=False, version=1)
            return _Result(rowcount=int(allowed))
        if sql.startswith('INSERT INTO record_documents'):
            return _Result(rowcount=int(self._tenant_bound(sql, params)))
        if sql.startswith('DELETE FROM record_documents'):
            return _Result(rowcount=int(self._tenant_bound(sql, params)))
        if sql.startswith('UPDATE record_file_attachments'):
            allowed = self._tenant_bound(sql, params)
            if allowed:
                if 'description' in params:
                    self.attachment.update(document_type_code=params['code'], description=params['description'])
                if 'detached' in params:
                    self.attachment['is_detached'] = params['detached']
                self.attachment['version'] += 1
            return _Result(rowcount=int(allowed))
        raise AssertionError(f'Unexpected SQL: {sql}')

    def rollback(self):
        pass

    def _tenant_bound(self, sql, params):
        return (params.get('rid') == self.record['id']
                and params.get('cid') == self.record['client_id']
                and 'r.client_id=:cid' in sql and 'd.client_id=:cid' in sql)


def _actor(role, client_id):
    return SimpleNamespace(id=41, client_id=client_id, is_active=True,
                           email='operator@example.test', role=SimpleNamespace(name=role))


def _audit(*args):
    pass


class RecordAttachmentScopeTests(unittest.TestCase):
    def test_foreign_manager_is_hidden_before_attachment_queries(self):
        db = _AttachmentDb(client_id=2)
        with self.assertRaises(HTTPException) as caught:
            record_attachments.attachment_scope(db, _actor('manager', 1), 9)
        self.assertEqual(caught.exception.status_code, 404)
        self.assertEqual(len(db.statements), 1)

    @patch('app.core.client_resource_access.is_designated_global_mb_admin', return_value=False)
    def test_non_designated_admin_is_hidden_before_attachment_queries(self, designated):
        db = _AttachmentDb(client_id=2)
        with self.assertRaises(HTTPException) as caught:
            record_attachments.attachment_scope(db, _actor('admin', 1), 9)
        self.assertEqual(caught.exception.status_code, 404)
        self.assertEqual(len(db.statements), 1)
        designated.assert_called_once()

    @patch('app.core.client_resource_access.is_designated_global_mb_admin', return_value=True)
    def test_designated_global_admin_keeps_cross_tenant_access(self, designated):
        record, can_edit = record_attachments.attachment_scope(
            _AttachmentDb(client_id=2), _actor('admin', 1), 9)
        self.assertEqual(record['client_id'], 2)
        self.assertTrue(can_edit)
        designated.assert_called_once()

    def test_same_tenant_staff_and_client_keep_expected_access(self):
        manager_record, manager_can_edit = record_attachments.attachment_scope(
            _AttachmentDb(client_id=2), _actor('manager', 2), 9)
        client_record, client_can_edit = record_attachments.attachment_scope(
            _AttachmentDb(client_id=2), _actor('client', 2), 9)
        self.assertEqual(manager_record['id'], client_record['id'])
        self.assertTrue(manager_can_edit)
        self.assertFalse(client_can_edit)

    @patch('app.core.client_resource_access.is_designated_global_mb_admin', return_value=False)
    def test_same_tenant_admin_does_not_require_global_designation(self, designated):
        record, can_edit = record_attachments.attachment_scope(
            _AttachmentDb(client_id=2), _actor('admin', 2), 9)
        self.assertEqual(record['client_id'], 2)
        self.assertTrue(can_edit)
        designated.assert_called_once()


class RecordAttachmentMutationTests(unittest.IsolatedAsyncioTestCase):
    def assert_tenant_bound(self, statements):
        self.assertTrue(statements)
        for sql, params in statements:
            self.assertIn('r.client_id=:cid', sql)
            self.assertIn('d.client_id=:cid', sql)
            self.assertEqual(params['cid'], 2)

    def test_metadata_update_keeps_legitimate_write_tenant_bound(self):
        db = _AttachmentDb(client_id=2)
        item = record_attachments.update_attachment(
            db, _actor('manager', 2), 9, 17, version=3,
            document_type_code='N380', description='updated', audit=_audit)
        mutations = [(sql, params) for sql, params in db.statements
                     if sql.startswith('UPDATE record_file_attachments')]
        self.assert_tenant_bound(mutations)
        self.assertEqual(item['description'], 'updated')
        self.assertEqual(item['version'], 4)

    def test_detach_and_restore_keep_link_writes_tenant_bound(self):
        detached = _AttachmentDb(client_id=2)
        item = record_attachments.detach_attachment(
            detached, _actor('manager', 2), 9, 17, version=3, audit=_audit)
        detach_mutations = [(sql, params) for sql, params in detached.statements
                            if sql.startswith(('DELETE FROM record_documents',
                                               'UPDATE record_file_attachments'))]
        self.assert_tenant_bound(detach_mutations)
        self.assertTrue(item['is_detached'])

        restored = _AttachmentDb(client_id=2, detached=True)
        item = record_attachments.detach_attachment(
            restored, _actor('manager', 2), 9, 17, version=3, restore=True, audit=_audit)
        restore_mutations = [(sql, params) for sql, params in restored.statements
                             if sql.startswith(('INSERT INTO record_documents',
                                                'UPDATE record_file_attachments'))]
        self.assert_tenant_bound(restore_mutations)
        self.assertFalse(item['is_detached'])

    async def test_upload_keeps_attachment_inserts_tenant_bound(self):
        class Upload:
            filename = 'invoice.pdf'
            size = 11

            def __init__(self):
                self.pending = [b'%PDF-1.4\nOK', b'']

            async def read(self, size):
                return self.pending.pop(0)

        db = _AttachmentDb(client_id=2)
        db.attachment = None
        with tempfile.TemporaryDirectory() as root:
            item = await record_attachments.upload_attachment(
                db, _actor('manager', 2), 9, Upload(), Path(root), audit=_audit)
        inserts = [(sql, params) for sql, params in db.statements
                   if sql.startswith(('INSERT INTO record_file_attachments',
                                      'INSERT INTO record_documents'))]
        self.assert_tenant_bound(inserts)
        self.assertEqual(item['document_id'], 17)


if __name__ == '__main__':
    unittest.main()
