import unittest
from app.services.customs_code_validation import validate_codes

def node(tag,text='',children=None):return {'tag':tag,'text':text,'children':children or []}
def schema(tag,children=None,code=None,rules=None):return {'tag':tag,'label':tag,'children':children or [],'codelist':code,'rules':rules or []}

class TestCodeValidation(unittest.TestCase):
    def test_goods_rules_are_scoped_per_item(self):
        proc=schema('Procedure',[schema('requestedProcedure',code='446COM',rules=['R971LT'])])
        spec={'tree':schema('Declaration',[schema('declarationType'),schema('additionalDeclarationType'),schema('GoodsItem',[proc])]),'rules':{}}
        tree=node('Declaration',children=[node('declarationType','EX'),node('additionalDeclarationType','A'),node('GoodsItem',children=[node('Procedure',children=[node('requestedProcedure','10')])]),node('GoodsItem',children=[node('Procedure',children=[node('requestedProcedure','76')])])])
        issues,coverage=validate_codes(spec,tree)
        mismatch=[i for i in issues if 'R971LT' in i['rules']]
        self.assertEqual(len(mismatch),1)
        self.assertIn('GoodsItem[2]',mismatch[0]['path'])
        self.assertEqual(coverage['checked_values'],2)
    def test_unknown_list_is_not_reported_as_valid(self):
        spec={'tree':schema('Declaration',[schema('code',code='CL_MISSING')]),'rules':{}}
        issues,coverage=validate_codes(spec,node('Declaration',children=[node('code','X')]))
        self.assertEqual(issues,[])
        self.assertEqual(coverage['unavailable_lists'],['CL_MISSING'])
