"""R590 public inspection against original scalar XSD types and raw strings."""
from copy import deepcopy
from hashlib import sha256
import unittest

from lxml import etree
from app.services.customs_forms import blank, inspect
from app.services.ex_xsd_check import BASE, PINS
from app.services.ex_trader_identifier_format import LEAF_PAGE
import test_ex_trader_identifier_format as fixtures

X = 'http://www.w3.org/2001/XMLSchema'


class TraderIdentifierIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        content = (BASE / 'cdmSTypes.xsd').read_bytes()
        assert sha256(content).hexdigest() == PINS['cdmSTypes.xsd']
        root = etree.fromstring(content, etree.XMLParser(no_network=True, resolve_entities=False, load_dtd=False))
        cls.namespace = root.get('targetNamespace')
        cls.schemas = []
        for name in ('AuthorisationHolderOfAuthorisationST', 'LocationOfGoodsEconomicOperatorIdentificationNumberST', 'PersonIdentificationNumberST'):
            wrapper = etree.Element('{'+X+'}schema', nsmap={'xs': X, 'st': cls.namespace}, targetNamespace=cls.namespace)
            wrapper.append(deepcopy(root.find('{'+X+'}simpleType[@name="'+name+'"]')))
            etree.SubElement(wrapper, '{'+X+'}element', name='value', type='st:'+name)
            cls.schemas.append(etree.XMLSchema(wrapper))

    def public(self, leaf, raw):
        tree = blank(fixtures.SPEC['tree'])
        path = fixtures.put(tree, leaf, raw)
        before = deepcopy(tree)
        report = inspect('ex-ie515-3.10', tree)
        self.assertEqual(tree, before)
        self.assertFalse(report['ready_for_submission'])
        self.assertFalse(report['business_rules_checked'])
        return [issue for issue in report['issues'] if issue['path'] == path]

    def test_all_thirteen_raw_paths_agree_with_original_type_syntax(self):
        for raw, valid in [('LTA', True), ('LT'+'~'*15, True), ('US!', True),
                           ('LT', False), ('ltA', False), ('LTA ', False),
                           (' LTA', False), ('LT A', False), ('LT\tA', False),
                           ('LT\nA', False), ('LT\x7f', False), ('LTĄ', False),
                           ('LT'+'A'*16, False), (' ', False)]:
            node = etree.Element('{'+self.namespace+'}value'); node.text = raw
            for schema in self.schemas:
                self.assertEqual(schema.validate(node), valid, repr(raw))
            for leaf in LEAF_PAGE:
                with self.subTest(leaf=leaf, raw=repr(raw)):
                    self.assertEqual(not self.public(leaf, raw), valid)

    def test_raw_overlong_edge_space_has_length_and_lexical_issues(self):
        for leaf in LEAF_PAGE:
            issues = self.public(leaf, 'LT'+'A'*15+' ')
            self.assertTrue(any('17' in issue['message'] for issue in issues))
            self.assertTrue(any(issue.get('kind') == 'conditional' and issue['rules'] == ['R590LT'] for issue in issues))

    def test_empty_required_and_optional_fields_keep_structural_behavior(self):
        required = self.public('Exporter.identificationNumber', '')
        self.assertEqual(len(required), 1)
        self.assertIn('Privaloma', required[0]['message'])
        self.assertFalse(self.public('Authorisation.holderOfAuthorisation', ''))
