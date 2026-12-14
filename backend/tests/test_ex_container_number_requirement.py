"""R753 known0/1 collection branches; native own-type witnesses; no missing ELSE."""
from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy,unittest
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from test_ex_conditional_validation import SPEC
from test_ex_address_postcode_conditions import at,rows
from test_ex_location_identification import node
from test_ex_location_office_r import remove
from test_ex_container_indicator_requirement import fixture as base,SHIP,CON,TARGET as SOURCE
EQUIPMENT=CON+'/TransportEquipment[1]';TARGET=EQUIPMENT+'/containerIdentificationNumber[1]';COLLECTION=CON+'/TransportEquipment/containerIdentificationNumber'
def equipment(number='SYN-CONT-01',sequence='1'):
 children=[node('sequenceNumber',text=sequence),node('numberOfSeals',text='0')]
 if number is not None:children.insert(1,node('containerIdentificationNumber',text=number))
 return node('TransportEquipment',children=children)
def fixture(indicator='1',numbers=('SYN-CONT-01',)):
 t=base('A',indicator);con=at(t,CON);con['children']=[c for c in con['children'] if c['tag']!='TransportEquipment'];con['children'] += [equipment(v,str(i)) for i,v in enumerate(numbers,1)];return t
def only(r):return [i for i in r['issues'] if i.get('kind')=='conditional' and i.get('rules')==['R753LT']],[c for c in r['field_conditions'] if c['rules']==['R753LT']]
class TestContainerNumberRequirement(unittest.TestCase):
 def public(self,t):
  b=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,b);assert_ex_rule_coverage(self, r);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete']);return r
 def direct(self,t,spec=SPEC,**kw):
  b=copy.deepcopy(t);ii,cc,_=validate_conditions(spec,t,**kw);self.assertEqual(t,b);return only(dict(issues=ii,field_conditions=cc))
 def check(self,t,statuses,errors):
  r=self.public(t);ii,cc=only(r);self.assertEqual([c['status'] for c in cc],statuses);self.assertEqual(len(ii),errors);self.assertTrue(all(c['source_pages']==[457] for c in cc));return r
 def test_zero_prohibits_each_used_number(self):self.check(fixture('0',('SYN-A','SYN-B')),['prohibited','prohibited'],2)
 def test_zero_absent_numbers_never_requires_equipment(self):
  for nums in [(),(None,)]:self.check(fixture('0',nums),['prohibited'],0)
 def test_one_valid_number_satisfies_own_collection(self):self.check(fixture(),['constraint','required'],0)
 def test_one_no_equipment_or_no_number_reports_collection_missing(self):
  for nums in [(),(None,)]:self.check(fixture('1',nums),['constraint','required'],1)
 def test_bad_nonblank_number_not_a_valid_witness(self):
  r=self.check(fixture('1',('X'*18,)),['constraint','required'],2);self.assertTrue(any(i.get('kind')!='conditional' and i['path']==TARGET for i in r['issues']))
 def test_zero_invalid_nonblank_still_prohibited_plus_content(self):self.check(fixture('0',('X'*18,)),['prohibited'],2)
 def test_one_valid_and_bad_sibling_content_stays_independent(self):self.check(fixture('1',('X'*18,'SYN-GOOD')),['constraint','constraint','required'],1)
 def test_XML_whitespace_collapsed_source_preserves_raw_text(self):
  for value in [' 0 ','\t0\r\n']:self.check(fixture(value),['prohibited'],1)
  for value in [' 1 ','\t1\r\n']:self.check(fixture(value),['constraint','required'],0)
 def test_unknown_missing_blank_boolean_words_not_ELSE(self):
  for value in [None,'',' ','true','false','2','01','\u00a01']:
   r=self.check(fixture(value),['pending','pending'],0);self.assertTrue(all('/TransportEquipment' in c['path'] for c in only(r)[1]));self.assertFalse(any(c['path'].endswith('/TransportEquipment[1]') and c['status']=='prohibited' and c['rules']==['R753LT'] for c in r['field_conditions']))
 def test_empty_and_allblank_groups_remain_pending(self):
  for g in [node('TransportEquipment'),node('TransportEquipment',children=[node('containerIdentificationNumber',text=' '),node('sequenceNumber',text=''),node('numberOfSeals',text='')])]:
   for value in ['0','1']:
    t=fixture(value,());at(t,CON)['children'].append(g);ii,cc=only(self.public(t));self.assertTrue(all(c['status']=='pending' for c in cc));self.assertFalse(any('trūksta bent' in i['message'] or 'deklaruoti negalima' in i['message'] for i in ii))
 def test_blank_number_content_separate_and_not_true_witness(self):
  for value in ['', ' ','\t']:
   self.check(fixture('1',(value,)),['pending','required'],2);self.check(fixture('0',(value,)),['pending'],1)
 def test_other_equipment_fields_and17CMP_unavailable_not_blockers(self):
  t=fixture();at(t,EQUIPMENT+'/numberOfSeals[1]')['text']='bad';self.check(t,['constraint','required'],0)
  self.assertEqual([c['status'] for c in self.direct(fixture(),unavailable_lists=['17CMP','snapshot'])[1]],['constraint','required'])
  at(t,'Declaration/additionalDeclarationType[1]')['text']='U';self.check(t,['constraint','required'],0)
 def test_duplicate_sources_or_targets_and_wrong_shapes_pending422(self):
  for kind in ['source','number','con','ship','unknown','leaf','group']:
   t=fixture('0');con=at(t,CON);eq=at(t,EQUIPMENT)
   if kind=='source':con['children'].append(node('containerIndicator',text='1'))
   elif kind=='number':eq['children'].append(node('containerIdentificationNumber',text='SYN-B'))
   elif kind=='con':at(t,SHIP)['children'].append(copy.deepcopy(at(fixture('1'),CON)))
   elif kind=='ship':t['children'].append(copy.deepcopy(at(fixture('1'),SHIP)))
   elif kind=='unknown':eq['children'].append(node('syntheticUnknown',text='SYN'))
   elif kind=='leaf':at(t,TARGET)['children']=[node('syntheticUnknown',text='SYN')]
   else:eq['text']='SYN'
   ii,cc=self.direct(t);self.assertEqual(ii,[]);self.assertTrue(all(c['status']=='pending' for c in cc))
   with self.assertRaises(HTTPException) as ex:self.public(t)
   self.assertEqual(ex.exception.status_code,422)
 def test_profile_and_rule_guards_and_no_cross_group_substitution(self):
  for path,key,v in [('Declaration/GoodsShipment/Consignment/TransportEquipment','max',10000),('Declaration/GoodsShipment/Consignment/TransportEquipment/containerIdentificationNumber','facets',{'base':'string','maxLength':'35'}),('Declaration/GoodsShipment/Consignment/containerIndicator','facets',{'base':'boolean'})]:
   s=copy.deepcopy(SPEC);n=s['tree']
   for tag in path.split('/')[1:]:n=next(c for c in n['children'] if c['tag']==tag)
   n[key]=v;self.assertTrue(all(c['status']=='pending' for c in self.direct(fixture(),s)[1]))
  s=copy.deepcopy(SPEC);s['rules']['R753LT']='synthetic wrongformula';self.assertTrue(all(c['status']=='pending' for c in self.direct(fixture(),s)[1]))
 def test_number_exact_type_bounds_and_native_content_diagnostics(self):
  for value in ['A','AB','A'*17,'A B']:self.check(fixture('1',(value,)),['constraint','required'],0)
  for value in ['A'*18,'\n']:self.check(fixture('1',(value,)),['constraint' if value.strip() else 'pending','required'],2)
 def test_one_to_zero_and_two_exact_response_restores(self):
  t=fixture();b=copy.deepcopy(t);r=self.check(t,['constraint','required'],0);at(t,SOURCE)['text']='0';self.check(t,['prohibited'],1);t=copy.deepcopy(b);self.assertEqual(self.public(t),r);at(t,SOURCE)['text']='0';self.check(t,['prohibited'],1);t=copy.deepcopy(b);self.assertEqual(self.public(t),r)
 def test_nonblank_pattern_and_XML_illegal_characters_are_content_errors(self):
  for value in ['A\nB','A\x00B','A\x01B']:
   self.check(fixture('1',(value,)),['constraint','required'],2)
   self.check(fixture('0',(value,)),['prohibited'],2)
