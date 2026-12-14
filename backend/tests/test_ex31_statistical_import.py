"""Local candidate import contract; no network, production DB or originals."""
import base64, unittest, io, zipfile
try:
    import app.services.ex_goods_import
except ModuleNotFoundError as exc:
    if exc.name not in ('app', 'app.services', 'app.services.ex_goods_import'):
        raise
    raise unittest.SkipTest('EX31 candidate modules are absent in this checkout; run against the documented E: candidate.') from exc
from fastapi import HTTPException
from app.services.ex_goods_import import GoodsFileIn, GoodsTableIn, parse_goods_file, normalize_goods, preview_goods_table
from app.services.party_import import FileIn, parse_file
from app.schemas.paper_data import validate_paper_data
from app.services.ex_mif import validate_mif

class StatisticalImportTests(unittest.TestCase):
    def csv(self,body,header=True):
        return parse_goods_file(GoodsFileIn(filename='synthetic.csv',content=base64.b64encode(body.encode()).decode(),first_row_is_header=header))

    def test_header_and_data_row_modes_include_single_first_row_exactly_once(self):
        body='02071410;Frozen chicken;12.34\n02071420;Other;56.78\n'
        data=self.csv(body,False)
        self.assertEqual((len(data['rows']),data['data_start_row'],data['rows'][0][0]),(2,1,'02071410'))
        self.assertEqual(self.csv('02071410;Frozen chicken;12.34\n',False)['rows'][0][0],'02071410')
        headed=self.csv('commodity_code;description;statistical_value\n'+body)
        self.assertEqual((len(headed['rows']),headed['data_start_row']),(2,2))
        self.assertEqual(headed['preview']['items'][0]['data']['statistical_value'],'12.34')
        self.assertEqual(headed['source']['sha256'].__len__(),64)

    def test_limits_and_unchanged_party_header_default(self):
        row='02071410;Frozen chicken;12.34\n'
        self.assertEqual(len(self.csv(row*500,False)['rows']),500)
        with self.assertRaises(HTTPException):self.csv(row*501,False)
        raw=FileIn(filename='x.csv',content=base64.b64encode(b'name;country\nSynthetic;LT\n').decode())
        self.assertEqual(parse_file(raw)['rows'],[['Synthetic','LT']])

    def test_statistical_amount_is_decimal_not_invoice_and_never_rounded(self):
        for value,expected in [('00012,30','12.3'),('0','0')]:
            r=normalize_goods({'description':'Synthetic','commodity_code':'02071410','statistical_value':value})
            self.assertEqual(r['statistical_value'],expected)
            self.assertNotIn('invoice_amount',r)
        for value in ['-1','1.234','NaN','1e2']:
            with self.assertRaises(ValueError):normalize_goods({'description':'Synthetic','commodity_code':'02071410','statistical_value':value})

    def test_provenance_schema_and_mismatch_check(self):
        paper={'version':1,'profile':'ex-ie515-3.10','statistical_value_source':{'kind':'direct_import','state':'active','currency':'EUR','value':'12.34','source_name':'synthetic.csv','source_sha256':'a'*64,'row':1,'column':3}}
        self.assertEqual(validate_paper_data('GoodsItem',paper),paper)
        with self.assertRaises(ValueError):validate_paper_data('GoodsItem',{**paper,'statistical_value_source':{**paper['statistical_value_source'],'currency':'USD'}})
        g={'tag':'GoodsItem','paper_data':paper,'children':[{'tag':'statisticalValue','text':'12.34'}]}
        tree={'tag':'Declaration','children':[{'tag':'GoodsShipment','children':[g]}]}
        self.assertEqual(validate_mif('ex-ie515-3.10',tree),[])
        g['children'][0]['text']='13'
        self.assertEqual(len(validate_mif('ex-ie515-3.10',tree)),1)

    def test_xlsx_formula_rejected_in_either_first_row_mode(self):
        from openpyxl import Workbook
        for header in (True,False):
            out=io.BytesIO();wb=Workbook();ws=wb.active
            ws.append(['commodity_code','description','statistical_value']);ws.append(['02071410','Synthetic','=1+1']);wb.save(out)
            with self.assertRaises(HTTPException):parse_goods_file(GoodsFileIn(filename='formula.xlsx',content=base64.b64encode(out.getvalue()).decode(),first_row_is_header=header))

    def test_physical_row_numbers_and_constants(self):
        result=self.csv('commodity_code;description;statistical_value\n\n02071410;Synthetic;12.34\n')
        self.assertEqual(result['row_numbers'],[3])
        self.assertEqual(result['preview']['items'][0]['row'],3)
        p=GoodsTableIn(rows=result['rows'],mapping=result['mapping'],constants={'origin':'LT'},row_numbers=[3])
        self.assertEqual(preview_goods_table(p)['items'][0]['data']['origin'],'LT')
        with self.assertRaises(HTTPException):preview_goods_table(p.model_copy(update={'constants':{'description':'Overwrite'}}))
        from openpyxl import Workbook
        out=io.BytesIO();wb=Workbook();ws=wb.active
        ws.append(['commodity_code','description','statistical_value']);ws.cell(row=5,column=1,value='02071410');ws.cell(row=5,column=2,value='Synthetic');ws.cell(row=5,column=3,value='12.34');wb.save(out)
        result=parse_goods_file(GoodsFileIn(filename='physical.xlsx',content=base64.b64encode(out.getvalue()).decode()))
        self.assertEqual(result['row_numbers'],[5])

    def test_profiles_reject_conflicts_unknown_fields_and_duplicate_names(self):
        from app.services.ex_goods_import_profiles import ImportProfile,ProfilesPut
        from pydantic import ValidationError
        for data in [{'mapping':{'description':0},'constants':{'description':'X'}},{'mapping':{'unknown':0}},{'mapping':{'description':0,'commodity_code':0}}]:
            with self.assertRaises(ValidationError):ImportProfile(name='Synthetic',**data)
        with self.assertRaises(ValidationError):ProfilesPut(expected_revision=0,expected_client_id=1,expected_actor_user_id=1,profiles=[ImportProfile(name='A',mapping={}),ImportProfile(name='a',mapping={})])

if __name__=='__main__':unittest.main()
