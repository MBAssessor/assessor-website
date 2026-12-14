"""R1028 against explicitly synthetic correlations, never invented official data."""
import copy
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from app.services.ex_commodity_validation import (
    taric_provides_supplementary, supplementary_status, validate_supplementary_conditions)
from test_ex_commodity_validation import fixture_tree, goods, commodity
from test_ex_conditional_validation import SPEC, SHIP
from test_ex_goods_validation import put_at

DAY = '2026-10-10'  # Existing snapshot lookup day only.
TARGET = SHIP + '/GoodsItem[2]/supplementaryUnits[1]'
CODE = '0101210000'


def fixture(units='3', additional='A', cn='00'):
    tree = fixture_tree()
    put_at(tree, 'additionalDeclarationType', additional)
    put_at(tree, 'GoodsShipment/GoodsItem[2]/CommodityCode/harmonisedSystemSubheadingCode', '010121')
    put_at(tree, 'GoodsShipment/GoodsItem[2]/CommodityCode/combinedNomenclatureCode', cn)
    if units is not None:
        put_at(tree, 'GoodsShipment/GoodsItem[2]/supplementaryUnits', units)
    return tree


class TestSupplementaryConditions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'synthetic-reference.sqlite'
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript('CREATE TABLE lists(id TEXT,kind TEXT); CREATE TABLE entries(list_id TEXT,code TEXT,valid_from TEXT,valid_to TEXT,attributes TEXT);')
            db.executemany('INSERT INTO lists VALUES(?,?)', [('46LT','Correlation'),('419COM','Country'),('17CMP','SimpleItem')])
            for name, codes in [('419COM', ['LT','PL','DE']), ('17CMP', list('ABCD EFXYZUV'.replace(' ','')))]:
                db.executemany('INSERT INTO entries VALUES(?,?,?,?,?)', [(name,c,'2020-01-01','2030-12-31','{}') for c in codes])
        self.write([{'code1':CODE,'code2':'NAR','code6':'1'}])
        self.patcher=patch('app.services.ex_commodity_validation.SNAPSHOT',self.path);self.patcher.start();self.addCleanup(self.patcher.stop)

    def write(self, correlations, start='2020-01-01', end='2030-12-31'):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM entries WHERE list_id='46LT'")
            db.executemany('INSERT INTO entries VALUES(?,?,?,?,?)', [('46LT',str(i),start,end,json.dumps(x)) for i,x in enumerate(correlations)])

    def check(self, tree, **kw):
        before=copy.deepcopy(tree);h=hashlib.sha256(self.path.read_bytes()).hexdigest()
        out=validate_supplementary_conditions(SPEC,tree,**({'on':DAY}|kw))
        self.assertEqual(tree,before);self.assertEqual(hashlib.sha256(self.path.read_bytes()).hexdigest(),h)
        self.assertFalse(out[2]['complete']);self.assertTrue(all(c['rules']==['R1028LT'] and c['source_pages']==[499] for c in out[1]))
        return out

    def status(self,out):return next(c['status'] for c in out[1] if c['path']==TARGET)
    def issues(self,out):return [i for i in out[0] if i['path']==TARGET]

    def test_pure_generic_country_export_and_independent_true(self):
        generic={'code1':CODE,'code2':'NAR','code6':'1'}
        self.assertIs(taric_provides_supplementary(CODE,[None,generic],None),True)
        self.assertIs(taric_provides_supplementary(CODE,[generic|{'code6':'0'}],'PL'),False)
        country=generic|{'code4':'PL'}
        for destination, expected in [('PL',True),('DE',False),('',False),(None,None)]:
            self.assertIs(taric_provides_supplementary(CODE,[country],destination),expected)
        self.assertIsNone(taric_provides_supplementary(CODE,None,'PL'))
        self.assertIsNone(taric_provides_supplementary(None,[generic],'PL'))

    def test_pure_status_formal_required_types_Z_optional_unknown_and_false(self):
        for t in ['A','D','X','Y','U','V']:self.assertEqual(supplementary_status(True,t),'required')
        for t in ['B','C','E','F','Z']:self.assertEqual(supplementary_status(True,t),'optional')
        self.assertEqual(supplementary_status(True,None),'pending')
        for t in ['Z',None,'A']:self.assertEqual(supplementary_status(False,t),'prohibited')
        self.assertEqual(supplementary_status(None,'A'),'pending')

    def test_required_omitted_empty_and_valid_positive_units(self):
        for units in [None,'',' ']:
            out=self.check(fixture(units));self.assertEqual(self.status(out),'required');self.assertEqual(len(self.issues(out)),1)
        for units in ['1','3.000000','0.000001']:
            out=self.check(fixture(units));self.assertEqual(self.status(out),'required');self.assertFalse(self.issues(out))

    def test_nonexistent_or_import_only_relation_prohibits_used_units(self):
        for rows in [[{'code1':'0101290000','code2':'NAR','code6':'1'}], [{'code1':CODE,'code2':'NAR','code6':'0'}]]:
            self.write(rows);out=self.check(fixture());self.assertEqual(self.status(out),'prohibited');self.assertEqual(len(self.issues(out)),1)
            self.assertFalse(self.issues(self.check(fixture(None))))

    def test_country_specific_item_or_shipment_and_no_other_item_fallback(self):
        self.write([{'code1':CODE,'code2':'NAR','code6':'1','code4':'PL'}])
        for path in ['GoodsShipment/countryOfDestination','GoodsShipment/GoodsItem[2]/countryOfDestination']:
            tree=fixture();put_at(tree,path,'PL');self.assertEqual(self.status(self.check(tree)),'required')
        tree=fixture();put_at(tree,'GoodsShipment/GoodsItem[1]/countryOfDestination','PL')
        self.assertEqual(self.status(self.check(tree)),'prohibited')
        tree=fixture();put_at(tree,'GoodsShipment/countryOfDestination','DE')
        self.assertEqual(self.status(self.check(tree)),'prohibited')

    def test_unknown_and_both_destination_levels_pending_unless_generic_row(self):
        row={'code1':CODE,'code2':'NAR','code6':'1','code4':'PL'};self.write([row])
        for value in ['ZZ',' PL']:
            t=fixture();put_at(t,'GoodsShipment/countryOfDestination',value);self.assertEqual(self.status(self.check(t)),'pending')
        t=fixture();put_at(t,'GoodsShipment/countryOfDestination','PL');put_at(t,'GoodsShipment/GoodsItem[2]/countryOfDestination','DE')
        self.assertEqual(self.status(self.check(t)),'pending')
        self.write([row,{'code1':CODE,'code2':'NAR','code6':'1'}]);self.assertEqual(self.status(self.check(t)),'required')

    def test_Z_optional_invalid_or_missing_type_pending_when_provided(self):
        self.assertEqual(self.status(self.check(fixture(additional='Z'))),'optional')
        for t in ['','?',None]:
            tree=fixture(additional=t or '')
            if t is None:tree['children']=[n for n in tree['children'] if n['tag']!='additionalDeclarationType']
            self.assertEqual(self.status(self.check(tree)),'pending');self.assertFalse(self.issues(self.check(tree)))
        for t in ['B','C','E','F']:self.assertEqual(self.status(self.check(fixture(additional=t))),'optional')

    def test_missing_invalid_group_parts_or_unavailable_hs_unknown(self):
        for tag,value in [('harmonisedSystemSubheadingCode',''),('harmonisedSystemSubheadingCode',' 010121'),('combinedNomenclatureCode','0?')]:
            t=fixture();next(n for n in commodity(t)['children'] if n['tag']==tag)['text']=value
            self.assertEqual(self.status(self.check(t)),'pending')
        t=fixture();goods(t)['children']=[n for n in goods(t)['children'] if n['tag']!='CommodityCode'];self.assertEqual(self.status(self.check(t)),'pending')
        self.assertEqual(self.status(self.check(fixture(),unavailable_lists=['435COM'])),'pending')

    def test_date_boundaries_and_no_dated_source_unknown_not_false(self):
        for day in ['2020-01-01','2030-12-31']:self.assertEqual(self.status(self.check(fixture(),on=day)),'required')
        for day in ['2019-12-31','2031-01-01',None,'2026-02-30']:
            out=self.check(fixture(),on=day);self.assertEqual(self.status(out),'pending');self.assertFalse(self.issues(out))
        self.write([{'code1':CODE,'code2':'NAR','code6':'1'}],start='',end='')
        self.assertEqual(self.status(self.check(fixture())),'required')

    def test_missing_wrongkind_or_unavailable_correlation_unknown(self):
        for missing in [['46LT'],['snapshot']]:self.assertEqual(self.status(self.check(fixture(),unavailable_lists=missing)),'pending')
        with closing(sqlite3.connect(self.path)) as db,db:db.execute("UPDATE lists SET kind='SimpleItem' WHERE id='46LT'")
        self.assertEqual(self.status(self.check(fixture())),'pending')
        with patch('app.services.ex_commodity_validation.SNAPSHOT',self.path.with_name('missing.sqlite')):
            self.assertEqual(self.status(self.check(fixture())),'pending')

    def test_malformed_correlation_attributes_never_produce_false(self):
        for row in [None,{}, {'code1':CODE,'code6':'1'}, {'code1':CODE,'code2':'NAR','code6':'?'}, {'code1':CODE,'code2':'NAR','code6':'1','code4':None}]:
            self.write([row]);out=self.check(fixture());self.assertEqual(self.status(out),'pending');self.assertFalse(self.issues(out))

    def test_invalid_quantity_is_pending_required_format_not_zero(self):
        for units in ['0','-1','NaN','1.0000001','12345678901234567']:
            out=self.check(fixture(units));self.assertEqual(self.status(out),'pending');self.assertFalse(self.issues(out))

    def test_other_item_order_and_inverse_restore(self):
        before=fixture();changed=copy.deepcopy(before);n=goods(changed);at=next(i for i,c in enumerate(n['children']) if c['tag']=='supplementaryUnits');leaf=n['children'].pop(at)
        restored=copy.deepcopy(changed);goods(restored)['children'].insert(at,copy.deepcopy(leaf))
        self.assertEqual(restored,before);self.assertEqual(goods(changed,1),goods(before,1))
        reports=[self.check(t) for t in [before,changed,restored,copy.deepcopy(restored)]]
        self.assertEqual(reports[0],reports[2]);self.assertEqual(reports[0],reports[3]);self.assertEqual(len(self.issues(reports[1])),1)

    def test_other_profiles_do_not_inherit_rule(self):
        self.assertEqual(validate_supplementary_conditions({'id':'other'},{}),([],[],{'rules':[],'complete':False,'unavailable_lists':[],'notes':[]}))
