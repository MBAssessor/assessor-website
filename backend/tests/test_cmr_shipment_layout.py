from copy import deepcopy
import unittest
from app.domain.document_register.cmr_shipment_layout import extract,invoice_number
from test_document_layout_tables import context,word


def fixture(*,plate='QC8747/PN292',confidence=95,place_confidence=95):
    specs=[word(n,50,y,15,10) for n,y in [('2',150),('3',250),('4',330),('6',480),('21',730),('25',880)]]
    specs += [word('Documents',80,400,70),word('Invoice',50,420,55),word('No:',110,420,25),word('AVP6953836',160,420,100),
        word('FCA',180,704,25,10,75),word('Vilnius',220,704,60,10,place_confidence),
        word('Registration',100,882,70),word('number',180,882,40),word(plate,50,901,140,10,confidence)]
    review,doc,layout=context([specs],width=700,height=1000);doc['document_kind']='cmr'
    return review,doc,layout


class CmrShipmentLayoutTests(unittest.TestCase):
    def labelled(self, confidence=95, marker='No.:', second=False):
        specs=[word('Pridedami',80,365,60),word('dokumentai',145,365,70),
               word('Documents',80,380,70),word('Invoice',50,402,55),
               word(marker,110,402,25),word('AVP6955852',160,402,100,10,confidence)]
        if second:specs.append(word('AVP9999999',265,402,65))
        review,doc,layout=context([specs],width=700,height=1000);doc['document_kind']='cmr'
        return review,doc,layout

    def test_labelled_box5_survives_missing_other_box_numbers(self):
        values=self.labelled();before=deepcopy(values);r=extract(*values)
        self.assertEqual(r['invoice_reference']['value'],'AVP6955852')
        e=r['invoice_reference']['evidence']
        self.assertEqual(values[0]['text'][e['start']:e['end']],e['raw_value'])
        self.assertEqual(r['fields'],{});self.assertIn('cmr_grid_unavailable',r['todo'])
        self.assertEqual(values,before)

    def test_labelled_box5_requires_explicit_marker_unique_number_and_confidence(self):
        for values in (self.labelled(confidence=84),self.labelled(marker='TIN:'),self.labelled(second=True)):
            self.assertIsNone(extract(*values)['invoice_reference'])
        values=self.labelled();next(w for w in values[2]['words'] if w['text']=='dokumentai')['confidence']=84
        self.assertIsNone(extract(*values)['invoice_reference'])

    def test_labelled_box5_does_not_borrow_from_right_column_or_another_page(self):
        values=self.labelled();next(w for w in values[2]['words'] if w['text']=='AVP6955852')['left']=400
        self.assertIsNone(extract(*values)['invoice_reference'])
        values=self.labelled();values[1]['page_start']=values[1]['page_end']=2
        self.assertIsNone(extract(*values)['invoice_reference'])

    def test_exact_roles_and_real_spans_without_changing_originals(self):
        values=fixture();before=deepcopy(values);result=extract(*values)
        self.assertEqual(result['fields']['incoterm_place']['value'],'Vilnius')
        self.assertEqual(result['fields']['vehicle']['value'],'QC8747/PN292')
        self.assertEqual(result['invoice_reference']['value'],'AVP6953836')
        for value in [result['invoice_reference'],*result['fields'].values()]:
            evidence=value['evidence'];self.assertEqual(values[0]['text'][evidence['start']:evidence['end']],evidence['raw_value'])
        self.assertEqual(values,before);self.assertFalse(result['country_inferred'])

    def test_low_confidence_O_is_not_changed_to_Q_or_proposed(self):
        result=extract(*fixture(plate='OC8747/PN292',confidence=50.44))
        self.assertNotIn('vehicle',result['fields']);self.assertEqual(result['fields']['incoterm_place']['value'],'Vilnius')

    def test_low_confidence_place_and_unreliable_grid_remain_todo(self):
        self.assertNotIn('incoterm_place',extract(*fixture(place_confidence=84))['fields'])
        values=fixture();next(w for w in values[2]['words'] if w['text']=='21')['confidence']=79
        self.assertEqual(extract(*values)['fields'],{})

    def test_other_boxes_addresses_bank_tokens_or_other_invoice_do_not_supply_roles(self):
        values=fixture();words=values[2]['words']
        next(w for w in words if w['text']=='Vilnius')['top']=180
        next(w for w in words if w['text']=='QC8747/PN292')['left']=400
        result=extract(*values);self.assertEqual(result['fields'],{})
        values=fixture();next(w for w in values[2]['words'] if w['text']=='AVP6953836')['top']=600
        self.assertIsNone(extract(*values)['invoice_reference'])

    def test_bad_layout_SHA_and_page_scope_are_not_accepted(self):
        values=fixture();values[2]['source_sha256']='b'*64
        with self.assertRaises(ValueError):extract(*values)
        values=fixture();values[1]['page_end']=2
        self.assertEqual(extract(*values)['fields'],{})

    def test_invoice_match_is_exact_after_only_explicit_number_marker_normalization(self):
        self.assertEqual(invoice_number('AVP No.6953836'),invoice_number('AVP6953836'))
        self.assertNotEqual(invoice_number('6953836'),invoice_number('AVP6953836'))
        self.assertNotEqual(invoice_number('AVP69538360'),invoice_number('AVP6953836'))
        self.assertEqual(invoice_number('NORTH123'),'NORTH123')
        self.assertNotEqual(invoice_number('NORTH123'),invoice_number('RTH123'))
