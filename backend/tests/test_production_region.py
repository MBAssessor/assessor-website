from copy import deepcopy
from datetime import date
import unittest
from unittest.mock import patch
from app.domain.document_register import production_region as region
from app.domain.preparation.declaration_proposal import _set_leaf
from app.services.customs_forms import profile,blank
from test_document_layout_tables import context,word

def fixture():
    words=[word(t,10+i*60,20,50) for i,t in enumerate(['3.1.','slaughterhouse','AB','Producer','Rudamina,','Vilniaus','r.','sav.','Lietuva','cutting','plant','AB','Producer','Rudamina,','Vilniaus','r.','sav.','Lietuva'])]
    review,doc,layout=context([words],width=1300);review['complete']=True
    row={'logical_id':'VET','document_id':1,'document_kind':'veterinary_certificate','confirmed':True,'document_number':'VET-1','page_start':1,'page_end':1}
    registry={'source_current':True,'documents':[row,{'logical_id':'INV','document_kind':'invoice','confirmed':True}],
              'applied':{'current':True,'logical_ids':['VET','INV']}}
    source={'files':[{'document_id':1,'state':'available','sha256':doc['source_sha256']}]}
    ref={'code':'V','list_id':'7LT','label':'Vilniaus apskritis','on':date.today().isoformat(),'sha256':'a'*64}
    return registry,source,[{'logical_document_id':'INV'}],{1:review},{1:layout},ref,'LT'

class ProductionRegionTests(unittest.TestCase):
    def test_stale_reference_or_wrong_code_label_cannot_enable_proposal(self):
        for changes in [{'on':'2000-01-01'},{'code':'K'},{'label':'Kauno apskritis'},{'list_id':'419COM'}]:
            args=fixture();args[5].update(changes)
            self.assertEqual(region.candidates(*args)['status'],'todo')

    def test_other_profile_never_written(self):
        p={'profile_id':'other','declaration':{'children':[]}}
        self.assertEqual(region.apply_to_proposal(p,region.candidates(*fixture()))['declaration'],p['declaration'])
    def test_production_roles_not_exporter_city_propose_bound_V(self):
        args=fixture();before=deepcopy(args);r=region.candidates(*args)
        self.assertEqual(r['status'],'proposed');self.assertEqual(r['fields'][0]['value'],'V')
        self.assertEqual(len(r['sources']),2);self.assertFalse(r['automatic_save']);self.assertEqual(args,before)
        for s in r['sources']:
            self.assertEqual(args[3][1]['text'][s['start']:s['end']],s['quote']);self.assertTrue(s['words']);self.assertGreaterEqual(s['confidence'],85)

    def test_unconfirmed_stale_unapplied_missing_reference_and_foreign_origin_are_todo(self):
        for change in ['unconfirmed','stale','unapplied','ref','origin','scope','layout']:
            args=list(fixture())
            if change=='unconfirmed':args[0]['documents'][0]['confirmed']=False
            if change=='stale':args[0]['source_current']=False
            if change=='unapplied':args[0]['applied']['logical_ids']=['INV']
            if change=='ref':args[5]=None
            if change=='origin':args[6]='PL'
            if change=='scope':args[2]=[{'logical_document_id':'OTHER'}]
            if change=='layout':args[4][1]['source_sha256']='b'*64
            self.assertEqual(region.candidates(*args)['fields'],[],change)

    def test_other_district_in_production_role_is_conflict_not_V(self):
        args=fixture();review=args[3][1];layout=args[4][1]
        # Build valid different text/geometry rather than tampering the SHA binding.
        words=[word(t,10+i*70,20,60) for i,t in enumerate(['3.1.','slaughterhouse','Vilniaus','r.','sav.','Lietuva','cutting','plant','Kauno','r.','sav.','Lietuva'])]
        review,_,layout=context([words],width=1300);review['complete']=True;args[3][1]=review;args[4][1]=layout
        self.assertIn('production_district_missing_or_conflicting',region.candidates(*args)['todo'])

    def test_city_only_exporter_and_low_confidence_do_not_establish_production_region(self):
        args=fixture();args[4][1]['words'][5]['confidence']=84
        self.assertEqual(region.candidates(*args)['fields'],[])
        for tokens in [['Sender','Vilniaus','r.','sav.','Lietuva'],['3.1.','slaughterhouse','Vilnius','Lietuva']]:
            args=fixture();review,_,layout=context([[word(t,10+i*70,20,60) for i,t in enumerate(tokens)]]);review['complete']=True
            args[3][1]=review;args[4][1]=layout
            self.assertEqual(region.candidates(*args)['fields'],[])

    def test_apply_fills_only_blank_LT_region_and_preserves_same_or_conflicting_value(self):
        spec=profile('ex-ie515-3.10');r=region.candidates(*fixture())
        for value in ['', 'V','K']:
            tree=blank(spec['tree']);_set_leaf(tree,spec['tree'],('GoodsShipment','GoodsItem','countryOfOrigin'),'LT')
            _set_leaf(tree,spec['tree'],('GoodsShipment','GoodsItem','regionOfDispatch'),value)
            p={'profile_id':spec['id'],'declaration':tree};before=deepcopy(p)
            with patch('app.services.customs_forms.inspect',return_value={}):out=region.apply_to_proposal(p,r)
            self.assertEqual(p,before)
            if value=='K':self.assertEqual(out['declaration'],tree);self.assertEqual(out['production_region']['status'],'todo')
            elif value=='V':self.assertEqual(out['declaration'],tree)
            else:self.assertEqual(out['production_region']['status'],'proposed')

    def test_multiple_goods_not_assumed_same_factory(self):
        spec=profile('ex-ie515-3.10');tree=blank(spec['tree']);ship=next(n for n in tree['children'] if n['tag']=='GoodsShipment')
        item=next(n for n in ship['children'] if n['tag']=='GoodsItem');ship['children'].append(deepcopy(item))
        p={'profile_id':spec['id'],'declaration':tree};result=region.apply_to_proposal(p,region.candidates(*fixture()))
        self.assertEqual(result['production_region']['status'],'todo');self.assertEqual(result['declaration'],tree)
