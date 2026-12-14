import copy
import unittest
from unittest.mock import patch
from app.services.customs_forms import blank, inspect, profile
from app.services.ex_conditional_validation import validate_conditions, PAGES

SPEC = profile('ex-ie515-3.10')
ROOT = 'Declaration'
SHIP = ROOT + '/GoodsShipment[1]'
CON = SHIP + '/Consignment[1]'
TERMS = SHIP + '/DeliveryTerms[1]'


def put(tree, path, value):
    node, schema = tree, SPEC['tree']
    for tag in path.split('/'):
        schema = next(c for c in schema['children'] if c['tag'] == tag)
        found = next((c for c in node['children'] if c['tag'] == tag), None)
        if found is None:
            found = blank(schema)
            node['children'].append(found)
        node = found
    node['text'] = value


def document(dt='EX', additional='A', procedures=('10',), offices=('LTVC0100', 'LTKA1000')):
    tree = blank(SPEC['tree'])
    put(tree, 'declarationType', dt)
    put(tree, 'additionalDeclarationType', additional)
    put(tree, 'CustomsOfficeOfPresentation/referenceNumber', offices[0])
    put(tree, 'CustomsOfficeOfExit/referenceNumber', offices[1])
    shipment = next(c for c in tree['children'] if c['tag'] == 'GoodsShipment')
    shipment_schema = next(c for c in SPEC['tree']['children'] if c['tag'] == 'GoodsShipment')
    goods_schema = next(c for c in shipment_schema['children'] if c['tag'] == 'GoodsItem')
    shipment['children'] = [c for c in shipment['children'] if c['tag'] != 'GoodsItem']
    for proc in procedures:
        goods = blank(goods_schema)
        procedure = next(c for c in goods['children'] if c['tag'] == 'Procedure')
        next(c for c in procedure['children'] if c['tag'] == 'requestedProcedure')['text'] = proc
        shipment['children'].append(goods)
    return tree


class TestExConditions(unittest.TestCase):
    def check(self, tree, **kwargs):
        before = copy.deepcopy(tree)
        issues, conditions, coverage = validate_conditions(SPEC, tree, **kwargs)
        self.assertEqual(tree, before)
        self.assertFalse(coverage['complete'])
        return issues, {c['path']: c for c in conditions}, coverage

    def test_security_and_missing_or_invalid_dependency(self):
        for dt, status in [('EX', 'required'), ('CO', 'prohibited'), ('', 'pending')]:
            with self.subTest(dt=dt):
                tree = document(dt=dt)
                if dt == 'CO':
                    put(tree, 'security', '2')
                issues, conditions, _ = self.check(tree)
                self.assertEqual(conditions[ROOT + '/security[1]']['status'], status)
                self.assertEqual(any(i['rules'] == ['R724LT'] for i in issues), bool(dt))
        _, conditions, _ = self.check(document(dt='ZZ'), existing_issues=[{'path': ROOT + '/declarationType[1]'}])
        self.assertEqual(conditions[ROOT + '/security[1]']['status'], 'pending')
        _, conditions, _ = self.check(document(), unavailable_lists=['426COM'])
        self.assertEqual(conditions[ROOT + '/security[1]']['status'], 'pending')

    def test_invoice_zero_currency_and_exchange_rate(self):
        for amount in ['0', '0.00', '12.50']:
            tree = document()
            put(tree, 'totalAmountInvoiced', amount)
            issues, conditions, _ = self.check(tree)
            self.assertEqual(conditions[ROOT + '/invoiceCurrency[1]']['status'], 'required')
            self.assertTrue(any(i['rules'] == ['R725LT'] for i in issues))
        tree = document()
        put(tree, 'exchangeRate', '1.05')
        issues, _, _ = self.check(tree)
        self.assertTrue(any(i['rules'] == ['R726LT'] for i in issues))
        put(tree, 'invoiceCurrency', 'EUR')
        issues, conditions, _ = self.check(tree)
        self.assertEqual(conditions[ROOT + '/exchangeRate[1]']['status'], 'optional')
        self.assertTrue(any(i['rules'] == ['R725LT'] for i in issues))
        put(tree, 'totalAmountInvoiced', '0')
        self.assertFalse(any(i['rules'][0] in ['R725LT', 'R726LT'] for i in self.check(tree)[0]))

    def test_delivery_xxx_requires_explanation_only(self):
        tree = document()
        put(tree, 'GoodsShipment/DeliveryTerms/incotermCode', 'XXX')
        issues, conditions, _ = self.check(tree)
        self.assertEqual([i['path'] for i in issues if i['rules'] == ['R746LT']], [TERMS + '/text[1]'])
        self.assertEqual(conditions[TERMS + '/country[1]']['status'], 'optional')
        put(tree, 'GoodsShipment/DeliveryTerms/text', 'Sutarta individualiai')
        self.assertFalse(any(i['rules'] == ['R746LT'] for i in self.check(tree)[0]))

    def test_delivery_alternatives_not_both_required_or_exclusive(self):
        for data in [{'unLocode': 'LTVNO'}, {'country': 'LT', 'location': 'Vilnius'},
                     {'unLocode': 'LTVNO', 'country': 'LT', 'location': 'Vilnius'}]:
            with self.subTest(data=data):
                tree = document()
                put(tree, 'GoodsShipment/DeliveryTerms/incotermCode', 'FCA')
                for tag, v in data.items():
                    put(tree, 'GoodsShipment/DeliveryTerms/' + tag, v)
                self.assertFalse(any(i['rules'] == ['R746LT'] for i in self.check(tree)[0]))
                put(tree, 'GoodsShipment/DeliveryTerms/text', 'Netinkamas tekstas')
                self.assertEqual([i['path'] for i in self.check(tree)[0] if i['rules'] == ['R746LT']], [TERMS + '/text[1]'])

    def test_delivery_missing_alternative_targets_correct_field(self):
        for data, target in [({}, 'unLocode'), ({'country': 'LT'}, 'location'), ({'location': 'Vilnius'}, 'country')]:
            tree = document()
            put(tree, 'GoodsShipment/DeliveryTerms/incotermCode', 'FCA')
            for tag, v in data.items():
                put(tree, 'GoodsShipment/DeliveryTerms/' + tag, v)
            self.assertEqual([i['path'] for i in self.check(tree)[0] if i['rules'] == ['R746LT']], [TERMS + '/' + target + '[1]'])

    def test_delivery_absent_or_unknown_incoterm_not_invented(self):
        tree = document()
        self.assertFalse(any(i['rules']==['R746LT'] for i in self.check(tree)[0]))
        self.assertTrue(all(c['status']=='pending' for p,c in self.check(tree)[1].items() if TERMS in p and c['rules']==['R746LT']))
        put(tree, 'GoodsShipment/DeliveryTerms/text', 'Dar pildoma')
        issues, conditions, _ = self.check(tree)
        self.assertFalse(any(i['rules'] == ['R746LT'] for i in issues))
        self.assertEqual(conditions[TERMS + '/text[1]']['status'], 'pending')
        put(tree, 'GoodsShipment/DeliveryTerms/incotermCode', 'BAD')
        _, conditions, _ = self.check(tree, existing_issues=[{'path': TERMS + '/incotermCode[1]'}])
        self.assertEqual(conditions[TERMS + '/text[1]']['status'], 'pending')

    def test_border_and_inland_procedure_matrix(self):
        for dt, procs, border, inland in [
            ('EX', ('10',), 'required', 'required'),
            ('CO', ('10', '10'), 'optional', 'prohibited'),
            ('CO', ('76', '77'), 'optional', 'optional'),
            ('CO', ('10', '76'), 'optional', 'required'),
            ('CO', ('10', '21'), 'required', 'required'),
            ('CO', ('10', ''), 'pending', 'pending'),
            ('CO', (), 'pending', 'pending'),
        ]:
            with self.subTest(dt=dt, procs=procs):
                _, c, _ = self.check(document(dt=dt, procedures=procs))
                self.assertEqual(c[CON + '/modeOfTransportAtBorder[1]']['status'], border)
                self.assertEqual(c[CON + '/inlandModeOfTransport[1]']['status'], inland)

    def test_simplified_forbids_both_modes_but_retains_values(self):
        for additional in ['B', 'C', 'E', 'F']:
            tree = document(additional=additional)
            for tag in ['modeOfTransportAtBorder', 'inlandModeOfTransport']:
                put(tree, 'GoodsShipment/Consignment/' + tag, '3')
            issues, c, _ = self.check(tree)
            for rule in ['R754LT', 'R755LT']:
                self.assertTrue(any(i['rules'] == [rule] for i in issues))
            self.assertEqual(c[CON + '/inlandModeOfTransport[1]']['status'], 'prohibited')

    def test_office_comparison_and_invalid_dependencies(self):
        for offices, expected in [(('LTVC0100', 'LTVC0100'), 'prohibited'), (('', ''), 'pending'),
                                  (('LTVC0100', ''), 'pending')]:
            _, c, _ = self.check(document(offices=offices))
            self.assertEqual(c[CON + '/inlandModeOfTransport[1]']['status'], expected)
        _, c, _ = self.check(document(), existing_issues=[{'path': ROOT + '/CustomsOfficeOfExit[1]/referenceNumber[1]'}])
        self.assertEqual(c[CON + '/inlandModeOfTransport[1]']['status'], 'pending')
        _, c, _ = self.check(document(additional=''))
        self.assertEqual(c[CON + '/modeOfTransportAtBorder[1]']['status'], 'pending')

    def test_national_prohibitions_include_each_deferred_group(self):
        tree = document()
        put(tree, 'internalCurrencyUnit', 'EUR')
        put(tree, 'DeferredPayments/deferredPayment', 'REF-1')
        group = next(c for c in tree['children'] if c['tag'] == 'DeferredPayments')
        tree['children'].append(copy.deepcopy(group))
        issues, c, _ = self.check(tree)
        self.assertEqual({i['path'] for i in issues if i['rules'] == ['R967LT']},
                         {ROOT + '/internalCurrencyUnit[1]', ROOT + '/DeferredPayments[1]', ROOT + '/DeferredPayments[2]'})
        self.assertEqual(c[ROOT + '/DeferredPayments']['status'], 'prohibited')

    def test_other_profiles_unchanged_and_scope_honest(self):
        for fid in ['im-ie415-3.10', 'tr-cc015c-4.00']:
            spec = profile(fid)
            issues, conditions, coverage = validate_conditions(spec, blank(spec['tree']))
            self.assertEqual((issues, conditions, coverage['rules']), ([], [], []))
        issues, c, coverage = self.check(document())
        self.assertEqual(set(coverage['rules']), set(PAGES))
        self.assertTrue(all(i['source_pages'] == PAGES[i['rules'][0]] for i in issues))

    def test_public_inspect_combines_checks_and_keeps_draft_contract(self):
        tree = document(dt='ZZ')
        report = inspect(SPEC['id'], tree)
        self.assertFalse(report['business_rules_checked'])
        self.assertFalse(report['ready_for_submission'])
        self.assertTrue(any('Kodas ZZ' in i['message'] for i in report['issues']))
        condition = next(c for c in report['field_conditions'] if c['path'] == ROOT + '/security[1]')
        self.assertEqual(condition['status'], 'pending')
        with patch('app.services.customs_code_validation.BASE', __import__('pathlib').Path('/missing-classifiers')):
            report = inspect(SPEC['id'], document())
        self.assertEqual(next(c for c in report['field_conditions'] if c['path'] == ROOT + '/security[1]')['status'], 'pending')


if __name__ == '__main__':
    unittest.main()
