"""R641 declaration holder presence; item applicability remains unconfirmed."""
import copy
import unittest
from datetime import date
from unittest.mock import patch
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from test_ex_conditional_validation import SPEC
from test_ex_reference_target_conditions import sample, item
from test_ex_seal_conditions import rows, leaf

ROOT='Declaration';ITEM=ROOT+'/GoodsShipment[1]/GoodsItem[1]'
def auth(code='C626',holder=None,sequence='1'):
    children=[{'tag':'sequenceNumber','text':sequence,'children':[]}]
    if code is not None:children.append({'tag':'type','text':code,'children':[]})
    children.append({'tag':'referenceNumber','text':'SYN-AUTH-'+sequence,'children':[]})
    if holder is not None:children.append({'tag':'holderOfAuthorisation','text':holder,'children':[]})
    return {'tag':'Authorisation','text':'','children':children}
def document(code='C626',holder=None):
    t=sample(('1',));t['children'].append(auth(code,holder));item(t)['children'].append(auth(code,holder));return t
def path(parent=ROOT,i=1):return parent+f'/Authorisation[{i}]/holderOfAuthorisation[1]'

class TestAuthorisationHolder(unittest.TestCase):
    def direct(self,t,**kwargs):
        before=copy.deepcopy(t);ii,cc,cov=validate_conditions(SPEC,t,**kwargs);self.assertEqual(t,before);self.assertFalse(cov['complete'])
        return [i for i in ii if i['rules']==['R641LT']],[c for c in cc if c['rules']==['R641LT']]
    def public(self,t):
        before=copy.deepcopy(t);r=inspect(SPEC['id'],t);self.assertEqual(t,before);self.assertFalse(r['business_rules_checked']);self.assertFalse(r['ready_for_submission']);self.assertFalse(r['conditional_checks']['complete'])
        return [i for i in r['issues'] if i.get('kind')=='conditional' and i['rules']==['R641LT']],[c for c in r['field_conditions'] if c['rules']==['R641LT']]
    def test_both_required_header_types_item_level_remains_pending(self):
        for code in ['C626','C627']:
            for holder,errors in [(None,1),('LTSYNTHETIC0001',0)]:
                ii,cc=self.public(document(code,holder));self.assertEqual(len(ii),errors);self.assertEqual([c['status'] for c in cc],['required','pending']);self.assertTrue(all(c['source_pages']==[432] for c in cc))
    def test_other_known_root_types_optional_never_prohibited(self):
        for code in ['C019','C501','D019','N990']:
            for holder in [None,'LTSYNTHETIC0001']:
                t=document()
                a=rows(t,'Authorisation')[0];leaf(a,'type',code);leaf(a,'holderOfAuthorisation',holder)
                ii,cc=self.public(t);self.assertEqual(cc[0]['status'],'optional');self.assertEqual([i['path'] for i in ii],[])
    def test_absent_and_empty_groups_do_not_create_holder_requirement(self):
        self.assertEqual(self.public(sample(('1',))),([],[]))
        t=sample(('1',));t['children'].append({'tag':'Authorisation','text':'','children':[]});ii,cc=self.public(t);self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'pending')
    def test_missing_blank_invalid_padded_lowercase_types_never_known(self):
        for code in [None,'',' ','Q','C6',' C626','C626 ','c626']:
            ii,cc=self.public(document(code));self.assertEqual(ii,[]);self.assertEqual([c['status'] for c in cc],['pending','pending'])
    def test_item_applicability_pending_despite_known_or_unknown_type(self):
        t=document('C501');ii,cc=self.public(t);self.assertEqual(ii,[]);self.assertEqual([c['status'] for c in cc],['optional','pending'])
    def test_missing_blank_holder_required_separate_from_content(self):
        for holder in [None,'',' \t\r\n']:
            ii,cc=self.public(document(holder=holder));self.assertEqual([i['path'] for i in ii],[path()]);self.assertEqual([c['status'] for c in cc],['required','pending'])
    def test_nonblank_invalid_content_not_reported_as_missing_or_mpr_pass(self):
        t=document(holder='LTSYNTHETIC-HOLDER-TOO-LONG');ii,cc=self.public(t);self.assertEqual(ii,[]);self.assertEqual([c['status'] for c in cc],['required','pending'])
        r=inspect(SPEC['id'],t);self.assertTrue(any(i.get('kind')!='conditional' and 'holderOfAuthorisation' in i['path'] for i in r['issues']));self.assertFalse(r['business_rules_checked'])
    def test_unavailable_lists_are_level_specific(self):
        for unavailable,statuses in [(['412COM'],['pending','pending']),(['486COM'],['required','pending']),(['snapshot'],['pending','pending'])]:
            ii,cc=self.direct(document(),unavailable_lists=unavailable);self.assertEqual([c['status'] for c in cc],statuses);self.assertEqual(len(ii),statuses.count('required'))
    def test_duplicate_type_direct_pending_public_structural_rejection(self):
        t=document();a=rows(t,'Authorisation')[0];a['children'].append({'tag':'type','text':'C501','children':[]});ii,cc=self.direct(t);self.assertEqual([c['status'] for c in cc],['pending','pending']);self.assertEqual([i['path'] for i in ii],[])
        with self.assertRaises(HTTPException) as raised:inspect(SPEC['id'],t)
        self.assertEqual(raised.exception.status_code,422)
    def test_duplicate_holder_unknown_presence_not_first_leaf_assumption(self):
        for declaration_level in [True,False]:
            t=document(holder='');a=rows(t if declaration_level else item(t),'Authorisation')[0];a['children'].append({'tag':'holderOfAuthorisation','text':'LTSYNTHETIC0001','children':[]});ii,cc=self.direct(t)
            self.assertEqual([c['status'] for c in cc],['pending' if declaration_level else 'required','pending']);self.assertEqual([i['path'] for i in ii],[] if declaration_level else [path()])
            with self.assertRaises(HTTPException) as raised:inspect(SPEC['id'],t)
            self.assertEqual(raised.exception.status_code,422)
    def test_all_level_and_repeated_indices_remain_distinct(self):
        t=sample(('1','2'));t['children'].extend([auth('C626',None,'1'),auth('C501',None,'2')]);item(t,0)['children'].extend([auth('C627',None,'1'),auth('C626','LTSYNTHETIC0001','2')]);item(t,1)['children'].append(auth())
        ii,cc=self.public(t);p2=ITEM.replace('GoodsItem[1]','GoodsItem[2]');self.assertEqual([c['path'] for c in cc],[path(),path(ROOT,2),path(ITEM),path(ITEM,2),path(p2)]);self.assertEqual([i['path'] for i in ii],[path()])
    def test_classifier_start_date_is_lookup_assumption_not_new_policy(self):
        for day,status in [(date(2026,5,18),'pending'),(date(2026,5,19),'required')]:
            class LookupDate(date):
                @classmethod
                def today(cls):return day
            with patch('app.services.customs_code_validation.date',LookupDate):ii,cc=self.public(document())
            self.assertEqual([c['status'] for c in cc],[status,'pending']);self.assertEqual(len(ii),1 if status=='required' else 0)
    def test_existing_invalid_diagnostic_raw_and_whole_report_double_restore(self):
        t=document();ii,cc=self.direct(t,existing_issues=[{'path':ROOT+'/Authorisation[1]/type[1]'}]);self.assertEqual([c['status'] for c in cc],['pending','pending']);self.assertEqual([i['path'] for i in ii],[])
        before=copy.deepcopy(t);report=inspect(SPEC['id'],t);a=rows(t,'Authorisation')[0];leaf(a,'holderOfAuthorisation',' LTSYNTHETIC0001 ');self.assertNotEqual(inspect(SPEC['id'],t),report);leaf(a,'holderOfAuthorisation',None)
        self.assertEqual(t,before);self.assertEqual(inspect(SPEC['id'],t),report);self.assertEqual(inspect(SPEC['id'],t),report)
        self.assertEqual(validate_conditions({'id':'other'},t),([],[],{'rules':[],'complete':False,'pending_fields':0}))
