"""Anonymous classification regression: missing text never invents B/N."""
import unittest
from app.domain.document_register.candidates import analyze_review

def analyze(body):
    return analyze_review(body,[{'page':1,'start':0,'end':len(body),'method':'tesseract_local','uncertain':True,'text_available':bool(body.strip())}])

class NumberlessCandidateTests(unittest.TestCase):
    def test_proforma_and_unnumbered_letter_types_are_distinct(self):
        for heading,kind in [('PROFORMA INVOICE','proforma_invoice'),('PRO FORMA INVOICE','proforma_invoice'),
                ('IŠANKSTINĖ SĄSKAITA','proforma_invoice'),('ПРОФОРМА','proforma_invoice'),('СЧЕТ-ПРОФОРМА','proforma_invoice'),
                ('PAŽYMA','statement'),('СПРАВКА','statement'),('ATTESTATION','statement'),
                ('RAŠTAS','letter'),('LETTER','letter'),('ПИСЬМО','letter'),
                ('INTERNATIONAL WAYBILL','cmr'),('CERTIFICATE OF ORIGIN','origin_certificate')]:
            with self.subTest(heading=heading):
                docs=analyze(heading+'\nUnverified OCR with no readable number')['documents']
                self.assertEqual(len(docs),1);self.assertEqual(docs[0]['document_kind'],kind)
                self.assertFalse(any(f['normalized_value']=='B/N' for f in docs[0]['field_candidates']))
                self.assertNotIn('number_absence_confirmed',docs[0])

    def test_numbered_proforma_keeps_own_number_and_date(self):
        for heading in ['PROFORMA INVOICE No.PF-731','PROFORMA Nr. PF-731','ПРОФОРМА № PF-731']:
            with self.subTest(heading=heading):
                doc=analyze(heading+'\nDate: 2031.02.18\nCurrency: EUR\nTotal Amount: 10.00')['documents'][0]
                self.assertEqual(doc['document_kind'],'proforma_invoice')
                self.assertTrue(any(f['field_name']=='document_number' and f['normalized_value']=='PF-731' for f in doc['field_candidates']))
                self.assertTrue(any(f['field_name']=='issue_date' and f['normalized_value']=='2031-02-18' for f in doc['field_candidates']))

    def test_unreadable_or_absent_text_never_becomes_numberless_confirmation(self):
        for body in ['', 'Unreadable scanned content', 'INTERNATIONAL WAYBILL\nDocument No. ???', 'PROFORMA\nNo. ???']:
            with self.subTest(body=body):
                result=analyze(body)
                self.assertFalse(any(f['normalized_value']=='B/N' for d in result['documents'] for f in d['field_candidates']))
                self.assertTrue(all('number_absence_confirmed' not in d for d in result['documents']))

    def test_normal_word_after_proforma_is_not_a_number(self):
        doc=analyze('PROFORMA NORMAL DESCRIPTION\nGoods example')['documents'][0]
        self.assertEqual(doc['document_kind'],'proforma_invoice')
        self.assertFalse(any(f['field_name']=='document_number' for f in doc['field_candidates']))

    def test_referenced_proforma_number_does_not_replace_commercial_invoice(self):
        body='INVOICE XX No.000731\nDate: 2031.02.18\nReference: PROFORMA INVOICE No.PF-999\nCurrency: EUR\nTotal Amount: 10.00'
        doc=analyze(body)['documents'][0]
        self.assertEqual(doc['document_kind'],'invoice')
        numbers={f['normalized_value'] for f in doc['field_candidates'] if f['field_name']=='document_number'}
        self.assertEqual(numbers,{'XX No.000731'})

if __name__=='__main__':unittest.main()
