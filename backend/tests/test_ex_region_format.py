"""Narrow original R941/RegionOfDispatchST conformance; no full XML replay."""
import copy
import hashlib
from pathlib import Path
import unittest

from lxml import etree
from app.services.customs_forms import inspect, profile
from app.services.ex_xsd_check import BASE, PINS
from test_ex_origin_validation import fixture, goods
from test_ex_goods_validation import put_at

PATH = 'Declaration/GoodsShipment[1]/GoodsItem[2]/regionOfDispatch[1]'
X = 'http://www.w3.org/2001/XMLSchema'


def region(tree, value):
    if value is None:
        goods(tree)['children'] = [n for n in goods(tree)['children'] if n['tag'] != 'regionOfDispatch']
    else:
        put_at(tree, 'GoodsShipment/GoodsItem[2]/regionOfDispatch', value)


class TestRegionFormat(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Original pinned type only, in a single-element test witness. No
        # external imports/resolution or whole-declaration validation.
        content = (BASE / 'cdmSTypes.xsd').read_bytes()
        assert hashlib.sha256(content).hexdigest() == PINS['cdmSTypes.xsd']
        root = etree.fromstring(content, etree.XMLParser(no_network=True, resolve_entities=False, load_dtd=False))
        cls.ns = root.get('targetNamespace')
        cls.type = root.find(f'{{{X}}}simpleType[@name="RegionOfDispatchST"]')
        wrapper = etree.Element(f'{{{X}}}schema', nsmap={'xs': X, 'st': cls.ns}, targetNamespace=cls.ns)
        wrapper.append(copy.deepcopy(cls.type))
        etree.SubElement(wrapper, f'{{{X}}}element', name='regionOfDispatch', type='st:RegionOfDispatchST')
        cls.schema = etree.XMLSchema(wrapper)

    def xsd_valid(self, value):
        node = etree.Element('{'+self.ns+'}regionOfDispatch');node.text = value
        return self.schema.validate(node)

    def check(self, value):
        tree = fixture();region(tree, value);before = copy.deepcopy(tree)
        report = inspect('ex-ie515-3.10', tree)
        self.assertEqual(tree, before)
        self.assertFalse(report['business_rules_checked']);self.assertFalse(report['ready_for_submission'])
        self.assertFalse(report['conditional_checks']['complete'])
        origins = [c for c in report['field_conditions'] if c['rules'] == ['R906LT']]
        self.assertEqual(len(origins), 2);self.assertTrue(all(c['status'] == 'pending' for c in origins))
        issues = [i for i in report['issues'] if i['path'] == PATH]
        self.assertTrue(all(i['rules'] == ['R941LT'] and i.get('kind') != 'conditional' for i in issues))
        return tree, report, issues

    def test_original_profile_and_type_match_narrow_guard(self):
        fields = []
        def walk(n):
            if n['tag'] == 'regionOfDispatch':fields.append(n)
            for c in n['children']:walk(c)
        walk(profile('ex-ie515-3.10')['tree'])
        self.assertEqual(len(fields), 1)
        self.assertEqual(fields[0]['min'], 0)
        self.assertEqual(fields[0]['facets'], {'base': 'string', 'maxLength': '9', 'pattern': ['[!-~]{1,}']})
        restriction = self.type.find(f'{{{X}}}restriction')
        self.assertEqual(restriction.get('base'), 'xs:string')
        self.assertEqual([(c.tag.split('}')[-1], c.get('value')) for c in restriction], [('maxLength', '9'), ('pattern', '[!-~]{1,}')])

    def test_all_94_allowed_characters_match_original_type(self):
        for code in range(33, 127):
            with self.subTest(code=code):
                self.assertTrue(self.xsd_valid(chr(code)))
                self.assertEqual(self.check(chr(code))[2], [])

    def test_lengths_1_9_and_10_and_valid_ASCII(self):
        for value in ['!', '~', 'SYNTH-01', 'SYNTH-001', '1234567890']:
            with self.subTest(value=value):
                expected = len(value) <= 9
                self.assertEqual(self.xsd_valid(value), expected)
                issues = self.check(value)[2]
                self.assertEqual(bool(issues), not expected)
                if not expected:self.assertEqual(len(issues), 1);self.assertIn('9', issues[0]['message'])

    def test_nonASCII_mixed_text_whitespace_and_control_match_type(self):
        for value in ['ą', 'Aą', '🙂', 'A B', ' A', 'A ', 'A\tB', 'A\nB', '\x7f', 'A12345678 ']:
            with self.subTest(value=value):
                self.assertFalse(self.xsd_valid(value))
                self.assertTrue(self.check(value)[2])
        # Raw10 versus stripped9 must not evade the existing maxLength bound.
        issues = self.check(' A12345678')[2]
        self.assertEqual(len(issues), 2)
        self.assertTrue(any('9' in i['message'] for i in issues))

    def test_optional_blank_and_omission_are_not_emitted_XML_values(self):
        self.assertEqual(self.check(None)[2], [])
        for value in ['', ' ', '\t', '\n']:
            with self.subTest(value=value):
                self.assertEqual(self.check(value)[2], [])
                self.assertFalse(self.xsd_valid(value))
        # minOccurs0 belongs to the declaration's element use, not to the
        # simpleType. This test proves unused input != an emitted empty node.

    def test_indexed_GI2_diagnostics_and_inverse_restore_preserve_entire_model(self):
        baseline = fixture();region(baseline, '!');before = copy.deepcopy(baseline)
        changed = copy.deepcopy(baseline);region(changed, 'Aą')
        restored = copy.deepcopy(changed);region(restored, '!')
        self.assertEqual(restored, baseline);self.assertEqual(goods(changed, 1), goods(baseline, 1))
        a = copy.deepcopy(baseline);b = copy.deepcopy(changed)
        for t in [a, b]:region(t, None)
        self.assertEqual(a, b)
        reports = [inspect('ex-ie515-3.10', t) for t in [baseline, changed, restored, copy.deepcopy(restored)]]
        self.assertEqual(before, baseline);self.assertEqual(reports[0], reports[2]);self.assertEqual(reports[0], reports[3])
        self.assertFalse(any(i['path'] == PATH for i in reports[0]['issues']))
        self.assertEqual([i['path'] for i in reports[1]['issues'] if 'R941LT' in i['rules']], [PATH])
