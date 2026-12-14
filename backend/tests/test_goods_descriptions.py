"""Description-sidecar acceptance against the existing isolated PG13-capable fixture."""
from copy import deepcopy
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

import test_document_register_goods as fixtures
from app.domain.declarations import attachment_packager as packages
from app.domain.document_register import descriptions, goods
from app.api.v1.endpoints.document_register import router
from app.core.deps import get_current_user
from app.models import OrderDraft, User
from app.core.config import settings


class DescriptionTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(settings, 'D2_DOCUMENT_JOBS_ENABLED', True))
        self.helper = fixtures.DocumentRegisterGoodsTests(); self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.goods_request = self.helper.payload()
        self.saved = goods.save_goods(1, 1, self.goods_request)

    def inspect(self):
        return descriptions.inspect_descriptions(1, 1)

    def payload(self, target=0):
        state = self.inspect(); row = state['targets'][target]
        return {'request_id': str(uuid4()), 'target_id': row['target_id'], 'context_sha256': row['context_sha256'],
                'expected_revision': state['revision'], 'expected_registry_revision': state['registry_revision'],
                'expected_goods_revision': state['goods_revision']}

    def model(self, context):
        self.assertEqual(set(context), {'target_id', 'original_description', 'max_length', 'evidence', 'policy_version'})
        self.assertEqual(context['max_length'], 280)
        self.assertLessEqual(sum(len(e['text']) for e in context['evidence']), 4000)
        return {'description_lt': 'Bandomoji prekė', 'uncertainties': [],
                'identity': {'provider': 'synthetic', 'model': 'not-a-real-model', 'adapter': descriptions.POLICY}}

    def generate(self):
        request = self.payload(); result = descriptions.generate_description(1, 1, request)
        return request, result

    def confirm(self, value='Patikrintas lietuviškas aprašymas'):
        request = self.payload(); request.update(description_lt=value, reviewed=True)
        return request, descriptions.confirm_description(1, 1, request)

    def snapshot(self):
        return self.helper.helper.helper.snapshot()

    def test_get_is_readonly_and_legacy_ledger_unchanged(self):
        before = self.snapshot(); value = self.inspect()
        self.assertFalse(value['enabled']); self.assertTrue(value['source_current'])
        self.assertEqual(value['targets'][0]['status'], 'not_generated')
        self.assertEqual(value['targets'][0]['original_description'], 'Synthetic product')
        self.assertEqual(self.snapshot(), before)
        with packages.SessionLocal() as db:
            self.assertNotIn(descriptions.KEY, db.get(OrderDraft, 1).extracted_data)

    def test_generation_is_queued_then_proposal_requires_human_and_confirm_preserves_sources(self):
        before = self.snapshot(); _, queued = self.generate()
        self.assertEqual(queued['targets'][0]['status'], 'pending')
        self.assertIsNone(queued['targets'][0]['proposal'])
        done = descriptions.run_one(model=self.model)
        self.assertEqual(done['state'], 'proposed')
        result = self.inspect(); row = result['targets'][0]
        self.assertEqual(row['status'], 'needs_review'); self.assertIsNone(row['approved'])
        self.assertEqual(row['proposal']['description_lt'], 'Bandomoji prekė')
        request, result = self.confirm()
        self.assertEqual(result['targets'][0]['status'], 'confirmed')
        self.assertEqual(result['targets'][0]['approved']['actor_id'], 1)
        self.assertFalse(result['can_apply'] or result['ready_for_submission'])
        after = self.snapshot()
        old_data, new_data = deepcopy(before[0]), deepcopy(after[0]); new_data.pop(descriptions.KEY)
        self.assertEqual(old_data, new_data); self.assertEqual(before[1:3], after[1:3])
        self.assertEqual(after[3] - before[3], 4)
        self.assertEqual(goods.inspect_goods(1, 1)['lines'], self.saved['lines'])

    def test_uuid_replay_survives_worker_progress_and_reused_content_conflicts(self):
        request, queued = self.generate(); descriptions.run_one(model=self.model)
        replay = descriptions.generate_description(1, 1, request)
        self.assertTrue(replay['replayed']); self.assertEqual(replay['operation_receipt'], queued['operation_receipt'])
        tampered = deepcopy(request); tampered['expected_revision'] = 3
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            descriptions.generate_description(1, 1, tampered)
        confirm, saved = self.confirm()
        replay = descriptions.confirm_description(1, 1, confirm)
        self.assertEqual(saved['operation_receipt'], replay['operation_receipt'])

    def test_other_tenant_and_http_origin_and_error_headers(self):
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            descriptions.inspect_descriptions(1, 2)
        app = FastAPI(); app.include_router(router, prefix='/api/admin/order_drafts')
        with packages.SessionLocal() as db:
            actor = db.get(User, 1); _ = actor.role; db.expunge(actor)
        app.dependency_overrides[get_current_user] = lambda: actor
        with TestClient(app) as client:
            base = '/api/admin/order_drafts/1/document_register/goods/descriptions'
            request = self.payload()
            bad = client.post(base + '/generate', json=request)
            self.assertEqual(bad.status_code, 403); self.assertEqual(bad.headers['cache-control'], 'no-store')
            headers = {'Origin': 'http://testserver', 'X-Document-Register-Action': 'descriptions_generate'}
            good = client.post(base + '/generate', json=request, headers=headers)
            self.assertEqual(good.status_code, 200, good.text)
            invalid = deepcopy(request); invalid['actor_id'] = 1
            error = client.post(base + '/generate', json=invalid, headers=headers)
            self.assertEqual(error.status_code, 422); self.assertEqual(error.headers['cache-control'], 'no-store')

    def test_text_boundaries_unicode_and_review_are_server_checked(self):
        for value in ['', ' ', ' x', 'x ', 'x' * 281, 'A\u202eB', 'A\u200bB', 'a\u0301', 'A\ufffeB', 'A\U0001ffffB']:
            with self.subTest(value=repr(value)), self.assertRaises((ValueError, ValidationError)):
                descriptions.ConfirmIn.model_validate({**self.payload(), 'description_lt': value, 'reviewed': True})
        with self.assertRaisesRegex(ValueError, 'R596LT_repetition'):
            descriptions.confirm_description(1, 1, {**self.payload(), 'description_lt': 'ą' * 280, 'reviewed': True})
        request = {**self.payload(), 'description_lt': 'ąb' * 140, 'reviewed': True}
        saved = descriptions.confirm_description(1, 1, request)
        self.assertEqual(len(saved['targets'][0]['approved']['description_lt']), 280)
        with self.assertRaises(ValidationError):
            descriptions.ConfirmIn.model_validate({**self.payload(), 'description_lt': 'Prekė', 'reviewed': False})

    def test_timeout_and_unsafe_result_fail_closed_no_provider_text(self):
        self.generate()
        def failed(_):
            raise ValueError('secret OCR / credentials MUST NOT BE STORED')
        result = descriptions.run_one(model=failed)
        self.assertEqual(result['state'], 'failed')
        state = self.inspect(); self.assertEqual(state['targets'][0]['status'], 'failed')
        self.assertIsNone(state['targets'][0]['proposal'])
        with packages.SessionLocal() as db:
            self.assertNotIn('secret OCR', str(db.get(OrderDraft, 1).extracted_data[descriptions.KEY]))
        self.generate()
        malformed = lambda ctx: {'description_lt': 'Prekė', 'uncertainties': ['a\u202eb'], 'identity': {'model': 'fake'}}
        self.assertEqual(descriptions.run_one(model=malformed)['state'], 'failed')

    def test_regeneration_never_overwrites_human_approval(self):
        _, confirmed = self.confirm('Žmogaus patvirtintas tekstas')
        self.generate(); state = self.inspect()
        self.assertEqual(state['targets'][0]['status'], 'confirmed'); self.assertTrue(state['targets'][0]['generation_pending'])
        descriptions.run_one(model=self.model)
        result = self.inspect()['targets'][0]
        self.assertEqual(result['approved'], confirmed['targets'][0]['approved'])
        self.assertEqual(result['proposal']['description_lt'], 'Bandomoji prekė')

    def test_context_change_during_inference_prevents_publish_and_leaves_history(self):
        self.generate()
        def model(context):
            request = deepcopy(self.goods_request); request.update(request_id=str(uuid4()), expected_revision=1)
            request['lines'][0]['description'] = 'Changed product'
            goods.save_goods(1, 1, request)
            return self.model(context)
        self.assertEqual(descriptions.run_one(model=model)['state'], 'stale')
        row = self.inspect()['targets'][0]
        self.assertEqual(row['status'], 'stale'); self.assertIsNone(row['proposal'])

    def test_acknowledgement_or_audit_error_rolls_back_sidecar(self):
        request = self.payload(); before = self.snapshot()
        with patch.object(packages, 'log_event_system', side_effect=SQLAlchemyError('synthetic audit failed')):
            with self.assertRaises(SQLAlchemyError):
                descriptions.generate_description(1, 1, request)
        self.assertEqual(before, self.snapshot())

    def test_unknown_current_context_and_old_revision_block_confirmation(self):
        stale = self.payload(); self.generate()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            descriptions.confirm_description(1, 1, {**stale, 'description_lt': 'Prekė', 'reviewed': True})
        invalid = self.payload(); invalid['context_sha256'] = '0' * 64
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            descriptions.generate_description(1, 1, invalid)

    def test_worker_lease_expiry_is_not_automatically_retried(self):
        self.generate(); claim = descriptions._claim()
        with patch.object(descriptions, '_now', return_value=descriptions._now() + timedelta(seconds=300)):
            expired = descriptions.run_one(model=self.model)
        self.assertEqual(expired['state'], 'failed')
        self.assertFalse(descriptions.run_one(model=self.model)['worked'])

    def proposal(self, *, group=None):
        line = self.goods_request['lines'][0]
        row = {'line_id': line['line_id'], 'applied_fields': [{'field':'description','path':'unused','value':line['description']}], 'field_provenance':{}}
        if group is not None:row['group_id']=group
        return {'profile_id':'ex-ie515-3.10','register_goods':[row],
            'declaration':{'tag':'Declaration','children':[{'tag':'GoodsShipment','children':[{'tag':'GoodsItem','children':[{'tag':'descriptionOfGoods','text':line['description'],'children':[]}]}]}]}}

    def augmented(self, proposal):
        with packages.SessionLocal() as db, patch('app.services.customs_forms.inspect', return_value={'synthetic_inspection':True}):
            draft, docs, client = packages._context(db,1,1)
            return descriptions.augment_proposal(db,draft,docs,client,1,proposal)

    def test_optin_blocks_unapproved_projection_and_only_approved_text_is_used(self):
        original=self.proposal();self.assertEqual(self.augmented(deepcopy(original)),original)
        self.generate()
        with self.assertRaises(packages.DeclarationAttachmentConflictError):self.augmented(deepcopy(original))
        descriptions.run_one(model=self.model);self.confirm('Tik žmogaus patvirtintas tekstas')
        result=self.augmented(deepcopy(original))
        self.assertEqual(result['declaration']['children'][0]['children'][0]['children'][0]['text'],'Tik žmogaus patvirtintas tekstas')
        self.assertEqual(result['register_goods'][0]['applied_fields'][0]['value'],'Tik žmogaus patvirtintas tekstas')
        self.assertEqual(result['description_reviews']['bindings'][0]['actor_id'],1)
        self.assertEqual(goods.inspect_goods(1,1)['lines'][0]['description'],'Synthetic product')

    def test_group_needs_its_own_approval_not_member_approvals(self):
        request=deepcopy(self.goods_request);request.update(request_id=str(uuid4()),expected_revision=1)
        first=request['lines'][0];first.update(origin='LT',hs_code='010121',conditions={'procedure':'staff reviewed'})
        second=deepcopy(first);second['line_id']=str(uuid4());request['lines'].append(second)
        request['invoice_totals'][0]['goods_total']='0.6';request['groups']=[{'group_id':'staff-group','line_ids':[first['line_id'],second['line_id']],'reviewed_conditions':True,'reason':'Reviewed group'}]
        goods.save_goods(1,1,request)
        for index in (0,1):
            body=self.payload(index);body.update(description_lt='Patvirtinta eilutė',reviewed=True);descriptions.confirm_description(1,1,body)
        with self.assertRaises(packages.DeclarationAttachmentConflictError):self.augmented(self.proposal(group='staff-group'))
        body=self.payload(2);body.update(description_lt='Atskirai patvirtintas grupės aprašymas',reviewed=True);descriptions.confirm_description(1,1,body)
        result=self.augmented(self.proposal(group='staff-group'))
        self.assertEqual(result['declaration']['children'][0]['children'][0]['children'][0]['text'],'Atskirai patvirtintas grupės aprašymas')

    def test_disabled_worker_blocks_new_generation_but_allows_human_confirm(self):
        before=self.snapshot()
        with patch.object(settings,'D2_DOCUMENT_JOBS_ENABLED',False):
            with self.assertRaises(packages.DeclarationAttachmentConflictError):descriptions.generate_description(1,1,self.payload())
            self.assertEqual(before,self.snapshot())
            _,confirmed=self.confirm();self.assertEqual(confirmed['targets'][0]['status'],'confirmed')

    def test_lost_commit_ack_replays_without_second_write(self):
        request=self.payload();original=packages.log_event_system
        def lost(*args,**kwargs):
            original(*args,**kwargs);raise SQLAlchemyError('synthetic lost commit ack')
        with patch.object(packages,'log_event_system',side_effect=lost):
            with self.assertRaises(SQLAlchemyError):descriptions.generate_description(1,1,request)
        before=self.snapshot();result=descriptions.generate_description(1,1,request)
        self.assertTrue(result['replayed']);self.assertEqual(self.snapshot(),before)

    def test_regeneration_keeps_existing_approved_projection_identity(self):
        self.confirm('Žmogaus tekstas');first=self.augmented(self.proposal())
        self.generate();descriptions.run_one(model=self.model)
        second=self.augmented(self.proposal());self.assertEqual(first,second)

    def test_model_quotes_prioritize_invoice_and_anchor_words_with_small_budget(self):
        from types import SimpleNamespace
        original='215800 Chicken MDM fat 20.9% 1x15kg fro'
        body='HEADER and unrelated text. '*40+'215800\nChicken\nMDM fat 20.9% '+('Product facts. '*60)
        review={'source_sha256':'a'*64,'text':body,'pages':[{'page':1,'start':0,'end':len(body)}]}
        line={'line_id':'line','logical_document_id':'invoice','field_provenance':{
            str(number):{'document_id':number,'page':1} for number in range(1,7)}}
        snapshot={'goods':{'lines':[line]},'registry':{'documents':[{'logical_id':'invoice','confirmed':True,'document_id':7,'page_start':1}]}}
        target={'target_id':'line:target','line_ids':['line'],'original_description':original}
        with patch.object(descriptions.preview,'_source',return_value=(review,None)):
            result=descriptions._model_context(None,None,[SimpleNamespace(id=i) for i in range(1,8)],1,snapshot,target)
        evidence=result['evidence']
        self.assertEqual(evidence[0]['document_id'],7)
        self.assertLessEqual(len(evidence),4);self.assertLessEqual(sum(len(e['text']) for e in evidence),1400)
        expected=body[max(0,body.index('Chicken')-30):max(0,body.index('Chicken')-30)+450].strip()
        self.assertEqual(evidence[0]['text'],expected);self.assertIn('Chicken',evidence[0]['text'])
        self.assertTrue(all(len(e['text'])<=450 and e['text'] in body for e in evidence))
        self.assertEqual(result['original_description'],original)

    def test_pg13_model_runs_without_goods_row_lock(self):
        if self.helper.helper.fixture.engine.dialect.name != 'postgresql':
            self.skipTest('Requires isolated PG13 fixture')
        self.generate()
        def model(context):
            with self.helper.helper.fixture.engine.begin() as connection:
                connection.execute(text('SET LOCAL lock_timeout=500'))
                connection.execute(text('SELECT id FROM order_drafts WHERE id=1 FOR UPDATE NOWAIT'))
            return self.model(context)
        self.assertEqual(descriptions.run_one(model=model)['state'], 'proposed')


if __name__ == '__main__':
    unittest.main()
