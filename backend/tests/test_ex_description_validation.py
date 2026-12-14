"""R596 description alphabet/run limits, separate original XSD and R911 scope."""
import copy
import hashlib
import unittest
from unittest.mock import patch

from lxml import etree
from app.services.customs_forms import inspect, profile
from app.services.ex_information_validation import validate_information_conditions, EXTRA_CHARACTERS
from app.services.ex_xsd_check import BASE, PINS
from ex_goods_test_fixtures import fixture, goods
from test_ex_goods_validation import put_at

PATH = 'Declaration/GoodsShipment[1]/GoodsItem[2]/descriptionOfGoods[1]'
X = 'http://www.w3.org/2001/XMLSchema'


def description(tree, value, index=2):
    if value is None:
        goods(tree, index)['children'] = [n for n in goods(tree, index)['children'] if n['tag'] != 'descriptionOfGoods']
    else:put_at(tree, f'GoodsShipment/GoodsItem[{index}]/descriptionOfGoods', value)


def baseline():
    tree = fixture(procedure='10')
    description(tree, 'Pirmoji sintetinė prekė', 1);description(tree, 'Sintetinė prekė AB12', 2)
    return tree


class TestDescriptionValidation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = (BASE/'cdmSTypes.xsd').read_bytes()
        assert hashlib.sha256(data).hexdigest() == PINS['cdmSTypes.xsd']
        root = etree.fromstring(data, etree.XMLParser(no_network=True, resolve_entities=False, load_dtd=False))
        cls.ns = root.get('targetNamespace');typ = root.find(f'{{{X}}}simpleType[@name="DescriptionOfGoodsST"]')
        wrapper = etree.Element(f'{{{X}}}schema', nsmap={'xs': X, 'st': cls.ns}, targetNamespace=cls.ns)
        wrapper.append(copy.deepcopy(typ));etree.SubElement(wrapper,f'{{{X}}}element',name='descriptionOfGoods',type='st:DescriptionOfGoodsST')
        cls.schema = etree.XMLSchema(wrapper)

    def xsd(self, value):
        node = etree.Element('{'+self.ns+'}descriptionOfGoods');node.text = value
        return self.schema.validate(node)

    def check(self, value):
        tree = baseline();description(tree,value);before = copy.deepcopy(tree)
        report = inspect('ex-ie515-3.10',tree);self.assertEqual(tree,before)
        self.assertFalse(report['business_rules_checked']);self.assertFalse(report['ready_for_submission']);self.assertFalse(report['conditional_checks']['complete'])
        self.assertTrue(all(c['status']=='pending' for c in report['field_conditions'] if c['rules']==['R906LT']))
        target = [i for i in report['issues'] if i['path'] in [PATH,PATH.removesuffix('[1]')]]
        return report,target

    def r596(self, issues):return [i for i in issues if i.get('kind')=='conditional' and i['rules']==['R596LT']]

    def test_exact_official_alphabet_and_all117_permitted_characters(self):
        self.assertEqual(EXTRA_CHARACTERS,frozenset('ĄąČčĘęĖėĮįŠšŲųŪūŽž„”€—'))
        alphabet=list(map(chr,range(32,127)))+sorted(EXTRA_CHARACTERS)
        # Exercise each character through the bound text validator. Exercise
        # the whole alphabet through the full pipeline once as well; unrelated
        # office/classifier checks need not be repeated 117 times.
        for char in alphabet:
            with self.subTest(char=repr(char)):
                tree=baseline();description(tree,'A'+char+'B');before=copy.deepcopy(tree)
                issues,_,_=validate_information_conditions(profile('ex-ie515-3.10'),tree)
                self.assertEqual(self.r596(issues),[]);self.assertEqual(tree,before)
        self.assertEqual(self.r596(self.check('A'+''.join(alphabet)+'B')[1]),[])
        self.assertEqual(len(EXTRA_CHARACTERS)+95,117)

    def test_unknown_unicode_control_and_lookalike_punctuation_are_rejected(self):
        for char in ['é','А','“','–','🙂','\t','\n','\r','\u00a0','\x00','\x7f','１','e\u0301']:
            with self.subTest(char=repr(char)):
                issues=self.r596(self.check('A'+char+'B')[1]);self.assertEqual(len(issues),1)
                self.assertEqual(issues[0]['path'],PATH);self.assertEqual(issues[0]['source_pages'],[427,428])

    def test_run7_run8_non_digits_and_digit_exception(self):
        for char in ['A','ą','!','—',' ']:
            with self.subTest(char=char):
                self.assertEqual(self.r596(self.check('X'+char*7+'Y')[1]),[])
                self.assertEqual(len(self.r596(self.check('X'+char*8+'Y')[1])),1)
        for char in '0123456789':
            self.assertEqual(self.r596(self.check('X'+char*20+'Y')[1]),[])
        self.assertEqual(len(self.r596(self.check('A🙂🙂🙂🙂🙂🙂🙂🙂B')[1])),2)

    def test_original_XSD_acceptance_does_not_establish_R596_PASS(self):
        for value in ['AAAAAAAA','A\nB','A\tB','A\u00a0B','A🙂B']:
            with self.subTest(value=repr(value)):
                self.assertTrue(self.xsd(value))
                self.assertTrue(self.r596(self.check(value)[1]))
        self.assertTrue(self.xsd('ą'));self.assertEqual(self.r596(self.check('ą')[1]),[])

    def test_max512_raw_text_and280_transition_not_inferred(self):
        for length in [1,280,281,512,513]:
            text=('AB'*257)[:length];report,issues=self.check(text)
            self.assertEqual(self.xsd(text),length<=512)
            self.assertEqual(len(issues),0 if length<=512 else 1)
            self.assertEqual(self.r596(issues),[])
            pending = [c for c in report['field_conditions'] if c['rules']==['R911LT'] and c['path']==PATH]
            self.assertEqual(len(pending), 1 if length > 280 else 0)
            self.assertTrue(all(c['status']=='pending' for c in pending))
        text=' '+('AB'*256);report,issues=self.check(text)
        self.assertEqual(len(text),513);self.assertFalse(self.xsd(text))
        self.assertTrue(any(i.get('kind')!='conditional' and '512' in i['message'] for i in issues))
        self.assertTrue(any(i.get('kind')=='conditional' and i['rules']==['R580LT'] for i in issues))

    def test_R580_XML_whitespace_edges_separate_from_required_and_R596(self):
        for text in [' AB','AB ','\tAB','AB\n','\rAB']:
            with self.subTest(text=repr(text)):
                self.assertFalse(self.xsd(text));_,issues=self.check(text)
                self.assertEqual(len([i for i in issues if i.get('kind')=='conditional' and i['rules']==['R580LT']]),1)
        self.assertTrue(self.xsd('\u00a0AB'))
        self.assertTrue(self.r596(self.check('\u00a0AB')[1]))
        # XMLSchema whitespace and Python's Unicode strip are not declared equal.
        self.assertFalse(any(i.get('kind')=='conditional' and i['rules']==['R580LT'] for i in self.check('\u00a0AB')[1]))
        for text in [None,'',' ','\t']:
            _,issues=self.check(text);self.assertTrue(issues)
            self.assertEqual(bool(self.r596(issues)), text=='\t')
        self.assertEqual(self.r596(self.check(None)[1]),[]);self.assertEqual(self.r596(self.check('')[1]),[])

    def test_other_item_packaging_order_and_inverse_restore_are_exact(self):
        before=baseline();changed=copy.deepcopy(before);description(changed,'A🙂B');restored=copy.deepcopy(changed);description(restored,'Sintetinė prekė AB12')
        self.assertEqual(before,restored);self.assertEqual(goods(before,1),goods(changed,1))
        a=copy.deepcopy(before);b=copy.deepcopy(changed)
        for t in [a,b]:description(t,None)
        self.assertEqual(a,b)
        reports=[inspect('ex-ie515-3.10',t) for t in [before,changed,restored,copy.deepcopy(restored)]]
        self.assertEqual(reports[0],reports[2]);self.assertEqual(reports[0],reports[3])
        self.assertEqual([i['path'] for i in reports[1]['issues'] if i.get('kind')=='conditional' and i['rules']==['R596LT']],[PATH])

    def test_missing_and_empty_description_do_not_add_a_R596_required_rule(self):
        for value in [None,'']:
            tree=baseline();description(tree,value);issues,conditions,_=validate_information_conditions(profile('ex-ie515-3.10'),tree)
            self.assertFalse(any(i['path']==PATH for i in issues));self.assertFalse(any(c['path']==PATH for c in conditions))

    def test_other_profiles_keep_the_existing_partial_contract(self):
        self.assertEqual(validate_information_conditions({'id':'other'},{}),([],[],{'rules':[],'complete':False,'notes':[]}))

    def test_R596_is_independent_of_additional_information_classifier(self):
        tree=baseline();description(tree,'A🙂B')
        with patch('app.services.ex_information_validation.dated_lists',return_value=({},['6CMP'])):
            issues,_,_=validate_information_conditions(profile('ex-ie515-3.10'),tree,unavailable_lists=['6CMP'])
        self.assertEqual([i['path'] for i in issues if i['rules']==['R596LT']],[PATH])
