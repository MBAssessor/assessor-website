from copy import deepcopy
import unittest
from unittest.mock import patch
from fastapi import HTTPException
from app.domain.document_register import staff_field_defaults as defaults
from app.services.customs_forms import blank,profile

class StaffFieldDefaultTests(unittest.TestCase):
 def setUp(self):
  self.proposal={'profile_id':'ex-ie515-3.10','declaration':blank(profile('ex-ie515-3.10')['tree']),'inspection':{}}
  self.preference={'version':3,'settings':{'additional_declaration_type_default':'A','entries':[]}}
 def value(self,p,tag):return next(n.get('text','') for n in p['declaration']['children'] if n['tag']==tag)
 def test_known_partial_default_has_provenance_without_procedures_or_offices(self):
  before=deepcopy(self.proposal)
  out=defaults.apply_default(self.proposal,self.preference,1,7,reference_day='2026-11-03')
  self.assertEqual(self.value(out,'additionalDeclarationType'),'A')
  self.assertEqual(self.value(out,'declarationType'),'')
  self.assertEqual(out['staff_defaults']['fields'][0]['source']['actor_id'],7)
  self.assertEqual(out['staff_defaults']['fields'][0]['source']['preference_version'],3)
  self.assertFalse(out['staff_defaults']['ready_for_submission']);self.assertEqual(self.proposal,before)
  self.assertEqual([f['field'] for f in out['staff_defaults']['fields']],['additional_declaration_type'])
 def test_existing_operator_choice_is_never_replaced(self):
  for n in self.proposal['declaration']['children']:
   if n['tag']=='additionalDeclarationType':n['text']='B'
  out=defaults.apply_default(self.proposal,self.preference,1,7,reference_day='2026-11-03')
  self.assertEqual(self.value(out,'additionalDeclarationType'),'B')
  self.assertEqual(out['staff_defaults']['status'],'conflict');self.assertEqual(out['staff_defaults']['fields'],[])
 def test_no_default_does_not_mean_A(self):
  out=defaults.apply_default(self.proposal,{'version':0,'settings':{}},1,7,reference_day='2026-11-03')
  self.assertEqual(self.value(out,'additionalDeclarationType'),'');self.assertEqual(out['staff_defaults']['status'],'unconfigured')
 def test_expired_or_unavailable_reference_never_applies_default(self):
  for error in (HTTPException(422,'expired'),OSError('unavailable')):
   with self.subTest(error=type(error).__name__),patch.object(defaults,'get_preference',return_value=self.preference),patch.object(defaults,'validate_settings',side_effect=error):
    out=defaults.augment_proposal(None,1,7,self.proposal)
    self.assertEqual(self.value(out,'additionalDeclarationType'),'');self.assertEqual(out['staff_defaults']['status'],'unavailable')
