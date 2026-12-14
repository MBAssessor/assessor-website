"""Only the two original EX supporting-date uses; no full XML/business replay."""
import copy,hashlib,unittest
from unittest.mock import patch
from lxml import etree
from app.services.customs_forms import blank,inspect,profile
from app.services.ex_xsd_check import BASE,PINS

X='http://www.w3.org/2001/XMLSchema'
MESSAGE='Neteisingas datos formatas arba kalendorinė data (schemos xs:date tipas).'
def leaf(tag,text):return {'tag':tag,'text':text,'children':[]}
def fixture(value,level='GI'):
    spec=profile('ex-ie515-3.10');tree=blank(spec['tree'])
    shipment=next(n for n in tree['children'] if n['tag']=='GoodsShipment')
    parent=shipment if level=='GS' else next(n for n in shipment['children'] if n['tag']=='GoodsItem')
    parent['children'].append({'tag':'SupportingDocument','text':'','children':[
        leaf('sequenceNumber','1'),leaf('referenceNumber','SYN-DATE-ONLY'),leaf('type','N380')]+(
        [] if value is None else [leaf('dateOfValidity',value)])})
    return tree
def date_path(level):return 'Declaration/GoodsShipment[1]/'+('GoodsItem[1]/' if level=='GI' else '')+'SupportingDocument[1]/dateOfValidity[1]'

class TestSupportingDateFormat(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        content=(BASE/'cdmSTypes.xsd').read_bytes();assert hashlib.sha256(content).hexdigest()==PINS['cdmSTypes.xsd']
        source=etree.fromstring(content,etree.XMLParser(no_network=True,resolve_entities=False,load_dtd=False))
        cls.ns=source.get('targetNamespace');cls.dtype=source.find(f'{{{X}}}simpleType[@name="SupportingDocumentDateOfValidityST"]')
        schema=etree.Element(f'{{{X}}}schema',nsmap={'xs':X,'st':cls.ns},targetNamespace=cls.ns)
        schema.append(copy.deepcopy(cls.dtype));etree.SubElement(schema,f'{{{X}}}element',name='dateOfValidity',type='st:SupportingDocumentDateOfValidityST')
        cls.original=etree.XMLSchema(schema)
    def xsd(self,value):
        try:node=etree.Element('{'+self.ns+'}dateOfValidity');node.text=value;return self.original.validate(node)
        except (ValueError,UnicodeError):return False
    def check(self,value,level='GI'):
        tree=fixture(value,level);before=copy.deepcopy(tree);report=inspect('ex-ie515-3.10',tree)
        self.assertEqual(tree,before);self.assertFalse(report['business_rules_checked']);self.assertFalse(report['ready_for_submission'])
        found=[i for i in report['issues'] if i['path']==date_path(level)]
        self.assertTrue(all(i['message']==MESSAGE and i['rules']==[] and set(i)=={'path','label','message','de','rules'} for i in found))
        return found
    def test_original_two_fields_and_xsd_binding(self):
        restriction=self.dtype.find(f'{{{X}}}restriction');self.assertEqual(restriction.get('base'),'xs:date');self.assertEqual(len(restriction),0)
        found=[]
        def visit(n):
            if n['tag']=='dateOfValidity':found.append(n)
            for c in n['children']:visit(c)
        visit(profile('ex-ie515-3.10')['tree']);self.assertEqual(len(found),2)
        self.assertEqual([f['source_page'] for f in found],[131,144]);self.assertTrue(all(f['min']==0 and f['max']==1 and f['facets']=={'base':'date'} and f['rules']==[] for f in found))
    def test_valid_calendar_leap_century_and_XSD_lexical_variants(self):
        for value in ['2026-10-01','2050-01-01','2024-02-29','2000-02-29','2026-10-01Z','2026-10-01+14:00','2026-10-01-14:00','2026-10-01+02:30','10000-01-01','-0001-01-01']:
            for level in ['GS','GI']:
                with self.subTest(value=value,level=level):self.assertTrue(self.xsd(value));self.assertEqual(self.check(value,level),[])
    def test_invalid_format_calendar_leap_and_timezone_match_original_type(self):
        for value in ['2026-13-40','2026-02-30','2025-02-29','2100-02-29','2026-00-01','2026-01-00','2026-04-31','26-10-01','2026-1-01','2026/10/01','2026-10-01T00:00:00','0000-01-01','02026-01-01','+2026-01-01','2026-10-01+14:01','2026-10-01+15:00','2026-10-01+02:60','２０２６-10-01','\u00a02026-10-01','2026-10-01\x00']:
            for level in ['GS','GI']:
                with self.subTest(value=value,level=level):self.assertFalse(self.xsd(value));self.assertEqual(len(self.check(value,level)),1)
    def test_optional_omission_and_existing_unused_blank_draft_remain_separate_from_emitted_type(self):
        for level in ['GS','GI']:
            self.assertEqual(self.check(None,level),[])
            for value in ['', ' ', '\t', '\n']:
                with self.subTest(level=level,value=value):self.assertEqual(self.check(value,level),[]);self.assertFalse(self.xsd(value))
    def test_narrow_guard_leaves_other_profile_metadata_and_dates_unchanged(self):
        source=profile('ex-ie515-3.10')
        for change in [{'facets':{'base':'string'}},{'source_page':999},{'rules':['UNCONFIRMED']},{'min':1}]:
            changed=copy.deepcopy(source)
            def visit(n):
                if n['tag']=='dateOfValidity':n.update(change)
                for c in n['children']:visit(c)
            visit(changed['tree'])
            with patch('app.services.customs_forms.profile',return_value=changed):self.assertEqual(self.check('2026-13-40'),[])
        # Other existing dateTime fields are deliberately not expanded by this fix.
        base=fixture(None);next(n for n in base['children'] if n['tag']=='dateAndTimeOfPresentationOfGoods')['text']='not-a-date'
        report=inspect('ex-ie515-3.10',base);self.assertFalse(any(i['message']==MESSAGE for i in report['issues']))
    def test_fixed_XML_whitespace_collapse_is_only_a_validation_copy(self):
        # W3C XSD1.0§4.3.6 fixes collapse for non-string atomic types. The
        # pinned libxml2 raw-date witness does not implement all whitespace
        # variants; check original type on the correctly collapsed witness.
        for value in [' 2026-10-01 ', '\t2026-10-01\n', ' \r\n2024-02-29\t']:
            self.assertTrue(self.xsd(value.strip(' \t\r\n')))
            for level in ['GS','GI']:self.assertEqual(self.check(value,level),[])
        for value in ['2026- 10-01','2026-10-01\u00a0']:
            self.assertFalse(self.xsd(value));self.assertEqual(len(self.check(value)),1)
    def test_format_check_and_inverse_restore_never_mutate_canonical_tree(self):
        before=fixture('2026-10-01');bad=copy.deepcopy(before)
        parent=next(n for n in next(n for n in bad['children'] if n['tag']=='GoodsShipment')['children'] if n['tag']=='GoodsItem')
        doc=next(n for n in parent['children'] if n['tag']=='SupportingDocument');next(n for n in doc['children'] if n['tag']=='dateOfValidity')['text']='2026-13-40'
        restored=copy.deepcopy(bad);g=next(n for n in next(n for n in restored['children'] if n['tag']=='GoodsShipment')['children'] if n['tag']=='GoodsItem');d=next(n for n in g['children'] if n['tag']=='SupportingDocument');next(n for n in d['children'] if n['tag']=='dateOfValidity')['text']='2026-10-01'
        self.assertEqual(before,restored);a=copy.deepcopy(before);b=copy.deepcopy(bad)
        good=inspect('ex-ie515-3.10',before);invalid=inspect('ex-ie515-3.10',bad);again=inspect('ex-ie515-3.10',restored)
        self.assertEqual(a,before);self.assertEqual(b,bad);self.assertEqual(good,again);self.assertEqual([i['path'] for i in invalid['issues'] if i['message']==MESSAGE],[date_path('GI')])
