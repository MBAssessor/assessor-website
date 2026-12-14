"""R637 scoped numeric uniqueness and iteration sequence; never renumber."""
import copy
import unittest
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from test_ex_conditional_validation import SPEC
from test_ex_reference_target_conditions import sample, item
from test_ex_seal_conditions import rows, leaf

SHIP='Declaration/GoodsShipment[1]'
def path(i=1, shipment=1):return f'Declaration/GoodsShipment[{shipment}]/GoodsItem[{i}]/goodsItemNumber[1]'

class TestGoodsNumbering(unittest.TestCase):
    def direct(self,t,**kwargs):
        before=copy.deepcopy(t);ii,cc,cov=validate_conditions(SPEC,t,**kwargs)
        self.assertEqual(t,before);self.assertFalse(cov['complete'])
        return [i for i in ii if i['rules']==['R637LT']],[c for c in cc if c['rules']==['R637LT']]

    def public(self,t):
        before=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,before)
        self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete'])
        return [i for i in r['issues'] if i.get('kind')=='conditional' and i['rules']==['R637LT']],[c for c in r['field_conditions'] if c['rules']==['R637LT']]

    def test_complete_sequential_unique_numeric_values(self):
        for nums in [('1',),('1','2','3')]:
            ii,cc=self.public(sample(nums));self.assertEqual(ii,[])
            self.assertEqual([c['status'] for c in cc],['constraint']*len(nums));self.assertTrue(all(c['source_pages']==[432] for c in cc))

    def test_start_gap_reversal_zero_negative_are_business_violations(self):
        for nums,indices in [(('2',),[1]),(('1','3'),[2]),(('2','1'),[1,2]),(('0','2'),[1]),(('-1','2'),[1]),(('1','20'),[2])]:
            ii,cc=self.public(sample(nums));self.assertEqual([i['path'] for i in ii],[path(n) for n in indices]);self.assertTrue(all(c['status']=='constraint' for c in cc))

    def test_known_duplicates_mark_both_witnesses_and_separate_sequence(self):
        ii,cc=self.public(sample(('1','1','3')))
        self.assertEqual([i['path'] for i in ii],[path(1),path(2),path(2)])
        self.assertEqual(sum('kartojasi' in i['message'] for i in ii),2)
        self.assertTrue(all(c['status']=='constraint' for c in cc))

    def test_integer_value_equality_preserves_original_lexical_text(self):
        t=sample((' \t+0001\r\n','0002','+3'));before=copy.deepcopy(t);self.assertEqual(self.public(t)[0],[]);self.assertEqual(t,before)
        ii,cc=self.public(sample(('1','+0001')));self.assertEqual([i['path'] for i in ii],[path(1),path(2),path(2)])

    def test_invalid_numeric_lexemes_pending_not_invented_numbers(self):
        for invalid in ['Q','1.0','1.5','100000','١','\u00a01']:
            ii,cc=self.public(sample((invalid,'2')));self.assertEqual(ii,[]);self.assertEqual([c['status'] for c in cc],['pending','pending'])

    def test_missing_blank_number_pending_and_generic_requiredness_separate(self):
        for invalid in [None,'',' \t\r\n']:
            t=sample((invalid,'2'));ii,cc=self.public(t);self.assertEqual(ii,[]);self.assertEqual([c['status'] for c in cc],['pending','pending'])
            self.assertTrue(any(i.get('kind')!='conditional' and i['path'] in [path(1),path(1).removesuffix('[1]')] for i in inspect(SPEC['id'],t)['issues']))

    def test_known_bad_position_independent_unknown_sibling(self):
        ii,cc=self.public(sample(('1',None,'30')));self.assertEqual([i['path'] for i in ii],[path(3)]);self.assertEqual([c['status'] for c in cc],['pending','pending','constraint'])

    def test_known_duplicate_independent_unknown_sibling(self):
        ii,cc=self.public(sample(('1','1',None)));self.assertEqual([i['path'] for i in ii],[path(1),path(2),path(2)]);self.assertEqual([c['status'] for c in cc],['constraint','constraint','pending'])

    def test_existing_invalid_guard_and_no_classifier_date_dependency(self):
        ii,cc=self.direct(sample(('1','2')),existing_issues=[{'path':path(2)}]);self.assertEqual(ii,[]);self.assertEqual([c['status'] for c in cc],['pending','pending'])
        for unavailable in [['465COM'],['snapshot']]:
            ii,cc=self.direct(sample(('1','2')),unavailable_lists=unavailable);self.assertEqual(ii,[]);self.assertEqual([c['status'] for c in cc],['constraint','constraint'])

    def test_duplicate_number_leaf_direct_unknown_public_422(self):
        t=sample();item(t,1)['children'].append({'tag':'goodsItemNumber','text':'1','children':[]})
        ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual([c['status'] for c in cc],['pending','pending'])
        with self.assertRaises(HTTPException) as raised:inspect(SPEC['id'],t)
        self.assertEqual(raised.exception.status_code,422)

    def test_each_goods_shipment_resets_iteration_no_global_uniqueness(self):
        t=sample();gs=rows(t,'GoodsShipment')[0];second=copy.deepcopy(gs);t['children'].append(second)
        ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertEqual([c['path'] for c in cc],[path(1),path(2),path(1,2),path(2,2)])
        leaf(rows(second,'GoodsItem')[0],'goodsItemNumber','2');leaf(rows(second,'GoodsItem')[1],'goodsItemNumber','1')
        ii,cc=self.direct(t);self.assertEqual([i['path'] for i in ii],[path(1,2),path(2,2)])
        with self.assertRaises(HTTPException) as raised:inspect(SPEC['id'],t)
        self.assertEqual(raised.exception.status_code,422)

    def test_r769_existence_independent_of_r637_numbering(self):
        t=sample(('1','20'),refs=(('20',),));r=inspect(SPEC['id'],t)
        self.assertEqual([i['path'] for i in r['issues'] if i.get('kind')=='conditional' and i['rules']==['R637LT']],[path(2)])
        self.assertEqual([i for i in r['issues'] if i.get('kind')=='conditional' and i['rules']==['R769LT']],[])
        self.assertEqual([c['status'] for c in r['field_conditions'] if c['rules']==['R769LT']],['constraint'])

    def test_absent_collection_and_whole_model_report_double_restore(self):
        ii,cc=self.public(sample((),refs=((),)));self.assertEqual((ii,cc),([],[]))
        t=sample(('1','2','3'));before=copy.deepcopy(t);report=inspect(SPEC['id'],t);leaf(item(t,1),'goodsItemNumber','20');self.assertNotEqual(inspect(SPEC['id'],t),report)
        leaf(item(t,1),'goodsItemNumber','2');self.assertEqual(t,before);self.assertEqual(inspect(SPEC['id'],t),report);self.assertEqual(inspect(SPEC['id'],t),report)
        self.assertEqual(validate_conditions({'id':'other'},t),([],[],{'rules':[],'complete':False,'pending_fields':0}))
