import json
import unittest
from copy import deepcopy
from sqlalchemy import text
from fastapi import HTTPException
from test_record_templates import TestTemplates
from test_records_api import _request
from app.api.v1.endpoints.record_templates import save,get_template_draft,edit_template_draft,TemplateEdit,GoodsRowOperation
from app.services.template_goods_rows import apply_goods_rows

def leaf(tag,value):return {'tag':tag,'text':value,'children':[]}
def group(tag,children):return {'tag':tag,'text':'','children':children}
def example():
    return group('Declaration',[group('GoodsShipment',[
        group('GoodsItem',[leaf('goodsItemNumber','1'),leaf('descriptionOfGoods','One'),group('SupportingDocument',[leaf('sequenceNumber','7'),leaf('referenceNumber','DOC-1')])]),
        group('GoodsItem',[leaf('goodsItemNumber','2'),leaf('descriptionOfGoods','Two')]),leaf('totalAmountInvoiced','123')])])

class TestGoodsRows(unittest.TestCase):
    def apply(self,tree,*ops):return apply_goods_rows(tree,[GoodsRowOperation(action=a,path=p) for a,p in ops])
    def test_copy_then_remove_uses_original_paths(self):
        tree=example();self.apply(tree,('copy',[0,1]),('remove',[0,0]))
        rows=tree['children'][0]['children']
        self.assertEqual([n['children'][0]['text'] for n in rows if n['tag']=='GoodsItem'],['1','2'])
        self.assertEqual([n['children'][1]['text'] for n in rows if n['tag']=='GoodsItem'],['Two','Two'])
        self.assertEqual(rows[-1]['text'],'123')
    def test_copy_keeps_document_numbers_and_does_not_alias(self):
        tree=example();self.apply(tree,('copy',[0,0]))
        rows=tree['children'][0]['children'];copy=rows[2]
        self.assertEqual(copy['children'][2]['children'][0]['text'],'7')
        copy['children'][1]['text']='Changed';self.assertEqual(rows[0]['children'][1]['text'],'One')
    def test_no_removing_last_row(self):
        with self.assertRaises(ValueError):self.apply(example(),('remove',[0,0]),('remove',[0,1]))
    def test_invalid_or_conflicting_targets(self):
        for ops in [(('copy',[0,2]),),(('copy',[0,99]),),(('remove',[0,0]),('copy',[0,0])),(('remove',[0,0]),('remove',[0,0]))]:
            with self.subTest(ops=ops),self.assertRaises(ValueError):self.apply(example(),*ops)
    def test_numbers_across_shipments(self):
        tree=example();tree['children'].append(deepcopy(tree['children'][0]))
        for ship in tree['children']:
            for item in ship['children']:
                if item['tag']=='GoodsItem':item['children'].append(leaf('declarationGoodsItemNumber','99'))
        self.apply(tree,('copy',[0,0]))
        numbers=[i['children'][-1]['text'] for s in tree['children'] for i in s['children'] if i['tag']=='GoodsItem']
        self.assertEqual(numbers,['1','2','3','4','5'])

class TestGoodsRowsApi(TestTemplates):
    def test_copy_and_edit_atomically_preserve_lrn_history(self):
        self.payload.declaration=example()
        with self.SessionLocal() as db:
            created=save(self.payload,_request(),db,self.admin);state=get_template_draft(created['id'],db,self.admin)
            payload=TemplateEdit(base_dataset_id=state['dataset_id'],changes=[{'path':[0,0,1],'value':'Updated'}],goods_operations=[{'action':'copy','path':[0,0]}],reason='New goods row')
            out=edit_template_draft(created['id'],payload,_request(),db,self.admin)
            self.assertEqual(out['lrn'],created['lrn']);self.assertEqual(out['version_no'],2)
            rows=out['declaration']['children'][0]['children'];self.assertEqual(rows[2]['children'][1]['text'],'Updated')
            old=db.execute(text('SELECT dataset_json FROM record_datasets WHERE id=:id'),{'id':state['dataset_id']}).scalar_one()
            self.assertNotIn('Updated',old)
            audit=json.loads(db.execute(text("SELECT meta_json FROM audit_log WHERE event_type='record.template_edited'")).scalar_one())
            self.assertEqual(audit['goods_operations'][0]['action'],'copy')
            with self.assertRaises(HTTPException) as exc:edit_template_draft(created['id'],payload,_request(),db,self.admin)
            self.assertEqual(exc.exception.status_code,409)
    def test_invalid_remove_creates_no_version(self):
        with self.SessionLocal() as db:
            created=save(self.payload,_request(),db,self.admin);state=get_template_draft(created['id'],db,self.admin)
            payload=TemplateEdit(base_dataset_id=state['dataset_id'],goods_operations=[{'action':'remove','path':[0,0]}],reason='Remove last')
            with self.assertRaises(HTTPException) as exc:edit_template_draft(created['id'],payload,_request(),db,self.admin)
            self.assertEqual(exc.exception.status_code,422);db.rollback()
            self.assertEqual(get_template_draft(created['id'],db,self.admin)['dataset_id'],state['dataset_id'])

def load_tests(loader,tests,pattern):
    return unittest.TestSuite(cls(name) for cls in (TestGoodsRows,TestGoodsRowsApi) for name in cls.__dict__ if name.startswith('test_'))
