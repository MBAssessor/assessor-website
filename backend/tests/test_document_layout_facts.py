"""Numbered field roles, exact citations and no goods allocation."""
from copy import deepcopy
import unittest
from tests.test_document_layout_tables import context,word
from test_document_issuer_candidates import line
from app.domain.document_register.document_layout_facts import extract_document_layout_facts
from app.domain.document_register.document_observations import extract_observations

REF={'list_id':'419COM','on':'2026-11-02','sha256':'b'*64,
     'aliases':{'LT':['Lithuania','Lietuva'],'UZ':['Uzbekistan']}}


def cmr(code='02071470',x=650,extra=None):
    specs=[word(n,pos,600,20,20) for n,pos in [('6',70),('7',200),('8',320),('12',850)]]
    specs += [word('packages',520,610,60),word('Statistical',640,610,65),word('No',710,610,20),
              word('Gross',770,610,40),word('14',70,900,25),word(code,x,650,80)]
    specs += extra or []
    review,doc,layout=context([specs],width=1000,height=1400);doc['document_kind']='cmr'
    return review,doc,layout


def vet(value='Lithuania',heading='1.5. Country of origin',extra=None):
    specs=line('Consignor: Uzbekistan',20,100)+line(heading,500,200)+line(value,600,230)
    specs+=line('1.6. Competent authority',500,300)+(extra or [])
    review,doc,layout=context([specs],width=1000,height=800);doc['document_kind']='veterinary_certificate'
    return review,doc,layout


def parse(args):return extract_document_layout_facts(*args,country_reference=REF)


class DocumentLayoutFactTests(unittest.TestCase):
    def test_cmr_statistical_column_has_exact_citation_and_coordinates(self):
        args=cmr();before=deepcopy(args);r=parse(args)
        self.assertEqual(r['fields']['hs_code']['value'],'02071470')
        e=r['fields']['hs_code']['evidence'];self.assertEqual(args[0]['text'][e['start']:e['end']],e['raw_value'])
        p=r['proposals'][0];self.assertEqual(p['role'],'cmr_box10_printed_statistical_code')
        self.assertEqual(p['layout_evidence']['value_words'][0]['left'],650)
        self.assertEqual(args,before);self.assertTrue(r['requires_review']);self.assertFalse(r['can_apply'])

    def test_cmr_wrong_column_plate_barcode_and_ambiguous_codes_are_not_selected(self):
        cases=[cmr(x=450),cmr(x=800),cmr(x=650,code='1234567890123'),
               cmr(extra=[word('02071410',650,700,80)]),
               cmr(code='TRUCK123',extra=[word('02071470',650,100,80)])]
        for args in cases:
            with self.subTest(args=args[0]['text']):self.assertEqual(parse(args)['fields'],{})

    def test_cmr_header_and_body_boundaries_cannot_be_guessed(self):
        for token in ('6','7','8','12','Statistical','Gross','packages','14'):
            args=cmr();review,doc,layout=args
            # Modify only geometry confidence, keeping complete source coverage.
            for w in layout['words']:
                if w['text']==token:w['confidence']=0
            self.assertEqual(parse(args)['fields'],{})

    def test_cmr_low_confidence_or_rotated_field_is_unknown(self):
        args=cmr()
        next(w for w in args[2]['words'] if w['text']=='02071470')['confidence']=40
        self.assertEqual(parse(args)['fields'],{})
        args=cmr();args[2]['page_sizes'][0]['rotation_degrees']=90
        self.assertEqual(parse(args)['fields'],{})

    def test_veterinary_origin_only_from_exact_numbered_role(self):
        args=vet(extra=line('Manufacturing country: Uzbekistan',500,350));before=deepcopy(args)
        r=parse(args);self.assertEqual(r['fields']['origin']['value'],'LT')
        self.assertEqual(r['fields']['origin']['evidence']['raw_value'],'Lithuania')
        self.assertEqual(r['proposals'][0]['reference']['list_id'],'419COM')
        self.assertEqual(r['proposals'][0]['role'],'veterinary_section1.5_country_of_origin')
        self.assertEqual(args,before)

    def test_veterinary_address_destination_manufacture_not_origin(self):
        for heading in ['1.2. Country of destination','1.5. Country of manufacture','Country of origin']:
            self.assertEqual(parse(vet(heading=heading))['fields'],{})
        args=vet(value='Unknown',extra=line('Lithuania',20,230)+line('Lithuania',600,100))
        self.assertEqual(parse(args)['fields'],{})

    def test_unknown_country_two_countries_and_low_confidence_are_todo(self):
        for args in [vet(value='Neverland'),vet(value='ZZ'),vet(value='Lithuania Uzbekistan')]:
            self.assertEqual(parse(args)['fields'],{})
        args=vet();next(w for w in args[2]['words'] if w['text']=='Lithuania')['confidence']=40
        self.assertEqual(parse(args)['fields'],{})

    def test_missing_reference_and_section_boundary_fail_closed(self):
        args=vet()
        self.assertEqual(extract_document_layout_facts(*args,country_reference={})['fields'],{})
        next(w for w in args[2]['words'] if w['text']=='1.6.')['left']=20
        self.assertEqual(parse(args)['fields'],{})

    def test_invalid_source_layout_rejected_and_document_role_not_interchanged(self):
        args=cmr();args[2]['source_sha256']='f'*64
        with self.assertRaises(ValueError):parse(args)
        args=cmr();args[1]['document_kind']='invoice';self.assertEqual(parse(args)['fields'],{})
        args=vet();args[1]['document_kind']='origin_certificate';self.assertEqual(parse(args)['fields'],{})

    def test_optional_observation_integration_is_document_only(self):
        review,doc,layout=cmr()
        self.assertNotIn('hs_code',extract_observations(review,doc)['document']['fields'])
        r=extract_observations(review,doc,layout=layout)
        self.assertEqual(r['document']['fields']['hs_code']['value'],'02071470')
        self.assertEqual(r['lines'],[])
        self.assertTrue(any(w['code']=='document_layout_fact_requires_review' for w in r['warnings']))


if __name__=='__main__':unittest.main()
