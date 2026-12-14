"""A veterinary route is a source-linked proposal, never an automatic choice."""
from copy import deepcopy
import unittest
from app.domain.document_register import location_rules as rules

TEXT = ('VETERINARY HEALTH CERTIFICATE\n'
        'I.15 Entry border control post / Įvažiavimo pasienio kontrolės postas: '
        'Bulgaria, Andreevo (BG001015) / Turkey,\nKapikule\n'
        'I.16 Accompanying documents\n')
SOURCE = {'kind':'document','document_id':58,'page':1,
          'original_sha256':'a'*64,'page_start':120}

class VeterinaryExitRulesTests(unittest.TestCase):
    def test_proposal_keeps_quote_page_digest_offsets_and_role_distinction(self):
        before = deepcopy(SOURCE)
        row, = rules.candidates(TEXT, SOURCE)
        self.assertEqual((row['target'],row['value']), ('exit_office','BG001015'))
        self.assertTrue(row['requires_review'])
        self.assertFalse(row['official_codes_verified'])
        self.assertEqual(row['source']['field'],'I.15')
        self.assertEqual(row['source']['source_role'],'veterinary_entry_border_control_post')
        for key,value in SOURCE.items(): self.assertEqual(row['source'][key],value)
        self.assertEqual(TEXT[row['source']['start']:row['source']['end']],'BG001015')
        self.assertIn('Kapikule',row['source']['quote'])
        self.assertEqual(SOURCE,before)
        self.assertEqual(rules.candidates(TEXT,SOURCE),[row])

    def test_email_or_bare_code_is_not_veterinary_evidence(self):
        self.assertEqual(rules.candidates(TEXT,{'kind':'inbound_email'}),[])
        self.assertEqual(rules.candidates('Bulgaria Andreevo BG001015 Turkey Kapikule',SOURCE),[])

    def test_missing_header_or_next_field_or_pair_is_not_guessed(self):
        for text in [TEXT.replace('VETERINARY HEALTH CERTIFICATE','Invoice'),
                     TEXT.replace('I.15','I.18'), TEXT.replace('I.16','I.18'),
                     TEXT.replace('Kapikule','Unknown'), TEXT.replace('Andreevo','Unknown')]:
            with self.subTest(text=text): self.assertEqual(rules.candidates(text,SOURCE),[])

    def test_unreadable_missing_or_multiple_codes_are_not_repaired(self):
        for code in ['', 'BG00I015', 'BG00101', 'BG001015 BG002015']:
            text=TEXT.replace('BG001015',code)
            # A syntactically valid OCR I is preserved as a different proposal,
            # never silently normalized into BG001015.
            rows=rules.candidates(text,SOURCE)
            self.assertFalse(any(row['value']=='BG001015' for row in rows))

    def test_code_in_following_document_reference_is_not_used(self):
        text=TEXT.replace('(BG001015)','').replace('I.16 Accompanying documents','I.16 Accompanying documents BG001015')
        self.assertEqual(rules.candidates(text,SOURCE),[])

    def test_uzbek_border_or_turkish_entry_is_not_an_exit_code(self):
        for text in ['VETERINARY HEALTH CERTIFICATE\nI.8 Point of crossing the border Uzbekistan Alat 06010',
                     TEXT.replace('BG001015','TR000001')]:
            self.assertEqual(rules.candidates(text,SOURCE),[])

    def test_boundaries_multilingual_ocr_and_alternative_numbering(self):
        text=TEXT.replace('I.15','1.15').replace('I.16','1.16').replace('Turkey','Türkiye').replace('Kapikule','Kapıkule')
        row,=rules.candidates(text,SOURCE)
        self.assertEqual(row['value'],'BG001015')
        self.assertEqual(rules.candidates(TEXT.replace('Kapikule','x'*600+'Kapikule'),SOURCE),[])

    def test_different_document_or_page_changes_candidate_identity(self):
        row,=rules.candidates(TEXT,SOURCE)
        other,=rules.candidates(TEXT,{**SOURCE,'page':2})
        self.assertNotEqual(row['candidate_id'],other['candidate_id'])

    def test_existing_explicit_roles_are_preserved(self):
        rows=rules.candidates('Pateikimo muitinės įstaiga: LTVR1000\n'+TEXT,SOURCE)
        self.assertEqual([(r['target'],r['value']) for r in rows],
                         [('presentation_office','LTVR1000'),('exit_office','BG001015')])
