"""R770 group presence with existing classifier/raw-type dependency guard."""
import copy
import unittest
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from test_ex_conditional_validation import SPEC,CON,document
from test_ex_seal_conditions import rows,leaf
PATH=CON+'/LocationOfGoods[1]'
def cons(t):return rows(rows(t,'GoodsShipment')[0],'Consignment')[0]
def location(t,children=None):cons(t)['children'].append({'tag':'LocationOfGoods','text':'','children':[] if children is None else children})
def target(result):return [i for i in result['issues'] if i.get('kind')=='conditional' and i['rules']==['R770LT']],[c for c in result['field_conditions'] if c['rules']==['R770LT']]
class TestLocationConditions(unittest.TestCase):
    def public(self,t):
        before=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,before)
        self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return target(r)
    def direct(self,t,**kw):
        before=copy.deepcopy(t);ii,cc,cov=validate_conditions(SPEC,t,**kw);self.assertEqual(t,before)
        return [i for i in ii if i['rules']==['R770LT']],[c for c in cc if c['rules']==['R770LT']]
    def test_all_other_active_types_require_group(self):
        for code in 'ABCRXYZ':
            for dt in ['EX','CO']:
                ii,cc=self.public(document(dt=dt,additional=code));self.assertEqual([i['path'] for i in ii],[PATH]);self.assertEqual(cc[0]['status'],'required');self.assertEqual(cc[0]['source_pages'],[462])
    def test_def_exempt_group_presence_never_prohibit(self):
        for code in 'DEF':
            t=document(additional=code);self.assertEqual(self.public(t)[0],[]);self.assertEqual(self.public(t)[1][0]['status'],'optional')
            location(t);self.assertEqual(self.public(t)[0],[]);self.assertEqual(self.public(t)[1][0]['status'],'optional')
    def test_missing_blank_padded_lowercase_unknown_type_public_pending(self):
        for code in [None,'',' ',' A','A ',' D ','a','d','Q','AA','١']:
            t=document();leaf(t,'additionalDeclarationType',code);ii,cc=self.public(t);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending',code)
    def test_unavailable_or_existing_invalid_type_dependency_pending(self):
        for kwargs in [{'unavailable_lists':['17CMP']},{'unavailable_lists':['snapshot']},{'existing_issues':[{'path':'Declaration/additionalDeclarationType[1]'}]}]:
            ii,cc=self.direct(document(),**kwargs);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
    def test_duplicate_type_direct_pending_public_rejected(self):
        t=document();t['children'].append({'tag':'additionalDeclarationType','text':'D','children':[]});self.assertEqual(self.direct(t)[0],[]);self.assertEqual(self.direct(t)[1][0]['status'],'pending')
        with self.assertRaises(HTTPException) as caught:inspect(SPEC['id'],t)
        self.assertEqual(caught.exception.status_code,422)
    def test_empty_group_present_content_separate(self):
        t=document();location(t);self.assertEqual(self.public(t)[0],[]);self.assertEqual(self.public(t)[1][0]['status'],'required');r=inspect(SPEC['id'],t)
        for tag in ['typeOfLocation','qualifierOfIdentification']:self.assertTrue(any('/LocationOfGoods[1]/'+tag in i['path'] for i in r['issues']))
    def test_supplied_group_invalid_content_not_absence(self):
        t=document();location(t,[{'tag':'typeOfLocation','text':'BAD','children':[]},{'tag':'qualifierOfIdentification','text':'BAD','children':[]}]);self.assertEqual(self.public(t)[0],[]);self.assertTrue(any('/LocationOfGoods[1]/' in i['path'] for i in inspect(SPEC['id'],t)['issues']))
    def test_each_consignment_direct_scope_and_exact_indices(self):
        t=document();gs=rows(t,'GoodsShipment')[0];gs['children'].append(copy.deepcopy(cons(t)));ii,cc=self.direct(t)
        self.assertEqual([i['path'] for i in ii],[PATH,PATH.replace('Consignment[1]','Consignment[2]')]);location(t);self.assertEqual([i['path'] for i in self.direct(t)[0]],[PATH.replace('Consignment[1]','Consignment[2]')])
    def test_duplicate_group_not_a_missing_group_public_structural_rejection(self):
        t=document();location(t);location(t);self.assertEqual(self.direct(t)[0],[])
        with self.assertRaises(HTTPException) as caught:inspect(SPEC['id'],t)
        self.assertEqual(caught.exception.status_code,422)
    def test_unknown_type_supplied_group_never_selects_required_branch(self):
        t=document(additional='Q');location(t);self.assertEqual(self.public(t)[0],[]);self.assertEqual(self.public(t)[1][0]['status'],'pending')
    def test_model_report_restore_no_autofill_and_other_profile(self):
        t=document();original=copy.deepcopy(t);report=inspect(SPEC['id'],t);self.assertEqual(rows(cons(t),'LocationOfGoods'),[]);location(t);self.assertEqual(self.public(t)[0],[])
        self.assertEqual(inspect(SPEC['id'],original),report);self.assertEqual(inspect(SPEC['id'],copy.deepcopy(original)),report);self.assertEqual(validate_conditions(dict(SPEC,id='other'),t)[:2],([],[]))
if __name__=='__main__':unittest.main()
