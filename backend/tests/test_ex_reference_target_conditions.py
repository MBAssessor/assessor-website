"""R769 numeric existence, unknown dependencies and original scoped paths."""
import copy
import unittest
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from test_ex_seal_conditions import fixture,rows,leaf,eqpath
from test_ex_goods_reference_conditions import equipments,reference,contents
from test_ex_conditional_validation import SPEC
SHIP='Declaration/GoodsShipment[1]'
def sample(numbers=('1','2'),refs=(('1',),)):
    t=fixture([('CONTAINER-'+str(i),'0',[]) for i in range(1,len(refs)+1)])
    gs=rows(t,'GoodsShipment')[0];old=rows(gs,'GoodsItem')[0]
    gs['children']=[c for c in gs['children'] if c['tag']!='GoodsItem']
    for num in numbers:
        item=copy.deepcopy(old);leaf(item,'goodsItemNumber',num);gs['children'].append(item)
    for eq,rs in zip(equipments(t),refs):
        for j,num in enumerate(rs,1):
            c=contents(num);c[0]['text']=str(j)
            if num is None:c=c[:1]
            reference(eq,c)
    return t
def item(t,i=0):return rows(rows(t,'GoodsShipment')[0],'GoodsItem')[i]
def refnode(t,i=0,j=0):return rows(equipments(t)[i],'GoodsReference')[j]
def path(i=1,j=1):return eqpath(i)+f'/GoodsReference[{j}]/goodsItemNumber[1]'

class TestReferenceTargetConditions(unittest.TestCase):
    def check(self,t,**kw):
        original=copy.deepcopy(t);ii,cc,cov=validate_conditions(SPEC,t,**kw)
        self.assertEqual(t,original);self.assertFalse(cov['complete']);self.assertIn('R769LT',cov['rules'])
        return [i for i in ii if i['rules']==['R769LT']],[c for c in cc if c['rules']==['R769LT']]
    def test_existing_number_not_row_index(self):
        ii,cc=self.check(sample(('10','20'),(('20',),)))
        self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'constraint')
        self.assertEqual(cc[0]['path'],path());self.assertEqual(cc[0]['source_pages'],[461,462])
    def test_nonexistent_only_complete_targets(self):
        ii,cc=self.check(sample(refs=(('3',),)))
        self.assertEqual([i['path'] for i in ii],[path()]);self.assertEqual(cc[0]['status'],'constraint')
    def test_integer_value_space_preserves_raw_text(self):
        for number in ['1','+1','00001',' \t+00001\r\n']:
            t=sample(('+0001',),((number,),));before=copy.deepcopy(t)
            self.assertEqual(self.check(t)[0],[]);self.assertEqual(self.check(t)[1][0]['status'],'constraint');self.assertEqual(t,before)
    def test_invalid_missing_blank_reference_unknown(self):
        for number in [None,'','bad','1.0','1.5','100000','١','\u00a01']:
            ii,cc=self.check(sample(refs=((number,),)));self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending',number)
    def test_invalid_missing_blank_target_unknown_not_nonexistent(self):
        for number in [None,'','bad','1.0','100000','١','\u00a02']:
            ii,cc=self.check(sample(('1',number),(('2',),)));self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending',number)
    def test_known_matching_witness_wins_other_unknown_target(self):
        ii,cc=self.check(sample(('1',None),(('+0001',),)))
        self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'constraint')
    def test_no_goods_collection_unknown(self):
        ii,cc=self.check(sample((),(('1',),)));self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
    def test_duplicate_scalar_dependencies_direct_pending_public_rejected(self):
        for target in ['reference','goods']:
            t=sample(('1',),(('1',),));n=refnode(t) if target=='reference' else item(t)
            n['children'].append({'tag':'goodsItemNumber','text':'2','children':[]})
            ii,cc=self.check(t);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
            with self.assertRaises(HTTPException) as caught:inspect(SPEC['id'],t)
            self.assertEqual(caught.exception.status_code,422)
    def test_same_target_or_reference_numbers_do_not_invent_uniqueness(self):
        ii,cc=self.check(sample(('1','+01'),(('1','0001'),)))
        self.assertEqual(ii,[]);self.assertEqual([c['status'] for c in cc],['constraint','constraint'])
    def test_each_equipment_and_reference_has_precise_indices(self):
        t=sample(refs=(('1','3'),('2','4')));ii,cc=self.check(t)
        self.assertEqual([i['path'] for i in ii],[path(1,2),path(2,2)])
        self.assertEqual([c['path'] for c in cc],[path(1,1),path(1,2),path(2,1),path(2,2)])
    def test_schema_does_not_imply_positive_number_range(self):
        for target,reference_number in [('0','-0'),('-1','-0001')]:
            self.assertEqual(self.check(sample((target,),((reference_number,),)))[0],[])
        self.assertEqual(len(self.check(sample(('1',),(('-1',),)))[0]),1)
    def test_existing_invalid_dependency_paths_pending(self):
        for invalid_path in [SHIP+'/GoodsItem[1]/goodsItemNumber[1]',path()]:
            ii,cc=self.check(sample(('1',),(('1',),)),existing_issues=[{'path':invalid_path}])
            self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
    def test_shipment_scope_and_other_profile(self):
        t=sample(('1',),(('2',),));gs=rows(t,'GoodsShipment')[0];other=copy.deepcopy(gs);leaf(rows(other,'GoodsItem')[0],'goodsItemNumber','2');t['children'].append(other)
        ii,cc=self.check(t);self.assertEqual([i['path'] for i in ii],[path()])
        self.assertEqual(len(cc),2);self.assertEqual(validate_conditions(dict(SPEC,id='other'),t)[:2],([],[]))
    def test_full_report_restore_no_automatic_assignment(self):
        t=sample();original=copy.deepcopy(t);report=inspect(SPEC['id'],t)
        rows(refnode(t),'goodsItemNumber')[0]['text']='3'
        self.assertEqual(len(self.check(t)[0]),1)
        self.assertEqual(inspect(SPEC['id'],original),report);self.assertEqual(inspect(SPEC['id'],copy.deepcopy(original)),report)
        self.assertEqual([rows(n,'goodsItemNumber')[0]['text'] for n in rows(rows(original,'GoodsShipment')[0],'GoodsItem')],['1','2'])

if __name__=='__main__':unittest.main()
