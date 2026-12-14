from copy import deepcopy
import unittest
from unittest.mock import patch
from app.domain.document_register import transport_identification as source
from app.domain.document_register.transport_modes import vehicle_candidates
from test_document_transport_modes import fixture

class RegistrationEvidenceTests(unittest.TestCase):
    def text(self,header='Registration number of Vehicle'):
        return 'CMR\n'+header+'\n\n1705DF / 6513CP\n20'
    def test_exact_and_retained_OCR_heading_bind_the_entire_identifier(self):
        for heading in ['Registration number of Vehicle','Registration number of Veliiele:= Type of Vehicle Tarif',
                        'Transporto priemonės registracijos numeris']:
            self.assertIn('1705DF',source.registration_excerpt(self.text(heading),'1705DF/6513CP'))
    def test_plate_pattern_or_carrier_address_never_establishes_type(self):
        self.assertIsNone(source.registration_excerpt('CMR; BG; 1705DF/6513CP','1705DF/6513CP'))
    def test_trailer_and_multiple_labels_remain_ambiguous(self):
        self.assertIsNone(source.registration_excerpt(self.text('Registration number of Vehicle / Trailer'),'1705DF/6513CP'))
        self.assertIsNone(source.registration_excerpt(self.text()+'\n'+self.text(),'1705DF/6513CP'))
    def test_other_page_or_distant_number_does_not_bind_the_heading(self):
        text='Registration number of Vehicle\nOTHER\nNEXT\n1705DF/6513CP'
        self.assertIsNone(source.registration_excerpt(text,'1705DF/6513CP'))
    def test_missing_classifier_does_not_default(self):
        with patch.object(source,'registration_reference',return_value=None):
            self.assertIsNone(source.identification_proposal(self.text(),'1705DF/6513CP'))
    def test_verified_header_adds_type_but_never_nationality_or_border_vehicle(self):
        args=fixture();args[2]['vehicle']['value']='1705DF/6513CP';args[3][60]['text']=self.text();args[3][60]['pages'][0]['end']=len(self.text())
        before=deepcopy(args)
        with patch.object(source,'registration_reference',return_value={'list_id':'467COM','code':'30','on':'2026-11-02','snapshot_sha256':'b'*64}):
            report=vehicle_candidates(*args)
        self.assertEqual(args,before)
        typed=[r for r in report['fields'] if r['field']=='departure_identification_type']
        self.assertEqual(typed[0]['value'],'30');self.assertIn('identification_evidence',typed[0]['source'])
        self.assertTrue(all('/DepartureTransportMeans/' in r['path'] for r in report['fields']))
        self.assertIn('transport_nationality_not_inferred',report['todo'])
    def test_unconfirmed_original_never_uses_even_a_matching_heading(self):
        args=fixture();args[0]['documents'][0]['confirmed']=False;args[3][60]['text']=self.text()
        self.assertFalse(vehicle_candidates(*args)['fields'])
