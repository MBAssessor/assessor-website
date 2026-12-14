"""Read-only linkage, exact-source, version and cross-client regressions."""
from copy import deepcopy
import hashlib
import json
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.domain.document_register import shipment_context as context
from app.domain.declarations import attachment_packager as packages
from app.models import OrderDraft, User, Role, DraftDocument
from app.api.v1.endpoints.document_register import router
from app.core.deps import get_current_user
from app.domain.preparation import saved_forms
import test_document_shipment_save as fixtures


class ShipmentContextTests(unittest.TestCase):
    def setUp(self):
        self.base = fixtures.ShipmentSaveTests(); self.base.setUp(); self.addCleanup(self.base.doCleanups)
        self.fx = self.base.fx
        with self.fx.sessions() as db:
            # Actual Linux save additionally persists XML status; preserve that
            # real behavior in the private fixture instead of mocking it away.
            if hasattr(fixtures.api, 'persist_for_save'):
                db.execute(text('''CREATE TABLE IF NOT EXISTS record_dataset_xml_artifacts(
                    dataset_id INTEGER PRIMARY KEY,record_id INTEGER,dataset_version INTEGER,dataset_sha256 TEXT,
                    source_snapshot_sha256 TEXT,sender_role TEXT,status TEXT,reason TEXT,document_id INTEGER,
                    xml_sha256 TEXT,xml_size_bytes INTEGER,download_filename TEXT,envelope_json JSONB,xsd_json JSONB,
                    created_by_user_id INTEGER,created_at TIMESTAMP)'''))
                db.commit()
            self.saved = self.base.save(db)

    def snapshot(self):
        with self.fx.sessions() as db:
            return (deepcopy(db.get(OrderDraft, 1).extracted_data),
                    [tuple(row) for row in db.execute(text('select * from record_datasets order by id'))],
                    db.execute(text('select count(*) from audit_log')).scalar_one())

    def mutate(self, callback):
        with self.fx.sessions() as db:
            row = db.execute(text('select id,dataset_json from record_datasets order by version_no desc limit 1')).mappings().one()
            data = json.loads(row['dataset_json']); callback(data)
            raw = json.dumps(data, ensure_ascii=False)
            db.execute(text('update record_datasets set dataset_json=:raw,dataset_sha256=:sha where id=:id'),
                       {'raw': raw, 'sha': hashlib.sha256(raw.encode()).hexdigest(), 'id': row['id']})
            db.commit()

    def test_real_saved_link_fields_exact_excerpts_and_no_write(self):
        before = self.snapshot()
        result = context.inspect_context(1, 1)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(result['changed'] or result['ready_for_submission'] or result['handoff_available'])
        self.assertEqual(result['records'][0]['goods_count'], 1)
        self.assertTrue(any(f['state'] == 'TODO' for f in result['records'][0]['fields']))
        self.assertTrue(result['excerpts'])
        with self.fx.sessions() as db:
            draft, docs, client = packages._context(db, 1, 1)
            for excerpt in result['excerpts']:
                doc = next(d for d in docs if d.id == excerpt['document_id'])
                review, _ = context.preview._source(db, draft, doc, client)
                self.assertEqual(excerpt['text'], review['text'][excerpt['start']:excerpt['end']])
                self.assertFalse(excerpt['verified_fact'])

    def test_foreign_actor_and_unlinked_record_rejected_before_original_io(self):
        with patch.object(context.preview, '_source', side_effect=AssertionError('private I/O forbidden')):
            for actor, record in [(2, None), (1, 98765)]:
                with self.subTest(actor=actor, record=record), self.assertRaises(packages.DeclarationAttachmentAccessError):
                    context.inspect_context(1, actor, record)

    def test_broken_origin_link_rejected_before_original_io(self):
        with self.fx.sessions() as db:
            draft = db.get(OrderDraft, 1); data = deepcopy(draft.extracted_data)
            data[saved_forms.LEDGER_KEY]['items'][0]['saved_declaration_sha256'] = 'f' * 64
            draft.extracted_data = data; db.commit()
        with patch.object(context.preview, '_source', side_effect=AssertionError('private I/O forbidden')):
            with self.assertRaises(packages.DeclarationAttachmentConflictError): context.inspect_context(1, 1)

    def test_dataset_sha_tampering_rejected(self):
        with self.fx.sessions() as db:
            db.execute(text("update record_datasets set dataset_sha256=:sha"), {'sha': '0' * 64}); db.commit()
        with self.assertRaises(packages.DeclarationAttachmentConflictError): context.inspect_context(1, 1)

    def test_catalog_tampering_rejected(self):
        self.mutate(lambda d: d['metadata']['preparation_source_v1'].update(catalog_sha256='f' * 64))
        with self.assertRaises(packages.DeclarationAttachmentConflictError): context.inspect_context(1, 1)

    def test_all_goods_and_optional_role_never_inferred(self):
        tree = deepcopy(self.base.proposal['declaration'])
        shipment = next(n for n in tree['children'] if n['tag'] == 'GoodsShipment')
        item = deepcopy(next(n for n in shipment['children'] if n['tag'] == 'GoodsItem'))
        shipment['children'].append(item)
        fields, count = context.declaration_gaps(tree)
        self.assertEqual(count, 2)
        self.assertTrue(any('/GoodsItem[2]/Packaging' in f['path'] for f in fields))
        exporter = next(f for f in fields if f['label'] == 'Eksportuotojas')
        self.assertEqual(exporter['state'], 'TODO')
        self.assertFalse(any(exporter['values'].values()))

    def test_latest_dataset_new_version_is_displayed_without_overwriting_origin(self):
        with self.fx.sessions() as db:
            row = db.execute(text('select * from record_datasets')).mappings().one()
            db.execute(text('insert into record_datasets(id,record_id,version_no,dataset_json,dataset_sha256,status) '
                            'values(99,:record,2,:raw,:sha,:status)'),
                       {'record': row['record_id'], 'raw': row['dataset_json'], 'sha': row['dataset_sha256'], 'status': 'draft'})
            db.commit()
        result = context.inspect_context(1, 1)
        self.assertEqual(result['records'][0]['latest_dataset_id'], 99)
        self.assertEqual(result['records'][0]['latest_version_no'], 2)

    def test_http_role_and_no_store(self):
        app = FastAPI(); app.include_router(router, prefix='/api/admin/order_drafts')
        with self.fx.sessions() as db:
            actor = db.get(User, 1); _ = actor.role; db.expunge(actor)
        app.dependency_overrides[get_current_user] = lambda: actor
        with TestClient(app) as client:
            response = client.get('/api/admin/order_drafts/1/document_register/shipment/context')
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.headers['cache-control'], 'no-store')
            self.assertEqual(client.get('/api/admin/order_drafts/1/document_register/shipment/context?record_id=9876').status_code, 403)
            actor.role = Role(name='client')
            self.assertEqual(client.get('/api/admin/order_drafts/1/document_register/shipment/context').status_code, 403)

    def test_stale_review_never_exposes_previously_confirmed_excerpts(self):
        with self.fx.sessions() as db:
            db.get(DraftDocument, 1).status = 'blocked'; db.commit()
        before = self.snapshot()
        value = context.inspect_context(1, 1)
        self.assertFalse(value['source_current']); self.assertEqual(value['excerpts'], [])
        self.assertEqual(before, self.snapshot())

    def test_evidence_changing_during_read_fails_closed(self):
        inspect_source = context.preview.inspect_register_in_session
        calls = []
        def changing(*args, **kwargs):
            value = inspect_source(*args, **kwargs); calls.append(1)
            if len(calls) == 2: value = {**value, 'source_fingerprint': 'e' * 64}
            return value
        with patch.object(context.preview, 'inspect_register_in_session', side_effect=changing):
            with self.assertRaises(packages.DeclarationAttachmentConflictError): context.inspect_context(1, 1)

    def test_jsonb_existing_records_digest_is_verified_not_replaced(self):
        value = {'metadata': {'name': 'Įmonė', 'amount': '7245.00'}}
        encoded = json.dumps(value, ensure_ascii=False, sort_keys=True)
        sha = hashlib.sha256(encoded.encode()).hexdigest()
        self.assertEqual(context._decode_dataset(value, sha), value)
        with self.assertRaises(packages.DeclarationAttachmentValidationError):
            context._decode_dataset({**value, 'tampered': True}, sha)

    def test_private_jsonb_storage_round_trip_matches_actual_server_shape(self):
        if self.fx.engine.dialect.name != 'postgresql':
            self.skipTest('Private PostgreSQL JSONB storage witness')
        with self.fx.sessions() as db:
            db.execute(text('ALTER TABLE record_datasets ALTER COLUMN dataset_json TYPE jsonb USING dataset_json::jsonb'))
            db.commit()
        before = self.snapshot()
        self.assertEqual(context.inspect_context(1, 1)['records'][0]['goods_count'], 1)
        self.assertEqual(self.snapshot(), before)


if __name__ == '__main__': unittest.main()
