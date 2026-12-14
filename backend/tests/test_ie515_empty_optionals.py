"""XML absence is allowed only for wholly empty, optional profile nodes."""
import copy
import unittest
import xml.etree.ElementTree as ET

from app.services.ie515_export import _emit, check_ie515_document
from app.services.customs_forms import profile
from app.services.ex_xsd_check import BASE
from test_ie515_export import dataset, build


def leaf(tag, value=''):
    return {'tag': tag, 'text': value, 'children': []}


class EmptyOptionalXml(unittest.TestCase):
    def test_profile_never_marks_xsd_required_element_optional(self):
        ns = {'x': 'http://www.w3.org/2001/XMLSchema'}
        types = {t.get('name'): t for t in ET.parse(BASE / 'IE515.xsd').getroot().findall('x:complexType', ns)}

        def compare(schema, type_name):
            elements = {e.get('name'): e for e in types[type_name].findall('x:sequence/x:element', ns)}
            for child in schema['children']:
                element = elements[child['tag']]
                if child['min'] == 0:
                    self.assertEqual(element.get('minOccurs', '1'), '0', child['path'])
                if child['children']:
                    compare(child, element.get('type'))
        compare(profile('ex-ie515-3.10')['tree'], 'DeclarationCT')

    def test_blank_optional_leaves_do_not_invalidate_complete_fixture(self):
        data = dataset()
        data['metadata']['declaration_template']['children'].extend([
            leaf('security'), leaf('internalCurrencyUnit'), leaf('exchangeRate'),
            leaf('dateAndTimeOfPresentationOfGoods')])
        before = copy.deepcopy(data)
        made = build(data)
        self.assertTrue(check_ie515_document(made['xml_text'])['valid'])
        self.assertEqual(data, before)
        self.assertNotIn('<security>', made['xml_text'])

    def test_required_empty_and_partial_optional_contact_remain_invalid(self):
        data = dataset()
        tree = data['metadata']['declaration_template']
        next(x for x in tree['children'] if x['tag'] == 'additionalDeclarationType')['text'] = ''
        declarant = next(x for x in tree['children'] if x['tag'] == 'Declarant')
        declarant['children'].append({'tag': 'ContactPerson', 'text': '', 'children': [
            leaf('sequenceNumber', '1'), leaf('name', 'TEST'), leaf('phoneNumber'), leaf('eMailAddress')]})
        made = build(data)
        report = check_ie515_document(made['xml_text'])
        self.assertFalse(report['valid'])
        self.assertIn('<additionalDeclarationType></additionalDeclarationType>', made['xml_text'])
        self.assertIn('<phoneNumber></phoneNumber>', made['xml_text'])

    def test_empty_optional_group_removed_without_dropping_filled_sibling(self):
        data = dataset()
        tree = data['metadata']['declaration_template']
        shipment = next(x for x in tree['children'] if x['tag'] == 'GoodsShipment')
        rows = [
            {'tag': 'PreviousDocument', 'text': '', 'children': [leaf('sequenceNumber'), leaf('type'), leaf('referenceNumber')]},
            {'tag': 'PreviousDocument', 'text': '', 'children': [leaf('sequenceNumber', '2'), leaf('type', 'NMRN'), leaf('referenceNumber', 'KEPT')]}]
        shipment['children'].extend(rows)
        root = ET.fromstring(build(data)['xml_text'])
        self.assertEqual([r.findtext('referenceNumber') for r in root.findall('Declaration/GoodsShipment/PreviousDocument')], ['KEPT'])

    def test_zero_and_whitespace_preserved_not_treated_as_empty(self):
        spec = {'tag': 'value', 'min': 0, 'children': []}
        for value in ('0', '0.00', ' ', '\t', '  text  '):
            self.assertEqual(ET.fromstring(_emit(leaf('value', value), spec)).text, value)
        self.assertEqual(_emit(leaf('value'), spec), '')

    def test_required_group_with_optional_empty_children_kept(self):
        spec = {'tag': 'Group', 'min': 1, 'children': [
            {'tag': 'value', 'min': 0, 'system': False, 'children': []}]}
        self.assertEqual(_emit({'tag': 'Group', 'children': [leaf('value')]}, spec), '<Group></Group>')

    def test_whitespace_optional_value_remains_a_validation_error(self):
        data = dataset()
        data['metadata']['declaration_template']['children'].append(leaf('exchangeRate', ' '))
        self.assertFalse(check_ie515_document(build(data)['xml_text'])['valid'])
