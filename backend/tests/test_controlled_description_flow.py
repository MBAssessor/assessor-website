"""Private PG13-capable flow: controlled proposal is never a human decision."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

import test_goods_descriptions as fixtures
from app.domain.document_register import goods,descriptions,description_ai


class ControlledFlowTests(TestCase):
    def setUp(self):
        self.fx=fixtures.DescriptionTests();self.fx.setUp();self.addCleanup(self.fx.doCleanups)
        request=deepcopy(self.fx.goods_request)
        request.update(request_id=str(uuid4()),expected_revision=1)
        request['lines'][0]['description']='700500 Chicken MDM fat 18.40% 1x12kg frozen'
        self.saved=goods.save_goods(1,1,request)
        self.adapter=description_ai.LocalDescriptionAdapter(port=12345,model_id='synthetic-plan-only',
            model_sha256='b'*64,runtime_version='test',enabled=True,timeout_seconds=1,max_tokens=40)

    def plan(self,body,validate):
        return validate({'template_id':'compact_v1'})

    def test_controlled_proposal_needs_human_and_never_changes_goods_or_originals(self):
        before=self.fx.snapshot();lines=goods.inspect_goods(1,1)['lines']
        self.fx.generate()
        with patch.object(self.adapter,'_complete',side_effect=self.plan):
            self.assertEqual(descriptions.run_one(model=self.adapter)['state'],'proposed')
        target=self.fx.inspect()['targets'][0]
        self.assertEqual(target['status'],'needs_review');self.assertIsNone(target['approved'])
        self.assertEqual(target['proposal']['identity']['wording_mode'],'controlled')
        text=target['proposal']['description_lt']
        self.assertIn('18,40',text);self.assertIn('1 x 12 kg',text);self.assertIn('Mechaniškai atskirta vištienos mėsa',text)
        self.fx.confirm(text)
        self.assertEqual(self.fx.inspect()['targets'][0]['approved']['description_lt'],text)
        self.assertEqual(goods.inspect_goods(1,1)['lines'],lines)
        after=self.fx.snapshot();self.assertEqual(before[1:3],after[1:3])

    def test_unknown_source_is_saved_only_as_review_reason_not_partial_description(self):
        request=deepcopy(self.fx.goods_request);request.update(request_id=str(uuid4()),expected_revision=2)
        request['lines'][0]['description']='Chicken organic unknown material'
        goods.save_goods(1,1,request);self.fx.generate()
        with patch.object(self.adapter,'_complete') as complete:
            self.assertEqual(descriptions.run_one(model=self.adapter)['state'],'proposed')
            complete.assert_not_called()
        target=self.fx.inspect()['targets'][0]
        self.assertEqual(target['proposal']['description_lt'],'')
        self.assertTrue(target['proposal']['uncertainties']);self.assertIsNone(target['approved'])

    def test_model_cannot_smuggle_free_text_or_approval_into_ledger(self):
        self.fx.generate()
        with patch.object(self.adapter,'_complete',side_effect=lambda body,validate:
                validate({'template_id':'compact_v1','description_lt':'Kiauliena','approved':True})):
            self.assertEqual(descriptions.run_one(model=self.adapter)['state'],'failed')
        target=self.fx.inspect()['targets'][0]
        self.assertIsNone(target['proposal']);self.assertIsNone(target['approved'])
