"""R771 ordered branches, three-valued dependencies and group presence only."""
import copy
import unittest
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from test_ex_conditional_validation import SPEC,CON,document
from test_ex_seal_conditions import rows,leaf
PATH=CON+'/DepartureTransportMeans[1]'
def cons(t):return rows(rows(t,'GoodsShipment')[0],'Consignment')[0]
def goods(t):return rows(rows(t,'GoodsShipment')[0],'GoodsItem')
def example(dt='EX',procedures=('10',),mode='3',groups=()):
    t=document(dt=dt,procedures=procedures);leaf(cons(t),'inlandModeOfTransport',mode)
    for children in groups:cons(t)['children'].append({'tag':'DepartureTransportMeans','text':'','children':children})
    return t
def content(sequence='1'):return [{'tag':'sequenceNumber','text':sequence,'children':[]},{'tag':'identificationNumber','text':'SYN-TRUCK','children':[]}]
class TestDepartureConditions(unittest.TestCase):
    def direct(self,t,**kw):
        before=copy.deepcopy(t);ii,cc,cov=validate_conditions(SPEC,t,**kw);self.assertEqual(before,t);self.assertFalse(cov['complete'])
        return [i for i in ii if i['rules']==['R771LT']],[c for c in cc if c['rules']==['R771LT']]
    def public(self,t):
        before=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(before,t);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete'])
        return [i for i in r['issues'] if i.get('kind')=='conditional' and i['rules']==['R771LT']],[c for c in r['field_conditions'] if c['rules']==['R771LT']]
    def test_absent_mode_first_branch_independent_unknown_type_procedure(self):
        for mode in [None,'',' \t\r\n']:
            t=example(dt='',procedures=('',),mode=mode,groups=([],content('2')));ii,cc=self.public(t)
            self.assertEqual(cc[0]['status'],'prohibited');self.assertEqual([i['path'] for i in ii],[PATH,CON+'/DepartureTransportMeans[2]']);self.assertEqual(cc[0]['source_pages'],[462,463])
    def test_ex_21_22_special_modes_prohibited_each_group(self):
        for proc in ['21','22']:
            for mode in ['5','7']:
                ii,cc=self.public(example(procedures=(proc,),mode=mode,groups=([],content('2'))));self.assertEqual(cc[0]['status'],'prohibited');self.assertEqual(len(ii),2)
    def test_ex_normal_procedures_non_special_requires_group(self):
        for proc in ['10','11','23','31']:
            ii,cc=self.public(example(procedures=(proc,),mode='3'));self.assertEqual([i['path'] for i in ii],[PATH]);self.assertEqual(cc[0]['status'],'required')
    def test_unspecified_ex_inner_else_pending_never_falls_through(self):
        for procedures,mode in [(('21',),'3'),(('10',),'5'),(('21','10'),'3'),(('10','22'),'3')]:
            ii,cc=self.public(example(procedures=procedures,mode=mode,groups=(content(),)));self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
    def test_co_76_77_explicit_both_branches(self):
        for proc in ['76','77']:
            for mode in ['3','5','7']:
                ii,cc=self.public(example(dt='CO',procedures=(proc,),mode=mode));self.assertEqual(cc[0]['status'],'prohibited' if mode in ['5','7'] else 'required');self.assertEqual(len(ii),0 if mode in ['5','7'] else 1)
    def test_outer_else_and_invalid_mode_independent_false_branches(self):
        for mode in ['3','Q']:
            ii,cc=self.public(example(dt='CO',procedures=('10',),mode=mode,groups=(content(),)));self.assertEqual(cc[0]['status'],'prohibited');self.assertEqual(len(ii),1)
    def test_invalid_present_mode_unknown_not_absent(self):
        for mode in ['Q',' 3','3 ','0','33']:
            ii,cc=self.public(example(mode=mode,groups=(content(),)));self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
    def test_unknown_higher_exists_blocks_known_lower_witness(self):
        for proc in ['',None,'bad',' 21']:
            t=example(procedures=('10','21'),mode='3');leaf(rows(goods(t)[1],'Procedure')[0],'requestedProcedure',proc)
            ii,cc=self.public(t);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
    def test_matching_higher_witness_wins_other_unknown(self):
        ii,cc=self.public(example(procedures=('21',''),mode='5',groups=(content(),)));self.assertEqual(cc[0]['status'],'prohibited');self.assertEqual(len(ii),1)
        ii,cc=self.public(example(dt='CO',procedures=('76',''),mode='3'));self.assertEqual(cc[0]['status'],'required');self.assertEqual(len(ii),1)
    def test_type_and_classifier_unavailable_pending(self):
        for dt in ['',None,'Q',' EX','ex']:
            t=example();leaf(t,'declarationType',dt);self.assertEqual(self.public(t)[1][0]['status'],'pending')
        for code in ['426COM','446COM','465COM','snapshot']:
            self.assertEqual(self.direct(example(),unavailable_lists=[code])[1][0]['status'],'pending')
    def test_duplicate_dependencies_direct_unknown_public_structural_rejection(self):
        for kind in ['mode','type','procedure']:
            t=example();node=cons(t) if kind=='mode' else t if kind=='type' else rows(goods(t)[0],'Procedure')[0];tag={'mode':'inlandModeOfTransport','type':'declarationType','procedure':'requestedProcedure'}[kind];node['children'].append({'tag':tag,'text':{'mode':'5','type':'CO','procedure':'21'}[kind],'children':[]});self.assertEqual(self.direct(t)[1][0]['status'],'pending')
            with self.assertRaises(HTTPException) as caught:inspect(SPEC['id'],t)
            self.assertEqual(caught.exception.status_code,422)
    def test_empty_group_presence_content_separate_from_unknown_tp_requiredness(self):
        t=example(groups=([],));self.assertEqual(self.public(t)[0],[]);self.assertEqual(self.public(t)[1][0]['status'],'required');r=inspect(SPEC['id'],t);self.assertTrue(any('/DepartureTransportMeans[1]/identificationNumber' in i['path'] for i in r['issues']))
        for rule in ['R772LT','R775LT']:self.assertNotIn(rule,r['conditional_checks']['rules'])
        for rule in ['R773LT','R777LT']:
            self.assertTrue(any(c['rules']==[rule] and c['status']=='pending' for c in r['field_conditions']))
    def test_each_consignment_direct_scope_restoration_and_no_autofill(self):
        t=example();gs=rows(t,'GoodsShipment')[0];second=copy.deepcopy(cons(t));leaf(second,'inlandModeOfTransport',None);gs['children'].append(second);ii,cc=self.direct(t);self.assertEqual([c['status'] for c in cc],['required','prohibited']);self.assertEqual([c['path'] for c in cc],[PATH,PATH.replace('Consignment[1]','Consignment[2]')])
        t=example();original=copy.deepcopy(t);report=inspect(SPEC['id'],t);self.assertEqual(rows(cons(t),'DepartureTransportMeans'),[]);leaf(cons(t),'inlandModeOfTransport','5');self.public(t);self.assertEqual(inspect(SPEC['id'],original),report);self.assertEqual(inspect(SPEC['id'],copy.deepcopy(original)),report);self.assertEqual(validate_conditions(dict(SPEC,id='other'),t)[:2],([],[]))
if __name__=='__main__':unittest.main()
