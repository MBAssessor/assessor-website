"""Raw string integration against the pinned original XSD types."""
from copy import deepcopy
from hashlib import sha256
import unittest

from lxml import etree
from app.services.customs_forms import inspect
from app.services.ex_xsd_check import BASE, PINS
import test_ex_reference_warehouse_format as fixtures

X = 'http://www.w3.org/2001/XMLSchema'


class ReferenceWarehouseIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        content = (BASE / 'cdmSTypes.xsd').read_bytes()
        assert sha256(content).hexdigest() == PINS['cdmSTypes.xsd']
        root = etree.fromstring(content, etree.XMLParser(no_network=True, resolve_entities=False, load_dtd=False))
        cls.schemas = {}
        for name in ('WarehouseIdentifierST', 'ReferenceNumberUCRST'):
            wrapper = etree.Element('{'+X+'}schema',
                                    nsmap={'xs': X, 'st': root.get('targetNamespace')},
                                    targetNamespace=root.get('targetNamespace'))
            wrapper.append(deepcopy(root.find('{'+X+'}simpleType[@name="'+name+'"]')))
            etree.SubElement(wrapper, '{'+X+'}element', name='value', type='st:'+name)
            cls.schemas[name] = (root.get('targetNamespace'), etree.XMLSchema(wrapper))

    def public(self, **values):
        tree = fixtures.fixture(**values)
        before = deepcopy(tree)
        report = inspect('ex-ie515-3.10', tree)
        self.assertEqual(tree, before)
        self.assertFalse(report['ready_for_submission'])
        self.assertFalse(report['business_rules_checked'])
        return report

    def field_issues(self, report, path):
        return [issue for issue in report['issues'] if issue['path'] == path]

    def test_original_xsd_types_and_public_field_results_agree(self):
        cases = [('', False), (' ', True), ('A', True), ('A B', True),
                 ('~'*35, True), ('~'*36, False), ('A\tB', False),
                 ('A\nB', False), ('A\x7fB', False), ('Ą', False)]
        for type_name, key, path in (
            ('WarehouseIdentifierST', 'warehouse', fixtures.WAREHOUSE_PATH),
            ('ReferenceNumberUCRST', 'ucr', fixtures.UCR_PATH),
        ):
            namespace, schema = self.schemas[type_name]
            for raw, warehouse_valid in cases:
                with self.subTest(type=type_name, raw=repr(raw)):
                    node = etree.Element('{'+namespace+'}value'); node.text = raw
                    expected = warehouse_valid if key == 'warehouse' else warehouse_valid and raw != ' '
                    self.assertEqual(schema.validate(node), expected)
                    report = self.public(**{key: raw})
                    # Empty optional UCR remains unused; XSD evaluates a supplied
                    # empty element, while the draft omits it at serialization.
                    if key == 'ucr' and raw == '':
                        self.assertFalse(self.field_issues(report, path))
                    else:
                        self.assertEqual(not self.field_issues(report, path), expected)

    def test_raw_space_length_is_preserved_for_warehouse(self):
        self.assertFalse(self.field_issues(self.public(warehouse=' '*35), fixtures.WAREHOUSE_PATH))
        issues = self.field_issues(self.public(warehouse=' '*36), fixtures.WAREHOUSE_PATH)
        self.assertEqual(len(issues), 1)
        self.assertIn('35', issues[0]['message'])

    def test_ucr_edge_spaces_and_raw_length_are_not_trimmed(self):
        for raw in (' A', 'A ', ' ', '\t', 'A'*35+' '):
            with self.subTest(raw=repr(raw)):
                issues = self.field_issues(self.public(ucr=raw), fixtures.UCR_PATH)
                self.assertTrue(any(issue.get('kind') == 'conditional' and issue['rules'] == ['R939LT'] for issue in issues))
        self.assertTrue(any('35' in issue['message'] for issue in
                            self.field_issues(self.public(ucr='A'*35+' '), fixtures.UCR_PATH)))

    def test_empty_required_warehouse_is_still_required(self):
        issues = self.field_issues(self.public(warehouse=''), fixtures.WAREHOUSE_PATH)
        self.assertEqual(len(issues), 1)
        self.assertIn('Privaloma', issues[0]['message'])
