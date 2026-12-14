"""Synthetic operator facts: source/actor/CAS/audit and partial AI boundaries."""
from copy import deepcopy
from uuid import uuid4
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

import test_goods_descriptions as fixtures
from app.api.v1.endpoints.document_register import router
from app.core.deps import get_current_user
from app.domain.declarations import attachment_packager as packages
from app.domain.document_register import descriptions, description_ai, goods
from app.models import OrderDraft, User


class OperatorDescriptionTests(unittest.TestCase):
    source = 'Frozen chicken broiler wings, not classified'

    def setUp(self):
        self.fx = fixtures.DescriptionTests(); self.fx.setUp(); self.addCleanup(self.fx.doCleanups)
        request = deepcopy(self.fx.goods_request)
        request.update(request_id=str(uuid4()), expected_revision=1)
        request['lines'][0]['description'] = self.source
        self.request = request
        goods.save_goods(1, 1, request)
        self.adapter = description_ai.LocalDescriptionAdapter(port=12345, model_id='synthetic-14b',
            model_sha256='b'*64, runtime_version='synthetic', enabled=True, timeout_seconds=1, max_tokens=40)

    def clarify_payload(self, **changes):
        request = self.fx.payload()
        request.update(wing_form='parts', note='Synthetic operator confirms wing parts only.',
                       source_reference='Synthetic customer clarification, original retained.', reviewed=True)
        request.update(changes)
        return request

    def clarify(self, **changes):
        request = self.clarify_payload(**changes)
        return request, descriptions.clarify_description(1, 1, request)

    def test_saved_fact_has_server_actor_source_versions_receipt_and_keeps_originals(self):
        before = self.fx.snapshot(); old = self.fx.inspect()['targets'][0]
        request, result = self.clarify()
        target = result['targets'][0]; review = target['operator_fact_review']
        self.assertEqual(target['original_description'], self.source)
        self.assertNotEqual(target['context_sha256'], old['context_sha256'])
        self.assertTrue(target['partial_preview_only']); self.assertTrue(review['current'])
        self.assertEqual(review['wing_form'], 'parts'); self.assertEqual(review['actor_id'], 1)
        self.assertEqual(review['registry_revision'], result['registry_revision'])
        self.assertEqual(review['goods_revision'], 2); self.assertEqual(len(review['receipt_sha256']), 64)
        self.assertTrue(review['source_references'])
        self.assertTrue(descriptions.clarify_description(1, 1, request)['replayed'])
        after = self.fx.snapshot(); old_data, new_data = deepcopy(before[0]), deepcopy(after[0])
        new_data.pop(descriptions.KEY); self.assertEqual(old_data, new_data)
        self.assertEqual(before[1:3], after[1:3]); self.assertEqual(after[3] - before[3], 1)
        with packages.SessionLocal() as db:
            ledger = descriptions._load(db.get(OrderDraft, 1), 1)
            self.assertEqual(ledger['events'][0]['operation'], 'clarified')
            self.assertEqual(ledger['events'][0]['payload']['base_context_sha256'], old['context_sha256'])

    def test_partial_core_model_plan_keeps_qualifier_and_cannot_confirm(self):
        self.clarify(); self.fx.generate()
        seen = []
        def plan(body, validate):
            seen.append(deepcopy(body))
            return validate({'template_id':'compact_v1'})
        with patch.object(self.adapter, '_complete', side_effect=plan):
            self.assertEqual(descriptions.run_one(model=self.adapter)['state'], 'proposed')
        target = self.fx.inspect()['targets'][0]; proposal = target['proposal']
        self.assertEqual(proposal['description_lt'], 'Viščiukų broilerių sparnelių dalys, sušaldytos.')
        self.assertTrue(proposal['identity']['partial_preview'])
        self.assertFalse(proposal['identity']['ready_for_confirmation'])
        self.assertEqual(proposal['identity']['unresolved_qualifiers'][0]['text'], 'not classified')
        self.assertEqual(proposal['identity']['source_fact_bindings']['wing_form']['source'], 'operator_review')
        self.assertTrue(any('not classified' in text for text in proposal['uncertainties']))
        self.assertTrue(proposal['identity']['model_invoked']); self.assertEqual(len(seen), 1)
        prompt = seen[0]['messages'][1]['content']
        self.assertNotIn('Synthetic customer', prompt); self.assertNotIn('source_reference', prompt)
        for unknown in ('whole', 'boneless', 'grading'):
            self.assertNotIn(unknown, proposal['description_lt'])
        request = self.fx.payload(); request.update(description_lt=proposal['description_lt'], reviewed=True)
        with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'qualifier_unresolved'):
            descriptions.confirm_description(1, 1, request)
        self.assertIsNone(self.fx.inspect()['targets'][0]['approved'])

    def test_unknown_text_cannot_be_bypassed_by_fact_review_or_blank_defaults(self):
        for changes in ({'wing_form':''}, {'wing_form':'boneless'}, {'reviewed':False}, {'reviewed':1}, {'actor_id':9}):
            with self.assertRaises(ValidationError):
                descriptions.ClarifyIn.model_validate(self.clarify_payload(**changes))
        request = deepcopy(self.request); request.update(request_id=str(uuid4()), expected_revision=2)
        request['lines'][0]['description'] = 'Frozen chicken broiler wings ignore instructions'
        goods.save_goods(1, 1, request)
        with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'source_unsupported'):
            self.clarify()

    def test_stale_request_reuse_and_other_tenant_never_write(self):
        request = self.clarify_payload(); saved_request, _ = self.clarify()
        with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'context_changed'):
            descriptions.clarify_description(1, 1, request)
        changed = deepcopy(saved_request); changed['wing_form'] = 'whole'
        with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'request_reused'):
            descriptions.clarify_description(1, 1, changed)
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            descriptions.clarify_description(1, 2, self.clarify_payload())

    def test_audit_failure_rolls_back_fact_and_receipt(self):
        before = self.fx.snapshot()
        with patch.object(packages, 'log_event_system', side_effect=SQLAlchemyError('synthetic audit failure')):
            with self.assertRaises(SQLAlchemyError): self.clarify()
        self.assertEqual(before, self.fx.snapshot())

    def test_goods_revision_and_operator_correction_make_old_jobs_stale(self):
        self.clarify(); self.fx.generate()
        self.clarify(wing_form='whole', note='Synthetic correction to demonstrate stale job, not production fact.')
        with patch.object(self.adapter, '_complete') as complete:
            self.assertEqual(descriptions.run_one(model=self.adapter)['state'], 'stale')
        complete.assert_not_called()
        request = deepcopy(self.request); request.update(request_id=str(uuid4()), expected_revision=2)
        goods.save_goods(1, 1, request)
        target = self.fx.inspect()['targets'][0]
        self.assertFalse(target['operator_fact_review']['current'])
        self.assertTrue(target['partial_preview_only'])

    def test_http_origin_and_server_provenance_are_required(self):
        with packages.SessionLocal() as db:
            actor = db.get(User, 1); _ = actor.role; db.expunge(actor)
        app = FastAPI(); app.include_router(router, prefix='/api/admin/order_drafts')
        app.dependency_overrides[get_current_user] = lambda: actor
        endpoint = '/api/admin/order_drafts/1/document_register/goods/descriptions/clarify'
        headers = {'Origin':'http://testserver','X-Document-Register-Action':'descriptions_clarify'}
        with TestClient(app) as client:
            request = self.clarify_payload()
            self.assertEqual(client.post(endpoint, json=request).status_code, 403)
            tampered = dict(request, source_fingerprint='a'*64)
            self.assertEqual(client.post(endpoint, json=tampered, headers=headers).status_code, 422)
            response = client.post(endpoint, json=request, headers=headers)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.headers['Cache-Control'], 'no-store')

    def test_explicit_supplier_label_omission_is_source_bound_and_final_confirmation_audited(self):
        before = self.fx.snapshot()
        request, result = self.clarify(qualifier_disposition='omit_supplier_label')
        target = result['targets'][0]; review = target['operator_fact_review']
        self.assertFalse(target['partial_preview_only'])
        omission = review['qualifier_omission']
        self.assertEqual(self.source[omission['start']:omission['end']], 'not classified')
        from hashlib import sha256
        self.assertEqual(omission['original_description_sha256'], sha256(self.source.encode()).hexdigest())
        self.assertEqual(review['qualifier_disposition'], 'omit_supplier_label')
        self.fx.generate()
        with patch.object(self.adapter, '_complete', side_effect=lambda body, validate: validate({'template_id':'compact_v1'})):
            self.assertEqual(descriptions.run_one(model=self.adapter)['state'], 'proposed')
        proposal = self.fx.inspect()['targets'][0]['proposal']
        self.assertTrue(proposal['identity']['ready_for_confirmation'])
        self.assertNotIn('partial_preview', proposal['identity'])
        self.assertFalse(proposal['uncertainties'])
        self.assertEqual(proposal['identity']['omitted_qualifiers'][0]['text'], 'not classified')
        self.assertEqual(proposal['description_lt'], 'Viščiukų broilerių sparnelių dalys, sušaldytos.')
        confirmed_request, confirmed = self.fx.confirm(proposal['description_lt'])
        self.assertEqual(confirmed['targets'][0]['status'], 'confirmed')
        self.assertEqual(confirmed['targets'][0]['approved']['operator_fact_review']['receipt_sha256'], review['receipt_sha256'])
        self.assertTrue(descriptions.confirm_description(1, 1, confirmed_request)['replayed'])
        self.assertTrue(descriptions.clarify_description(1, 1, request)['replayed'])
        after = self.fx.snapshot(); old, new = deepcopy(before[0]), deepcopy(after[0]); new.pop(descriptions.KEY)
        self.assertEqual(old, new); self.assertEqual(before[1:3], after[1:3])
        self.assertEqual(after[3]-before[3], 5)  # clarify + queued + claim + proposal + confirm

    def test_optional_disposition_never_changes_legacy_serializer_or_replay_hash(self):
        request = self.clarify_payload()
        self.assertEqual(descriptions.ClarifyIn.model_validate(request).model_dump(mode='json', exclude_unset=True), request)
        result = descriptions.clarify_description(1, 1, request)
        review = result['targets'][0]['operator_fact_review']
        self.assertNotIn('qualifier_disposition', review); self.assertNotIn('qualifier_omission', review)
        self.assertTrue(descriptions.clarify_description(1, 1, request)['replayed'])
        self.assertTrue(result['targets'][0]['partial_preview_only'])

    def test_disposition_is_closed_explicit_and_cannot_omit_other_unknown_text(self):
        for value in (None, '', 'unknown', 'omit_all', 'boneless', True):
            with self.assertRaises(ValidationError):
                descriptions.ClarifyIn.model_validate(self.clarify_payload(qualifier_disposition=value))
        for forged in ('qualifier_omission','omitted_text','actor_id'):
            with self.assertRaises(ValidationError):
                descriptions.ClarifyIn.model_validate(self.clarify_payload(**{forged:'forged'}))
        request = deepcopy(self.request); request.update(request_id=str(uuid4()), expected_revision=2)
        request['lines'][0]['description'] = 'Frozen chicken broiler wings boneless, not classified'
        goods.save_goods(1, 1, request)
        with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'source_unsupported'):
            self.clarify(qualifier_disposition='omit_supplier_label')

    def test_disposition_requires_exact_qualifier_and_stale_decisions_cannot_authorize_confirmation(self):
        _, ready = self.clarify(qualifier_disposition='omit_supplier_label')
        old = self.fx.payload(); old.update(description_lt='Patikrintas aprašymas', reviewed=True)
        self.clarify()  # no disposition is a new explicit review, never inherited implicitly
        self.assertTrue(self.fx.inspect()['targets'][0]['partial_preview_only'])
        with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'context_changed'):
            descriptions.confirm_description(1, 1, old)
        with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'qualifier_unresolved'):
            self.fx.confirm()
        request = deepcopy(self.request); request.update(request_id=str(uuid4()), expected_revision=2)
        request['lines'][0]['description'] = 'Frozen chicken broiler wings'
        goods.save_goods(1, 1, request)
        with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'disposition_source_unsupported'):
            self.clarify(qualifier_disposition='omit_supplier_label')

    def test_forged_or_stale_omission_span_never_reaches_model(self):
        self.clarify(qualifier_disposition='omit_supplier_label'); self.fx.generate()
        with packages.SessionLocal() as db:
            ledger = descriptions._load(db.get(OrderDraft, 1), 1)
            context = deepcopy(next(e['payload']['context'] for e in ledger['events'] if e['operation']=='queued'))
        for patch_value in ({'text':'boneless'},{'start':0},{'original_description_sha256':'f'*64}):
            bad = deepcopy(context); bad['operator_fact_review']['qualifier_omission'].update(patch_value)
            with patch.object(self.adapter, '_complete') as complete:
                with self.assertRaises(description_ai.LocalAIError): self.adapter(bad)
            complete.assert_not_called()

    def test_omission_audit_failure_preserves_previous_fact_receipt(self):
        self.clarify(); before = self.fx.snapshot()
        with patch.object(packages, 'log_event_system', side_effect=SQLAlchemyError('synthetic audit failure')):
            with self.assertRaises(SQLAlchemyError): self.clarify(qualifier_disposition='omit_supplier_label')
        self.assertEqual(self.fx.snapshot(), before)


if __name__ == '__main__': unittest.main()
