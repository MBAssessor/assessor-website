from copy import deepcopy
import unittest
from app.domain.document_register.reviewed_conditions import prepare

REF={'on':'2026-11-02','snapshot_sha256':'a'*64,
 'codes':{'446COM':{'10','31'},'445COM':{'00','71'},'17CMP':{'A','B'}},
 'pairs':[{'code1':'10','code2':'00'},{'code1':'31','code2':'71'}]}
def line(identity='line1',**values):
 return {'line_id':identity,'conditions':{'procedure':'10','previous_procedure':'00','additional_declaration_type':'A',**values}}

class ReviewedConditionsTests(unittest.TestCase):
    def test_reviewed_procedure_pair_and_common_additional_type_have_distinct_provenance(self):
        rows=[line()];before=deepcopy(rows);r=prepare(rows,{'goods_revision':3},REF)
        self.assertEqual(rows,before)
        self.assertEqual({key:field['value'] for key,field in r['items']['line1']['fields'].items()},
                         {'procedure':'10','previous_procedure':'00'})
        self.assertEqual(r['scope_fields'][0]['value'],'A')
        self.assertEqual(r['scope_fields'][0]['source']['kind'],'reviewed_goods_conditions')
        self.assertFalse(r['automatic_save'] or r['ready_for_submission'])
    def test_missing_previous_procedure_does_not_turn_into_zero(self):
        row=line();row['conditions'].pop('previous_procedure');r=prepare([row],{},REF)
        self.assertNotIn('previous_procedure',r['items']['line1']['fields'])
    def test_invalid_pair_maps_neither_procedure(self):
        r=prepare([line(previous_procedure='71')],{},REF)
        self.assertFalse(r['items']['line1']['fields']);self.assertTrue(r['todo'])
    def test_missing_reference_does_not_promote_operator_text_to_a_valid_code(self):
        r=prepare([line()],{},None);self.assertFalse(r['scope_fields']);self.assertFalse(r['items']['line1']['fields'])
    def test_differing_or_missing_additional_types_do_not_fill_a_global_field(self):
        for other in [line('line2',additional_declaration_type='B'),{'line_id':'line2','conditions':None}]:
            r=prepare([line(),other],{},REF);self.assertFalse(r['scope_fields'])
            self.assertIn('additional_declaration_type',r['items']['line1']['unmapped_keys'])
    def test_unknown_condition_keys_are_not_discarded_or_mapped(self):
        r=prepare([line(future_condition='preserve')],{},REF)
        self.assertIn('future_condition',r['items']['line1']['unmapped_keys'])
    def test_declaration_type_is_not_guessed_from_export_procedure(self):
        r=prepare([line(declaration_type='EX')],{},REF)
        self.assertTrue(all(f['field']!='declaration_type' for f in r['scope_fields']))
        self.assertIn('declaration_type',r['items']['line1']['unmapped_keys'])
    def test_foreign_code_and_non_ascii_digits_remain_unmapped(self):
        for value in ['99','١٠',10,' 10']:
            r=prepare([line(procedure=value)],{},REF);self.assertFalse(r['items']['line1']['fields'])
