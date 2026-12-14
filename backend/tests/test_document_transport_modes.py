from copy import deepcopy
import unittest
from unittest.mock import patch
from app.domain.document_register.transport_modes import candidates, apply_to_proposal
from app.services.customs_forms import blank, profile

def fixture():
 row={'document_kind':'cmr','logical_id':'CMR1','document_id':60,'page_start':1,'page_end':1,'confirmed':True,'document_number':'TEST-CMR'}
 registry={'source_current':True,'documents':[row],'applied':{'current':True,'logical_ids':['CMR1']}}
 source={'files':[{'document_id':60,'state':'available','sha256':'a'*64}]}
 text='INTERNATIONAL WAYBILL CMR Loading Lithuania Unloading Tashkent'
 review={'complete':True,'text':text,'pages':[{'page':1,'start':0,'end':len(text),'text_available':True}]}
 return registry,source,{'vehicle':{'logical_document_id':'CMR1','page':1,'value':'TEST'}},{60:review},{'list_id':'465COM','code':'3'}

class TransportTests(unittest.TestCase):
 def test_confirmed_cmr_in_selected_shipment_proposes_both_road_fields(self):
  result=candidates(*fixture());self.assertEqual(result['status'],'proposed');self.assertEqual({x['field']:x['value'] for x in result['fields']},{'border':'3','inland':'3'})
 def test_multiple_documents_do_not_guess_legs(self):
  args=fixture();args[0]['documents'].append({**args[0]['documents'][0],'logical_id':'CMR2'});self.assertEqual(candidates(*args)['status'],'todo')
 def test_unconfirmed_cmr_never_becomes_fact(self):
  args=fixture();args[0]['documents'][0]['confirmed']=False;self.assertFalse(candidates(*args)['fields'])
 def test_airwaybill_does_not_copy_air_mode_to_inland(self):
  args=fixture();args[0]['documents'][0]['document_kind']='awb';self.assertEqual(candidates(*args)['status'],'todo')
 def test_stale_or_unavailable_source_blocks_proposal(self):
  args=fixture();args[0]['source_current']=False;self.assertEqual(candidates(*args)['status'],'todo')
  args=fixture();args[1]['files'][0]['state']='unavailable';self.assertEqual(candidates(*args)['status'],'todo')
 def test_vehicle_from_other_document_does_not_bind_cmr(self):
  args=fixture();args[2]['vehicle']['logical_document_id']='OTHER';self.assertFalse(candidates(*args)['fields'])
 def test_multimodal_text_blocks_automatic_leg_selection(self):
  args=fixture();args[3][61]={'text':'Multimodal transport with rail leg'};self.assertEqual(candidates(*args)['status'],'todo')
 def test_unreadable_header_and_missing_classifier_are_todo(self):
  args=fixture();args[3][60]['text']='x'*100;self.assertEqual(candidates(*args)['status'],'todo')
  args=list(fixture());args[4]=None;self.assertEqual(candidates(*args)['status'],'todo')
 def test_veterinary_footnote_is_not_a_transport_document(self):
  args=fixture();text='Veterinary certificate '+'safe text '*50+'Note: indicate for example the airway bill number or the bill of lading number'
  args[3][61]={'text':text,'pages':[{'start':0,'end':len(text)}]}
  self.assertEqual(candidates(*args)['status'],'proposed')
 def test_existing_different_mode_preserved_all_or_nothing(self):
  tree=blank(profile('ex-ie515-3.10')['tree']);con=next(c for s in tree['children'] if s['tag']=='GoodsShipment' for c in s['children'] if c['tag']=='Consignment')
  next(n for n in con['children'] if n['tag']=='inlandModeOfTransport')['text']='2'
  original=deepcopy(tree);result=apply_to_proposal({'declaration':tree},candidates(*fixture()))
  self.assertEqual(result['transport_modes']['status'],'todo');self.assertEqual(result['declaration'],original)
 def test_same_mode_is_idempotent_and_unrelated_fields_preserved(self):
  proposal={'declaration':blank(profile('ex-ie515-3.10')['tree'])};original=deepcopy(proposal)
  with patch('app.domain.document_register.transport_modes.inspect',return_value={}):
   result=apply_to_proposal(proposal,candidates(*fixture()));again=apply_to_proposal(result,candidates(*fixture()))
  self.assertEqual(result,again);self.assertEqual(proposal,original)

if __name__=='__main__':unittest.main()
