import unittest
from copy import deepcopy
from unittest.mock import patch
from app.services.customs_forms import profile,inspect
from app.services.ex_shipment_completeness import validate_shipment_completeness as validate

def leaf(t,v):return {'tag':t,'text':v,'children':[]}
def group(t,*children):return {'tag':t,'text':'','children':list(children)}
def sample():return group('Declaration',leaf('declarationType','EX'),leaf('additionalDeclarationType','A'),leaf('security','2'),group('GoodsShipment',group('Consignment',leaf('modeOfTransportAtBorder','3'),group('DepartureTransportMeans',leaf('identificationNumber','SYNTHETIC'))),group('GoodsItem',group('Procedure',leaf('requestedProcedure','10'),leaf('previousProcedure','00')))))

class ShipmentCompletenessTests(unittest.TestCase):
    def run_check(self,tree=None,**kw):
        spec=profile('ex-ie515-3.10')
        with patch('app.services.ex_shipment_completeness.dated_lists',return_value=({'446COM':{'10','76'},'445COM':{'00'},'465COM':{'2','3','5','7'}},[])):
            return validate(spec,tree or sample(),on='2026-11-02',**kw)
    def test_ordinary_missing_fields_are_not_optional(self):
        tree=sample();before=deepcopy(tree);issues,conditions,_=self.run_check(tree)
        for tag in ['countryOfExport','countryOfDestination','natureOfTransaction','containerIndicator','nationality','ActiveBorderTransportMeans']:
            self.assertTrue(any(i['path'].endswith('/'+tag+'[1]') for i in issues),tag)
        self.assertEqual(tree,before)
    def test_header_values_satisfy_items_and_parallel_item_is_rejected(self):
        t=sample();s=t['children'][-1];s['children'] += [leaf('countryOfExport','LT'),leaf('countryOfDestination','UZ'),leaf('natureOfTransaction','11')]
        issues,conditions,_=self.run_check(t)
        self.assertFalse(any(i['path'].endswith('/countryOfExport[1]') for i in issues))
        s['children'][1]['children'].append(leaf('countryOfExport','LT'))
        self.assertTrue(any('pildyti negalima' in i['message'] for i in self.run_check(t)[0]))
    def test_simplified_warehouse_and_D_exceptions(self):
        t=sample();t['children'][1]['text']='C';conditions=self.run_check(t)[1]
        for tag in ['containerIndicator','natureOfTransaction']:
            self.assertTrue(any(c['path'].endswith('/'+tag+'[1]') and c['status']=='prohibited' for c in conditions))
        t['children'][1]['text']='D';conditions=self.run_check(t)[1]
        self.assertTrue(any(c['path'].endswith('/containerIndicator[1]') and c['status']=='optional' for c in conditions))
    def test_unknown_phase_and_dependencies_require_review(self):
        _,conditions,_=self.run_check(transition_end=None)
        self.assertTrue(any(c['status']=='pending' and c['path'].endswith('/countryOfExport[1]') for c in conditions))
        t=sample();t['children'][-1]['children'][1]['children'][0]['children'][0]['text']='99'
        self.assertTrue(any(c['status']=='pending' and 'ActiveBorder' in c['path'] for c in self.run_check(t)[1]))
    def test_pre_transition_is_not_post_transition(self):
        _,conditions,_=self.run_check(transition_end='2027-01-01')
        self.assertTrue(any(c['path'].endswith('/nationality[1]') and c['status']=='optional' for c in conditions))
    def test_uniform_item_values_need_header(self):
        t=sample();t['children'][-1]['children'][1]['children'].append(leaf('countryOfExport','LT'))
        self.assertTrue(any(i['rules']==['R739LT'] for i in self.run_check(t)[0]))
    def test_full_inspector_connects_new_rules(self):
        from app.services.customs_forms import blank
        spec=profile('ex-ie515-3.10');t=blank(spec['tree'])
        # A real catalog tree still preserves all existing inspection APIs.
        r=inspect(spec['id'],t)
        self.assertIn('R752LT',r['conditional_checks']['rules'])
        self.assertFalse(r['ready_for_submission'])
    def test_real_dated_classifiers_resolve_ordinary_procedures(self):
        issues,conditions,_=validate(profile('ex-ie515-3.10'),sample(),on='2026-11-02')
        self.assertTrue(any(i['rules']==['R779LT'] for i in issues))
        self.assertTrue(any(i['rules']==['R736LT'] for i in issues))
