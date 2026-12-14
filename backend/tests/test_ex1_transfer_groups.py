from copy import deepcopy
import unittest
from unittest.mock import patch
from app.domain.document_register import ex1_collection_catalog as catalogue
from app.services.customs_forms import profile,blank

SPEC=profile(catalogue.PROFILE)
def choice(value):return {'value':value,'logical_document_id':'reviewed-document','page':1}
def value(tree,path):
    for tag in path.split('/'):
        tree=next((n for n in tree.get('children',[]) if n['tag']==tag),{})
    return tree.get('text')

class TransferGroupTests(unittest.TestCase):
    def run_projection(self,tree,fields,inspection=None):
        checked=inspection or (lambda *_:{'issues':[],'field_conditions':[]})
        with patch.object(catalogue,'build_catalog',return_value={'source':{'verified':True},'catalog_sha256':'a'*64}):
            return catalogue.project_fields(SPEC,tree,fields,inspect_fn=checked,binding={'test':'binding'})
    def test_delivery_conflict_preserves_invoice_and_mass_proposals(self):
        tree=blank(SPEC['tree']);catalogue._put(tree,SPEC['tree'],('GoodsShipment','DeliveryTerms','incotermCode'),'FOB')
        before=deepcopy(tree)
        result,applied,report=self.run_projection(tree,{'currency':choice('EUR'),'total_amount':choice('100'),
            'incoterm':choice('FCA'),'incoterm_place':choice('VILNIUS'),'gross_weight':choice('200')})
        self.assertEqual(tree,before);self.assertEqual(report['status'],'partial')
        self.assertEqual(value(result,'GoodsShipment/DeliveryTerms/incotermCode'),'FOB')
        self.assertNotEqual(value(result,'GoodsShipment/DeliveryTerms/location'),'VILNIUS')
        self.assertEqual({r['field'] for r in applied},{'currency','total_amount','gross_weight'})
    def test_invalid_currency_keeps_amount_with_its_group_only(self):
        def checked(_,tree):return {'issues':[{'path':'Declaration/invoiceCurrency[1]'}],'field_conditions':[]}
        result,applied,report=self.run_projection(blank(SPEC['tree']),{'currency':choice('ZZZ'),
            'total_amount':choice('100'),'gross_weight':choice('200')},checked)
        self.assertEqual(report['status'],'partial');self.assertEqual([r['field'] for r in applied],['gross_weight'])
        self.assertNotEqual(value(result,'totalAmountInvoiced'),'100')
    def test_prohibited_parent_blocks_its_children_without_blocking_invoice(self):
        checked=lambda *_:{'issues':[],'field_conditions':[{'path':'Declaration/GoodsShipment[1]/DeliveryTerms[1]','status':'prohibited'}]}
        _,applied,report=self.run_projection(blank(SPEC['tree']),{'currency':choice('EUR'),
            'incoterm':choice('FCA'),'incoterm_place':choice('VILNIUS')},checked)
        self.assertEqual([r['field'] for r in applied],['currency']);self.assertEqual(report['status'],'partial')
    def test_second_occurrence_does_not_block_first(self):
        checked=lambda *_:{'issues':[{'path':'Declaration/GoodsShipment[2]/Consignment[1]/grossMass[1]'}],'field_conditions':[]}
        _,applied,report=self.run_projection(blank(SPEC['tree']),{'gross_weight':choice('200')},checked)
        self.assertEqual(len(applied),1);self.assertEqual(report['status'],'proposed')
    def test_removed_group_cannot_make_another_group_appear_valid(self):
        calls=[]
        def checked(_,tree):
            calls.append(deepcopy(tree))
            if value(tree,'invoiceCurrency')=='ZZZ':return {'issues':[{'path':'Declaration/invoiceCurrency[1]'}]}
            return {'field_conditions':[{'path':'Declaration/GoodsShipment[1]/Consignment[1]/grossMass[1]','status':'pending'}]}
        before=blank(SPEC['tree']);result,applied,report=self.run_projection(before,{'currency':choice('ZZZ'),'gross_weight':choice('200')},checked)
        self.assertEqual(len(calls),2);self.assertFalse(applied);self.assertEqual(result,before);self.assertEqual(report['status'],'blocked')
    def test_invalid_page_and_unknown_fields_do_not_become_provenance(self):
        _,applied,report=self.run_projection(blank(SPEC['tree']),{'currency':{**choice('EUR'),'page':True},'security':choice('0')})
        self.assertFalse(applied);self.assertEqual(report['status'],'blocked')
    def test_new_groups_insert_in_schema_order_without_reordering_existing_rows(self):
        tree={'tag':SPEC['tree']['tag'],'text':'','children':[]}
        result,_,_=self.run_projection(tree,{'currency':choice('EUR'),'total_amount':choice('100'),'gross_weight':choice('200')})
        order={n['tag']:i for i,n in enumerate(SPEC['tree']['children'])}
        indexes=[order[n['tag']] for n in result['children']]
        self.assertEqual(indexes,sorted(indexes));self.assertFalse(tree['children'])
    def test_replay_is_idempotent_and_never_grants_submission(self):
        fields={'currency':choice('EUR'),'total_amount':choice('100')}
        first=self.run_projection(blank(SPEC['tree']),fields);second=self.run_projection(first[0],fields)
        self.assertEqual(first,second);self.assertFalse(second[2]['automatic_save']);self.assertFalse(second[2]['ready_for_submission'])
