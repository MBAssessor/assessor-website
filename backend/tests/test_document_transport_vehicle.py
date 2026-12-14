from copy import deepcopy
import unittest
from unittest.mock import patch
from app.domain.document_register.transport_modes import vehicle_candidates, apply_vehicle_to_proposal
from app.domain.preparation.declaration_proposal import _set_leaf
from app.services.customs_forms import blank, profile

def fixture():
    value='1705DF/6513CP'
    row={'document_kind':'cmr','logical_id':'CMR1','document_id':60,'page_start':1,'page_end':1,'confirmed':True,'document_number':'TEST-CMR'}
    registry={'source_current':True,'documents':[row],'applied':{'current':True,'logical_ids':['CMR1']}}
    source={'files':[{'document_id':60,'state':'available','sha256':'a'*64}]}
    text='INTERNATIONAL WAYBILL CMR Registration number '+value
    review={'complete':True,'text':text,'pages':[{'page':1,'start':0,'end':len(text),'text_available':True}]}
    return registry,source,{'vehicle':{'logical_document_id':'CMR1','page':1,'value':value}},{60:review},{'list_id':'465COM','code':'3'}

class VehicleTests(unittest.TestCase):
    def test_selected_current_cmr_identifier_is_proposed_with_source(self):
        r=vehicle_candidates(*fixture())
        self.assertEqual(r['status'],'proposed')
        self.assertEqual({f['field']:f['value'] for f in r['fields']},{'sequence':'1','departure_identification':'1705DF/6513CP'})
        self.assertEqual(r['sources'][0]['selected_page'],1)
        self.assertEqual(r['sources'][0]['reviewed_identifier'],'1705DF/6513CP')
        self.assertFalse(r['ready_for_submission'])
    def test_country_type_and_border_identifier_are_not_guessed(self):
        r=vehicle_candidates(*fixture())
        self.assertTrue(all('/DepartureTransportMeans/' in f['path'] for f in r['fields']))
        self.assertFalse(any(f['path'].endswith(('nationality','typeOfIdentification')) for f in r['fields']))
        self.assertEqual(len(r['todo']),3)
    def test_stale_source_no_vehicle(self):
        a=fixture();a[0]['source_current']=False
        self.assertEqual(vehicle_candidates(*a)['fields'],[])
    def test_unconfirmed_document_no_vehicle(self):
        a=fixture();a[0]['documents'][0]['confirmed']=False
        self.assertEqual(vehicle_candidates(*a)['fields'],[])
    def test_selected_page_must_contain_identifier(self):
        a=fixture();a[3][60]['text']='CMR another number';a[3][60]['pages'][0]['end']=18
        self.assertIn('transport_departure_identifier_not_in_selected_page',vehicle_candidates(*a)['todo'])
    def test_other_page_or_document_cannot_authorize_identifier(self):
        a=fixture();a[2]['vehicle']['page']=2
        self.assertFalse(vehicle_candidates(*a)['fields'])
        a=fixture();a[2]['vehicle']['logical_document_id']='OTHER'
        self.assertFalse(vehicle_candidates(*a)['fields'])
    def test_whitespace_in_ocr_does_not_change_reviewed_identifier(self):
        a=fixture();a[3][60]['text']+=' 1705DF / 6513CP';a[3][60]['pages'][0]['end']=len(a[3][60]['text'])
        self.assertEqual(vehicle_candidates(*a)['fields'][1]['value'],'1705DF/6513CP')
    def test_invalid_identifier_no_value(self):
        for value in ('','X'*36,' ABC','A\nB'):
            a=fixture();a[2]['vehicle']['value']=value
            self.assertFalse(vehicle_candidates(*a)['fields'])
    def test_existing_different_identifier_remains_untouched(self):
        spec=profile('ex-ie515-3.10');tree=blank(spec['tree'])
        _set_leaf(tree,spec['tree'],('GoodsShipment','Consignment','DepartureTransportMeans','identificationNumber'),'OTHER')
        old=deepcopy(tree)
        r=apply_vehicle_to_proposal({'declaration':tree},vehicle_candidates(*fixture()))
        self.assertEqual(r['transport_vehicle']['status'],'todo');self.assertEqual(r['declaration'],old)
    def test_multiple_departure_rows_are_not_collapsed(self):
        spec=profile('ex-ie515-3.10');tree=blank(spec['tree'])
        _set_leaf(tree,spec['tree'],('GoodsShipment','Consignment','DepartureTransportMeans','identificationNumber'),'1705DF/6513CP')
        con=next(c for s in tree['children'] if s['tag']=='GoodsShipment' for c in s['children'] if c['tag']=='Consignment')
        node=next(n for n in con['children'] if n['tag']=='DepartureTransportMeans');con['children'].append(deepcopy(node))
        old=deepcopy(tree);r=apply_vehicle_to_proposal({'declaration':tree},vehicle_candidates(*fixture()))
        self.assertEqual(r['transport_vehicle']['status'],'todo');self.assertEqual(r['declaration'],old)
    def test_proposal_application_is_idempotent_and_original_input_immutable(self):
        proposal={'declaration':blank(profile('ex-ie515-3.10')['tree']),'other':'preserve'};old=deepcopy(proposal)
        report=vehicle_candidates(*fixture())
        with patch('app.domain.document_register.transport_modes.inspect',return_value={}):
            result=apply_vehicle_to_proposal(proposal,report)
            again=apply_vehicle_to_proposal(result,report)
        self.assertEqual(proposal,old);self.assertEqual(result,again);self.assertEqual(result['other'],'preserve')

if __name__=='__main__':unittest.main()
