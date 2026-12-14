"""Issuer role/source guards; no DB, model or operator confirmation."""
from copy import deepcopy
import unittest
from test_document_layout_tables import context,word,SHA
from app.domain.document_register.issuer_candidates import issuer_fields


def line(value,x,y):
    out=[]
    for token in value.split():
        width=max(8,len(token)*5)
        out.append(word(token,x,y,width,10));x+=width+5
    return out


def run(specs,kind):
    review,_,layout=context([specs],width=1000,height=800)
    original=deepcopy((review,layout))
    result=issuer_fields(review,layout,source_sha256=SHA,document_kind=kind,page_start=1,page_end=1)
    assert (review,layout)==original
    for item in result:
        assert review['text'][item['start']:item['end']]==item['raw_value']
        assert item['source_sha256']==SHA
        assert 'issuer_role_requires_review' in item['uncertainties']
    return result,review,layout


class IssuerCandidatesTests(unittest.TestCase):
    def test_invoice_seller_before_title_not_consignee(self):
        specs=line('Consignee',20,20)+line('AB BUYER',20,40)+line('Seller',600,20)+line('AB SUPPLIER',600,40)+line('INVOICE No. 18',600,150)
        result,_,_=run(specs,'invoice')
        self.assertEqual([r['normalized_value'] for r in result],['AB SUPPLIER'])

    def test_buyer_only_never_fills_invoice_issuer(self):
        result,_,_=run(line('Consignee',20,20)+line('AB BUYER',20,40)+line('INVOICE No. 18',20,150),'invoice')
        self.assertEqual(result,[])

    def test_quality_producer_is_not_issuer(self):
        result,_,_=run(line('Company producer (supplier): AB PRODUCER',20,20)+line('Quality certificate No. 18',20,150),'quality_certificate')
        self.assertEqual(result,[])

    def test_quality_explicit_issuer_is_proposal(self):
        result,_,_=run(line('ISSUED BY: AB ISSUER',20,20),'quality_certificate')
        self.assertEqual(result[0]['normalized_value'],'AB ISSUER')

    def test_letterhead_requires_own_title_address_and_no_participant_role(self):
        specs=line('AB ISSUER',20,20)+line('LT-12345 Example',20,40)+line('PACKING LIST No. 18',20,100)
        self.assertEqual(run(specs,'packing_list')[0][0]['normalized_value'],'AB ISSUER')
        self.assertEqual(run(line('Consignee',20,5)+specs,'packing_list')[0],[])
        self.assertEqual(run(line('AB ISSUER',20,20)+line('PACKING LIST',20,100),'packing_list')[0],[])

    def test_distant_logo_does_not_join_origin_name(self):
        specs=line('JOINT STOCK COMPANY EXAMPLE',20,20)+line('(5',800,20)+line('12345 City LITHUANIA',20,40)+line('CERTIFICATE OF ORIGIN',20,100)
        self.assertEqual(run(specs,'origin_certificate')[0][0]['normalized_value'],'JOINT STOCK COMPANY EXAMPLE')

    def test_competent_authority_does_not_supply_veterinary_issuer(self):
        result,_,_=run(line('1.6. Competent authority: AB AUTHORITY',20,20),'veterinary_certificate')
        self.assertEqual(result,[])

    def test_veterinary_issuing_section_preserves_multiline_evidence(self):
        specs=line('1.7. Organisation issuing this certificate /',20,20)+line('Учреждение, выдавшее сертификат: Regional Veterinary',20,40)+line('Services Department / Перевод',20,60)+line('1.8. Border',20,80)
        result,_,_=run(specs,'veterinary_certificate')
        self.assertEqual(result[0]['normalized_value'],'Regional Veterinary Services Department')

    def test_invalid_sha_geometry_and_text_are_rejected(self):
        _,review,layout=run(line('ISSUER: AB EXAMPLE',20,20),'quality_certificate')
        for key,value in [('source_sha256','b'*64),('text_sha256','b'*64)]:
            changed=deepcopy(layout);changed[key]=value
            with self.assertRaises(ValueError): issuer_fields(review,changed,source_sha256=SHA,document_kind='quality_certificate',page_start=1,page_end=1)
        changed=deepcopy(layout);changed['words'][0]['left']=-1
        with self.assertRaises(ValueError): issuer_fields(review,changed,source_sha256=SHA,document_kind='quality_certificate',page_start=1,page_end=1)

    def test_ambiguous_sellers_stay_multiple_proposals(self):
        specs=line('Seller',20,20)+line('AB FIRST',20,40)+line('Seller',600,20)+line('AB SECOND',600,40)+line('INVOICE',20,150)
        result,_,_=run(specs,'invoice')
        self.assertEqual(len(result),2)
        self.assertTrue(all('multiple_issuer_candidates' in r['uncertainties'] for r in result))

    def test_same_issuer_repeated_is_not_a_conflict(self):
        specs=line('Seller',20,20)+line('AB SAME',20,40)+line('Seller',600,20)+line('AB SAME',600,40)+line('INVOICE',20,150)
        result,_,_=run(specs,'invoice')
        self.assertEqual(len(result),2)
        self.assertFalse(any('multiple_issuer_candidates' in r['uncertainties'] for r in result))

    def test_low_confidence_name_stays_unknown(self):
        specs=line('Seller',20,20)+line('AB SUPPLIER',20,40)+line('INVOICE',20,150)
        specs[2]=(*specs[2][:5],20)
        self.assertEqual(run(specs,'invoice')[0],[])

    def test_veterinary_interleaved_column_has_exact_segment_evidence(self):
        specs=line('1.7. Organisation issuing this certificate /',500,20)+line('Учреждение, выдавшее сертификат: Regional Veterinary',500,40)+line('TRUCK123',20,50)+line('Services Department / Перевод',500,60)
        result,review,_=run(specs,'veterinary_certificate')
        self.assertEqual(result[0]['normalized_value'],'Regional Veterinary Services Department')
        self.assertIn('ocr_columns_interleaved',result[0]['uncertainties'])
        self.assertIn('TRUCK123',result[0]['raw_value'])
        for segment in result[0]['layout_evidence']['source_segments']:
            self.assertEqual(review['text'][segment['start']:segment['end']],segment['raw_value'])

    def test_rotated_packing_letterhead_has_original_coordinates(self):
        specs=line('AB ISSUER',20,20)+line('LT-12345 Example',20,40)+line('PACKING LIST',20,100)
        review,_,layout=context([specs],width=1000,height=800)
        for w in layout['words']:
            x,y,dx,dy=(w[k] for k in ('left','top','width','height'))
            w.update(left=800-y-dy,top=x,width=dy,height=dx)
        layout['page_sizes'][0].update(width=800,height=1000,rotation_degrees=90)
        result=issuer_fields(review,layout,source_sha256=SHA,document_kind='packing_list',page_start=1,page_end=1)
        self.assertEqual(result[0]['normalized_value'],'AB ISSUER')
        self.assertEqual(result[0]['layout_evidence']['words'][0]['left'],770)


if __name__=='__main__': unittest.main()
