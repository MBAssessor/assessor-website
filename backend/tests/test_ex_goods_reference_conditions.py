"""R768 equipment-local group presence; reference correctness is checked separately."""
import copy
import unittest
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from test_ex_seal_conditions import fixture,rows,eqpath
from test_ex_conditional_validation import SPEC

def equipments(t):return rows(rows(rows(t,'GoodsShipment')[0],'Consignment')[0],'TransportEquipment')
def reference(e,children=None):
    e['children'].append({'tag':'GoodsReference','text':'','children':[] if children is None else children})
def contents(number='1'):
    return [{'tag':'sequenceNumber','text':'1','children':[]},
            {'tag':'goodsItemNumber','text':number,'children':[]}]

class TestGoodsReferenceConditions(unittest.TestCase):
    def check(self,t):
        old=copy.deepcopy(t)
        issues,conditions,coverage=validate_conditions(SPEC,t)
        self.assertEqual(old,t)
        self.assertFalse(coverage['complete'])
        self.assertIn('R768LT',coverage['rules'])
        self.assertIn('R769LT',coverage['rules'])
        return ([i for i in issues if i['rules']==['R768LT']],
                [c for c in conditions if c['rules']==['R768LT']])

    def test_single_declared_container_group_optional(self):
        for name in ['CONTAINER','X'*18]:
            t=fixture([(name,'0',[])])
            issues,conditions=self.check(t)
            self.assertEqual(issues,[])
            self.assertEqual(conditions[0]['status'],'optional')
            self.assertEqual(conditions[0]['path'],eqpath(1)+'/GoodsReference[1]')
            self.assertEqual(conditions[0]['source_pages'],[461])

    def test_single_absent_or_blank_container_requires_group(self):
        for name in [None,'',' \t\r\n']:
            issues,conditions=self.check(fixture([(name,'1',['SEAL'])]))
            self.assertEqual([i['path'] for i in issues],[eqpath(1)+'/GoodsReference[1]'])
            self.assertEqual(conditions[0]['status'],'required')

    def test_container_format_warning_does_not_make_it_absent(self):
        t=fixture([('X'*18,'0',[])])
        result=inspect(SPEC['id'],t)
        self.assertTrue(any('containerIdentificationNumber' in i['path'] for i in result['issues']))
        self.assertFalse(any(i.get('kind')=='conditional' and i['rules']==['R768LT'] for i in result['issues']))
        self.assertEqual(self.check(t)[1][0]['status'],'optional')

    def test_empty_reference_group_present_content_separate(self):
        t=fixture([(None,'1',['SEAL'])]);reference(equipments(t)[0])
        self.assertEqual(self.check(t)[0],[])
        result=inspect(SPEC['id'],t)
        for tag in ['sequenceNumber','goodsItemNumber']:
            self.assertTrue(any('/GoodsReference[1]/'+tag in i['path'] for i in result['issues']))
        self.assertFalse(result['business_rules_checked'])
        self.assertFalse(result['ready_for_submission'])

    def test_present_reference_content_not_used_for_group_presence(self):
        for number in ['1','99999','bad','']:
            t=fixture([(None,'1',['SEAL'])]);reference(equipments(t)[0],contents(number))
            self.assertEqual(self.check(t)[0],[])
            self.assertEqual(self.check(t)[1][0]['status'],'required')
        result=inspect(SPEC['id'],t)
        self.assertTrue(any('goodsItemNumber' in i['path'] for i in result['issues']))

    def test_multiple_equipment_requires_each_independent_group(self):
        t=fixture([('FIRST','0',[]),(None,'1',['SEAL']),('THIRD','0',[])])
        issues,conditions=self.check(t)
        self.assertEqual([i['path'] for i in issues],[eqpath(i)+'/GoodsReference[1]' for i in [1,2,3]])
        self.assertEqual([c['status'] for c in conditions],['required']*3)
        reference(equipments(t)[1],contents())
        self.assertEqual([i['path'] for i in self.check(t)[0]],[eqpath(i)+'/GoodsReference[1]' for i in [1,3]])

    def test_multiple_count_is_independent_of_unknown_container(self):
        t=fixture([('FIRST','0',[]),('SECOND','0',[])])
        equipments(t)[0]['children'].append({'tag':'containerIdentificationNumber','text':'DUPLICATE','children':[]})
        self.assertEqual([c['status'] for c in self.check(t)[1]],['required','required'])

    def test_single_duplicate_container_pending_public_structural_rejection(self):
        t=fixture([('FIRST','0',[])])
        equipments(t)[0]['children'].append({'tag':'containerIdentificationNumber','text':'DUPLICATE','children':[]})
        self.assertEqual(self.check(t)[0],[])
        self.assertEqual(self.check(t)[1][0]['status'],'pending')
        with self.assertRaises(HTTPException) as caught:inspect(SPEC['id'],t)
        self.assertEqual(caught.exception.status_code,422)

    def test_scope_is_consignment_not_combined_equipment_count(self):
        t=fixture([('FIRST','0',[])])
        gs=rows(t,'GoodsShipment')[0];second=copy.deepcopy(rows(gs,'Consignment')[0]);gs['children'].append(second)
        self.assertEqual([c['status'] for c in self.check(t)[1]],['optional','optional'])
        self.assertEqual([c['path'] for c in self.check(t)[1]],[
            eqpath(1)+'/GoodsReference[1]',eqpath(1).replace('Consignment[1]','Consignment[2]')+'/GoodsReference[1]'])

    def test_no_equipment_other_profile_and_no_automatic_assignment(self):
        t=fixture([]);self.assertEqual(self.check(t),([],[]))
        self.assertEqual(validate_conditions(dict(SPEC,id='other'),t)[:2],([],[]))
        t=fixture([(None,'1',['SEAL'])]);before=copy.deepcopy(t)
        self.assertEqual(len(self.check(t)[0]),1)
        self.assertEqual(t,before)
        self.assertEqual(rows(equipments(t)[0],'GoodsReference'),[])

    def test_multiple_present_reference_rows_no_renumbering(self):
        t=fixture([(None,'1',['SEAL'])]);e=equipments(t)[0]
        reference(e,contents('2'));reference(e,contents('1'))
        before=copy.deepcopy(t);self.assertEqual(self.check(t)[0],[]);self.assertEqual(t,before)

    def test_exact_model_and_report_restoration(self):
        t=fixture([('CONTAINER','0',[])]);original=copy.deepcopy(t);report=inspect(SPEC['id'],t)
        rows(equipments(t)[0],'containerIdentificationNumber')[0]['text']=''
        self.assertEqual(len(self.check(t)[0]),1)
        self.assertEqual(inspect(SPEC['id'],original),report)
        self.assertEqual(inspect(SPEC['id'],copy.deepcopy(original)),report)

if __name__=='__main__':unittest.main()
