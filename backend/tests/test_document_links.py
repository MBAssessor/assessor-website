"""Private PG-compatible operator document associations, never goods matching."""
from copy import deepcopy
from datetime import timedelta
from uuid import uuid4
from unittest.mock import patch
import unittest

from sqlalchemy import event, select

from app.domain.declarations import attachment_packager as packages
from app.domain.document_register import document_links as links, reviews
from app.domain.document_register.cross_document import reconcile_documents
from app.models import OrderDraft
from app.models.document_ingest import DocumentIngest
import test_document_register_reviews as review_fixtures


def seed_link_register(helper):
    """Reusable root API fixture: review helper already has private DB/sources."""
    helper.helper.seed_review(1, ['Packing List\nDocument No: PACK-1\nIssue date: 2026-10-25',
                                'Commercial Invoice\nInvoice No: INV-002\nIssue date: 2026-10-24'])
    payload = helper.payload()
    return reviews.record_review(1, 1, payload)


def link_payload(registry, *, revision=0, action='confirm'):
    return {'request_id': str(uuid4()), 'action': action, 'expected_revision': revision,
            'expected_registry_revision': registry['revision'],
            'expected_source_fingerprint': registry['source_fingerprint'],
            'packing_logical_id': next(d['logical_id'] for d in registry['documents'] if d['document_kind'] == 'packing_list'),
            'invoice_logical_id': next(d['logical_id'] for d in registry['documents'] if d['document_kind'] == 'invoice'),
            'reviewed': True, 'reason': 'Operator reviewed both original documents'}


class DocumentLinksTests(unittest.TestCase):
    def setUp(self):
        self.helper = review_fixtures.DocumentRegisterReviewTests()
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.fixture = self.helper.fixture
        self.registry = seed_link_register(self.helper)

    def payload(self, **kwargs):
        return link_payload(self.registry, **kwargs)

    def test_get_never_seeds_and_confirmation_retains_originals_goods_and_summary(self):
        before = self.helper.helper.snapshot()
        state = links.inspect_links(1, 1)
        self.assertEqual(state['revision'], 0)
        self.assertEqual(before, self.helper.helper.snapshot())
        saved = links.record_link(1, 1, self.payload())
        after = self.helper.helper.snapshot()
        self.assertEqual(saved['links'][0]['state'], 'current')
        self.assertFalse(saved['can_apply'] or saved['can_send'] or saved['ready_for_submission'])
        self.assertEqual({k:v for k,v in after[0].items() if k != links.KEY}, before[0])
        self.assertEqual(before[1:3], after[1:3])
        self.assertEqual(after[3], before[3] + 1)

    def test_revoke_retains_confirm_history_and_receipts(self):
        first = links.record_link(1, 1, self.payload())
        second = links.record_link(1, 1, self.payload(revision=1, action='revoke'))
        self.assertEqual(second['links'][0]['state'], 'revoked')
        self.assertEqual([row['action'] for row in second['history']], ['confirm', 'revoke'])
        self.assertEqual(second['history'][0]['receipt_sha256'], first['operation_receipt']['receipt_sha256'])
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            links.record_link(1, 1, self.payload(revision=2, action='revoke'))

    def test_exact_replay_never_writes_and_changed_uuid_intent_conflicts(self):
        payload = self.payload()
        first = links.record_link(1, 1, payload)
        links.record_link(1, 1, self.payload(revision=1, action='revoke'))
        before = self.helper.helper.snapshot()
        replay = links.record_link(1, 1, payload)
        self.assertTrue(replay['replayed'])
        self.assertEqual(replay['operation_receipt'], first['operation_receipt'])
        self.assertEqual(replay['revision'], 2)
        self.assertEqual(before, self.helper.helper.snapshot())
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            links.record_link(1, 1, dict(payload, reason='Changed reason'))

    def test_source_change_invalidates_confirm_and_replay_keeps_historical_receipt(self):
        payload = self.payload()
        saved = links.record_link(1, 1, payload)
        with self.fixture.sessions() as db:
            job = db.scalar(select(DocumentIngest))
            job.updated_at += timedelta(seconds=1)
            db.commit()
        stale = links.inspect_links(1, 1)
        self.assertEqual(stale['links'][0]['state'], 'stale')
        before = self.helper.helper.snapshot()
        replay = links.record_link(1, 1, payload)
        self.assertEqual(replay['operation_receipt'], saved['operation_receipt'])
        self.assertEqual(before, self.helper.helper.snapshot())
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            links.record_link(1, 1, dict(payload, request_id=str(uuid4()), expected_revision=1))

    def test_registry_revision_change_invalidates_association_even_same_documents(self):
        links.record_link(1, 1, self.payload())
        payload = {'request_id':str(uuid4()), 'expected_revision':self.registry['revision'],
                   'expected_source_fingerprint':self.registry['source_fingerprint'],
                   'documents':self.registry['documents'], 'reason':'Reviewed unchanged documents again', 'reviewed':True}
        reviews.record_review(1, 1, payload)
        self.assertTrue(links.inspect_links(1, 1)['source_current'])
        self.assertEqual(links.inspect_links(1, 1)['links'][0]['state'], 'stale')

    def test_cas_and_registry_revision_conflicts_write_nothing(self):
        before = self.helper.helper.snapshot()
        for payload in [dict(self.payload(), expected_revision=1),
                        dict(self.payload(), expected_registry_revision=99)]:
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                links.record_link(1, 1, payload)
            self.assertEqual(before, self.helper.helper.snapshot())

    def test_other_tenant_denied_before_sources(self):
        with patch.object(links, '_snapshot', side_effect=AssertionError('private sources')):
            for operation in [lambda: links.inspect_links(1, 2), lambda: links.record_link(1, 2, self.payload())]:
                with self.assertRaises(packages.DeclarationAttachmentAccessError):
                    operation()

    def test_audit_failure_rolls_back_ledger(self):
        before = self.helper.helper.snapshot()
        def fail_audit(connection, cursor, statement, parameters, context, executemany):
            if statement.lstrip().lower().startswith('insert into audit_log'):
                raise RuntimeError('Synthetic audit insert failure')
        event.listen(self.fixture.engine, 'before_cursor_execute', fail_audit)
        try:
            with self.assertRaisesRegex(RuntimeError, 'audit insert failure'):
                links.record_link(1, 1, self.payload())
        finally:
            event.remove(self.fixture.engine, 'before_cursor_execute', fail_audit)
        self.assertEqual(before, self.helper.helper.snapshot())

    def test_tampered_ledger_rejected_on_get_and_exact_replay(self):
        payload = self.payload()
        links.record_link(1, 1, payload)
        with self.fixture.sessions() as db:
            draft = db.get(OrderDraft, 1)
            data = deepcopy(draft.extracted_data)
            data[links.KEY]['entries'][0]['binding']['invoice_document']['document']['page_start'] = 1
            draft.extracted_data = data
            db.commit()
        for operation in [lambda: links.inspect_links(1, 1), lambda: links.record_link(1, 1, payload)]:
            with self.assertRaises(packages.DeclarationAttachmentConflictError):
                operation()

    def test_strict_dto_rejects_impersonation_types_and_unreviewed_input(self):
        for update in [{'actor_id':1}, {'recorded_at':'2026-10-29'}, {'reviewed':False},
                       {'reviewed':1}, {'expected_revision':True}, {'expected_registry_revision':0},
                       {'request_id':'invalid'}, {'expected_source_fingerprint':'A'*64}, {'reason':'  '}]:
            with self.assertRaises(ValueError):
                links.LinkIn.model_validate(dict(self.payload(), **update))


class OperatorAssociationPureTests(unittest.TestCase):
    def setup_documents(self):
        documents = [{'logical_document_id':identity, 'document_kind':kind, 'document_id':number,
                      'source_sha256':'a'*64, 'page_start':1, 'page_end':1}
                     for number, (identity,kind) in enumerate([('inv','invoice'),('pack','packing_list')],1)]
        lines = [{'line_id':identity, 'logical_document_id':document}
                 for identity,document in [('goods','inv'),('pallet','pack')]]
        operator = [{'packing_logical_id':'pack', 'invoice_logical_id':'inv', 'receipt_sha256':'b'*64}]
        return documents, lines, operator

    def test_document_association_alone_never_matches_single_goods_or_pallet_row(self):
        documents, lines, operator = self.setup_documents()
        result = reconcile_documents(scope_id='draft:1', source_fingerprint='c'*64,
                                     documents=documents, lines=lines, operator_links=operator)
        packing = next(row for row in result['document_links'] if row['logical_document_id']=='pack')
        self.assertEqual(packing['basis'], 'operator_confirmed')
        self.assertEqual(packing['operator_receipt_sha256'], 'b'*64)
        self.assertEqual(result['line_links'][0]['state'], 'unassigned')
        self.assertEqual(result['goods'][0]['source_line_ids'], ['goods'])
        self.assertEqual(result['original_documents'], documents)

    def test_explicit_contradictory_invoice_reference_remains_conflict(self):
        documents, lines, operator = self.setup_documents()
        for row, number in zip(documents, ['INV-A', 'INV-B']):
            row['references'] = [{'kind':'invoice', 'value':{'number':number,'date':'2026-10-29','issuer':'Seller'},
                'evidence':{'document_id':row['document_id'],'source_sha256':'a'*64,
                            'page':1,'start':0,'end':len(number),'raw_value':number}}]
        result = reconcile_documents(scope_id='draft:1', source_fingerprint='c'*64,
                                     documents=documents, lines=lines, operator_links=operator)
        packing = next(row for row in result['document_links'] if row['logical_document_id']=='pack')
        self.assertEqual(packing['state'], 'conflict')
        self.assertNotEqual(packing['basis'], 'operator_confirmed')
        self.assertEqual(result['line_links'][0]['state'], 'unassigned')


if __name__ == '__main__':
    unittest.main()
