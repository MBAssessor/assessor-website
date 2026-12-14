"""R774 correspondence of declared types only; no R773/TP requiredness."""
import copy
import unittest
from datetime import date
from unittest.mock import patch
from fastapi import HTTPException
from app.services.customs_forms import inspect
from app.services.ex_conditional_validation import validate_conditions
from test_ex_conditional_validation import SPEC, CON
from test_ex_departure_conditions import example, content, cons
from test_ex_seal_conditions import rows, leaf

TYPE = CON + '/DepartureTransportMeans[1]/typeOfIdentification[1]'

def document(mode='3', types=('30',)):
    t = example(mode=mode, groups=tuple(content(str(i)) for i in range(1, len(types)+1)))
    for group, value in zip(rows(cons(t), 'DepartureTransportMeans'), types):
        leaf(group, 'typeOfIdentification', value)
    return t

class TestTransportIdentification(unittest.TestCase):
    def direct(self, t, **kwargs):
        before = copy.deepcopy(t)
        ii, cc, coverage = validate_conditions(SPEC, t, **kwargs)
        self.assertEqual(t, before)
        self.assertFalse(coverage['complete'])
        return [i for i in ii if i['rules']==['R774LT']], [c for c in cc if c['rules']==['R774LT']]

    def public(self, t):
        before = copy.deepcopy(t)
        r = inspect(SPEC['id'], t)
        self.assertEqual(t, before)
        self.assertFalse(r['business_rules_checked'])
        self.assertFalse(r['ready_for_submission'])
        self.assertFalse(r['conditional_checks']['complete'])
        return [i for i in r['issues'] if i.get('kind')=='conditional' and i['rules']==['R774LT']], [c for c in r['field_conditions'] if c['rules']==['R774LT']]

    def test_all_dated_active_matching_types(self):
        for mode in ['1','2','3','4','8']:
            for suffix in ['0','1']:
                with self.subTest(mode=mode,suffix=suffix):
                    ii, cc = self.public(document(mode, (mode+suffix,)))
                    self.assertEqual(ii, [])
                    self.assertEqual(cc[0]['status'], 'constraint')
                    self.assertEqual(cc[0]['source_pages'], [464])

    def test_each_applicable_mode_mismatch(self):
        for mode in ['1','2','3','4','8']:
            code = '30' if mode!='3' else '20'
            ii, cc = self.public(document(mode, (code,)))
            self.assertEqual([i['path'] for i in ii], [TYPE])
            self.assertEqual(cc[0]['status'], 'constraint')
            self.assertEqual(ii[0]['source_pages'], [464])

    def test_every_declared_row_has_its_own_index(self):
        ii, cc = self.public(document(types=('30','20','31','80')))
        self.assertEqual([i['path'] for i in ii], [TYPE.replace('Means[1]','Means[2]'), TYPE.replace('Means[1]','Means[4]')])
        self.assertEqual([c['path'] for c in cc], [TYPE.replace('Means[1]',f'Means[{i}]') for i in range(1,5)])
        self.assertTrue(all(c['status']=='constraint' for c in cc))

    def test_known_non_applicable_modes_no_correspondence_constraint(self):
        for mode in ['5','7','9']:
            for value in ['30', 'Q', ' 30 ', None]:
                ii, cc = self.public(document(mode, (value,)))
                self.assertEqual(ii, [])
                self.assertEqual(cc[0]['status'], 'optional')

    def test_undeclared_type_never_adds_requiredness_or_known_code(self):
        for mode in ['3', None, 'Q']:
            for value in [None, '', ' \t\r\n']:
                ii, cc = self.public(document(mode, (value,)))
                self.assertEqual(ii, [])
                self.assertEqual(cc[0]['status'], 'optional')
                self.assertIn('privalomumas čia nevertinamas', cc[0]['reason'])

    def test_missing_or_blank_mode_with_declared_type_pending(self):
        for mode in [None, '', ' \t\r\n']:
            ii, cc = self.public(document(mode))
            self.assertEqual(ii, [])
            self.assertEqual(cc[0]['status'], 'pending')

    def test_invalid_padded_mode_never_compared(self):
        for mode in ['Q','6','33',' 3 ','٣']:
            ii, cc = self.public(document(mode))
            self.assertEqual(ii, [])
            self.assertEqual(cc[0]['status'], 'pending')

    def test_invalid_padded_identification_never_known(self):
        for value in ['Q','32','3','030',' 30 ','٣٠']:
            ii, cc = self.public(document(types=(value,)))
            self.assertEqual(ii, [])
            self.assertEqual(cc[0]['status'], 'pending')

    def test_unavailable_and_existing_diagnostics_guard_each_row(self):
        for unavailable in [['465COM'],['467COM'],['snapshot']]:
            ii, cc = self.direct(document(types=('30','20')), unavailable_lists=unavailable)
            self.assertEqual(ii, [])
            self.assertEqual([c['status'] for c in cc], ['pending','pending'])
        ii, cc = self.direct(document(types=('30','20')), existing_issues=[{'path':TYPE.replace('Means[1]','Means[2]')}])
        self.assertEqual(ii, [])
        self.assertEqual([c['status'] for c in cc], ['constraint','pending'])

    def test_duplicate_dependencies_direct_unknown_public_structural_rejection(self):
        for tag in ['inlandModeOfTransport','typeOfIdentification']:
            t = document()
            node = cons(t) if tag=='inlandModeOfTransport' else rows(cons(t),'DepartureTransportMeans')[0]
            node['children'].append(copy.deepcopy(rows(node,tag)[0]))
            ii, cc = self.direct(t)
            self.assertEqual(ii, [])
            self.assertEqual(cc[0]['status'],'pending')
            with self.assertRaises(HTTPException) as raised: inspect(SPEC['id'],t)
            self.assertEqual(raised.exception.status_code,422)
        t = document();second=copy.deepcopy(cons(t));leaf(second,'inlandModeOfTransport','2');rows(t,'GoodsShipment')[0]['children'].append(second)
        ii, cc = self.direct(t)
        self.assertEqual([c['status'] for c in cc],['constraint','constraint'])
        self.assertEqual([i['path'] for i in ii],[TYPE.replace('Consignment[1]','Consignment[2]')])

    def test_no_groups_empty_groups_and_neighbor_rules_separate(self):
        self.assertEqual(self.public(document(types=())), ([],[]))
        t = example(mode='3',groups=([],));ii,cc=self.public(t)
        self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],'optional')
        report=inspect(SPEC['id'],t)
        self.assertTrue(any(i['path'].endswith('/identificationNumber') for i in report['issues']))
        for rule in ['R772LT','R775LT']:self.assertNotIn(rule,report['conditional_checks']['rules'])
        for rule in ['R773LT','R777LT']:
            self.assertTrue(any(c['rules']==[rule] and c['status']=='pending' for c in report['field_conditions']))

    def test_dated_classifier_boundaries_are_lookup_assumptions_not_tp(self):
        for mode,code,first in [('3','30',date(2026,5,29)),('2','20',date(2026,3,28))]:
            for day,status in [(date.fromordinal(first.toordinal()-1),'pending'),(first,'constraint')]:
                class LookupDate(date):
                    @classmethod
                    def today(cls):return day
                with patch('app.services.customs_code_validation.date',LookupDate):
                    ii,cc=self.public(document(mode,(code,)))
                self.assertEqual(ii,[]);self.assertEqual(cc[0]['status'],status)

    def test_whole_raw_tree_and_reports_restore_twice_other_profile_unchanged(self):
        t=document(types=('30','20'));before=copy.deepcopy(t);report=inspect(SPEC['id'],t)
        group=rows(cons(t),'DepartureTransportMeans')[1];leaf(group,'typeOfIdentification','31')
        self.assertNotEqual(inspect(SPEC['id'],t),report)
        leaf(group,'typeOfIdentification','20')
        self.assertEqual(t,before);self.assertEqual(inspect(SPEC['id'],t),report);self.assertEqual(inspect(SPEC['id'],t),report)
        self.assertEqual(validate_conditions({'id':'other'},t),([],[],{'rules':[],'complete':False,'pending_fields':0}))
