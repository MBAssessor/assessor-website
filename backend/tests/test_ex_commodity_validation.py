from ex_rule_coverage_assertions import assert_ex_rule_coverage
import copy
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api.v1.endpoints.record_templates import router
from app.core.deps import get_current_user
from app.services.customs_forms import blank, profile
from app.services.ex_commodity_validation import SNAPSHOT, validate_commodity_conditions
from test_ex_conditional_validation import document, SPEC, SHIP
from test_ex_goods_validation import put_at

DAY = '2026-10-10'
ITEM2 = SHIP + '/GoodsItem[2]'
HS2 = ITEM2 + '/CommodityCode[1]/harmonisedSystemSubheadingCode[1]'
CN2 = ITEM2 + '/CommodityCode[1]/combinedNomenclatureCode[1]'


def fixture_tree():
    tree = document(procedures=('10', '10'))
    for i in (1, 2):
        for tag, value in [('harmonisedSystemSubheadingCode', '020711'), ('combinedNomenclatureCode', '90')]:
            put_at(tree, f'GoodsShipment/GoodsItem[{i}]/CommodityCode/{tag}', value)
        for tag, value in [('sequenceNumber', '1'), ('typeOfPackages', 'BX'), ('numberOfPackages', str(i)), ('shippingMarks', f'KEEP-{i}')]:
            put_at(tree, f'GoodsShipment/GoodsItem[{i}]/Packaging/{tag}', value)
    return tree


def goods(tree, index=2):
    shipment = next(n for n in tree['children'] if n['tag'] == 'GoodsShipment')
    return [n for n in shipment['children'] if n['tag'] == 'GoodsItem'][index - 1]


def commodity(tree):
    return next(n for n in goods(tree)['children'] if n['tag'] == 'CommodityCode')


def change_cn(tree, value):
    next(n for n in commodity(tree)['children'] if n['tag'] == 'combinedNomenclatureCode')['text'] = value


class TestCommodityConditions(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'synthetic-reference.sqlite'
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript('CREATE TABLE lists(id TEXT,kind TEXT); CREATE TABLE entries(list_id TEXT,code TEXT,valid_from TEXT,valid_to TEXT,attributes TEXT);')
            db.execute("INSERT INTO lists VALUES('16LT','CommodityCode')")
            for cn, export, suffix, start, end in [
                ('90', '1', '80', '2020-01-01', '2030-12-31'),
                ('91', '0', '80', '2020-01-01', '2030-12-31'),
                ('92', '1', '10', '2020-01-01', '2030-12-31'),
                ('93', '1', '80', '2020-01-01', '2020-12-31'),
                ('94', '1', '80', '2099-01-01', ''),
                ('99', '1', '80', '2020-01-01', ''),
            ]:
                code = '020711' + cn + '00'
                db.execute('INSERT INTO entries VALUES(?,?,?,?,?)', ('16LT', code, start, end,
                    json.dumps({'code': code, 'export': export, 'suffix': suffix})))
        self.patcher = patch('app.services.ex_commodity_validation.SNAPSHOT', self.path)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def check(self, tree, **kwargs):
        before = copy.deepcopy(tree)
        source_before = hashlib.sha256(self.path.read_bytes()).hexdigest()
        report = validate_commodity_conditions(SPEC, tree, **({'on': DAY} | kwargs))
        self.assertEqual(tree, before)
        self.assertEqual(hashlib.sha256(self.path.read_bytes()).hexdigest(), source_before)
        self.assertFalse(report[2]['complete'])
        self.assertTrue(all(c['rules'] == ['R942LT'] and c['source_pages'] == [478] for c in report[1]))
        return report

    def test_positive_export_and_suffix_are_checked_for_each_item(self):
        issues, conditions, coverage = self.check(fixture_tree())
        self.assertEqual(issues, [])
        self.assertEqual([c['status'] for c in conditions], ['constraint', 'constraint'])
        self.assertEqual(conditions[1]['path'], HS2)
        self.assertEqual(coverage['on'], DAY)

    def test_export_zero_suffix_wrong_nonexistent_expired_and_future_code(self):
        for cn in ['91', '92', '93', '94', '95']:
            with self.subTest(cn=cn):
                tree = fixture_tree(); change_cn(tree, cn)
                issues, conditions, _ = self.check(tree)
                self.assertEqual([i['path'] for i in issues], [HS2])
                self.assertIn('020711' + cn + '00', issues[0]['message'])
                self.assertEqual(issues[0]['rules'], ['R942LT'])
                self.assertEqual(conditions[0]['status'], 'constraint')

    def test_boundaries_are_inclusive_and_empty_dates_follow_existing_contract(self):
        for day in ['2020-01-01', '2030-12-31']:
            self.assertEqual(self.check(fixture_tree(), on=day)[0], [])
        self.assertEqual(len(self.check(fixture_tree(), on='2031-01-01')[2]['unavailable_lists']), 0)
        self.assertEqual(len(self.check(fixture_tree(), on='2031-01-01')[0]), 2)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE entries SET valid_from='',valid_to='' WHERE code='0207119000'")
        self.assertEqual(self.check(fixture_tree(), on='2010-01-01')[0], [])

    def test_missing_group_is_pending_without_invented_value_issue(self):
        tree = fixture_tree();goods(tree)['children'] = [n for n in goods(tree)['children'] if n['tag'] != 'CommodityCode']
        issues, conditions, _ = self.check(tree)
        self.assertEqual(issues, [])
        self.assertEqual(conditions[1]['path'], ITEM2 + '/CommodityCode')
        self.assertEqual(conditions[1]['status'], 'pending')

    def test_missing_empty_invalid_and_previously_rejected_parts_stay_pending(self):
        for tag, text, path in [('harmonisedSystemSubheadingCode', '', HS2), ('combinedNomenclatureCode', '', CN2),
                                ('harmonisedSystemSubheadingCode', '02071', HS2), ('combinedNomenclatureCode', '900', CN2)]:
            with self.subTest(tag=tag, text=text):
                tree = fixture_tree();next(n for n in commodity(tree)['children'] if n['tag'] == tag)['text'] = text
                issues, conditions, _ = self.check(tree)
                self.assertEqual(issues, [])
                self.assertEqual(conditions[1]['path'], path)
                self.assertEqual(conditions[1]['status'], 'pending')
        tree = fixture_tree();commodity(tree)['children'] = [n for n in commodity(tree)['children'] if n['tag'] != 'combinedNomenclatureCode']
        self.assertEqual(self.check(tree)[1][1]['status'], 'pending')
        for path in [HS2, CN2]:
            self.assertEqual(self.check(fixture_tree(), existing_issues=[{'path': path}])[1][1]['status'], 'pending')

    def test_unavailable_hs_or_16lt_source_stays_pending(self):
        for unavailable in [['435COM'], ['16LT'], ['snapshot']]:
            issues, conditions, _ = self.check(fixture_tree(), unavailable_lists=unavailable)
            self.assertEqual(issues, [])
            self.assertTrue(all(c['status'] == 'pending' for c in conditions))
        with patch('app.services.ex_commodity_validation.SNAPSHOT', self.path.with_name('absent.sqlite')):
            issues, conditions, coverage = self.check(fixture_tree())
            self.assertEqual(coverage['unavailable_lists'], ['16LT'])
            self.assertEqual(issues, [])
            self.assertTrue(all(c['status'] == 'pending' for c in conditions))

    def test_missing_wrong_kind_or_empty_dated_list_stays_pending(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            initial_lists = db.execute('SELECT * FROM lists').fetchall()
            initial_entries = db.execute('SELECT * FROM entries').fetchall()
        for statement in ["DELETE FROM lists", "UPDATE lists SET kind='SimpleItem'", "DELETE FROM entries"]:
            with self.subTest(statement=statement):
                with closing(sqlite3.connect(self.path)) as db, db:
                    db.execute('DELETE FROM lists');db.execute('DELETE FROM entries')
                    db.executemany('INSERT INTO lists VALUES(?,?)', initial_lists)
                    db.executemany('INSERT INTO entries VALUES(?,?,?,?,?)', initial_entries)
                    db.execute(statement)
                issues, conditions, coverage = self.check(fixture_tree())
                self.assertEqual(issues, [])
                self.assertEqual(coverage['unavailable_lists'], ['16LT'])
                self.assertTrue(all(c['status'] == 'pending' for c in conditions))

    def test_unreadable_or_incomplete_source_schema_is_pending(self):
        wrong = Path(self.temp.name) / 'wrong-schema.sqlite'
        with closing(sqlite3.connect(wrong)) as db, db:db.execute('CREATE TABLE unrelated(value TEXT)')
        corrupt = Path(self.temp.name) / 'corrupt.sqlite';corrupt.write_text('NOT A DATABASE')
        for path in [wrong, corrupt]:
            with patch('app.services.ex_commodity_validation.SNAPSHOT', path):
                issues, conditions, coverage = self.check(fixture_tree())
                self.assertEqual(issues, [])
                self.assertEqual(coverage['unavailable_lists'], ['16LT'])
                self.assertTrue(all(c['status'] == 'pending' for c in conditions))

    def test_missing_or_invalid_check_date_is_not_guessed(self):
        for day in [None, '', 'unknown', '2026-02-30', '2026-1-1']:
            issues, conditions, coverage = self.check(fixture_tree(), on=day)
            self.assertEqual(issues, [])
            self.assertTrue(all(c['status'] == 'pending' for c in conditions))
            self.assertEqual(coverage['on'], day)

    def test_malformed_row_attributes_stay_pending_without_false_rejection(self):
        for attributes in ['{broken', '[]', json.dumps({'code': '0207119000', 'suffix': '80'}),
                           json.dumps({'code': 'OTHER', 'export': '1', 'suffix': '80'})]:
            with closing(sqlite3.connect(self.path)) as db, db:db.execute("UPDATE entries SET attributes=? WHERE code='0207119000'", (attributes,))
            issues, conditions, _ = self.check(fixture_tree())
            self.assertEqual(issues, [])
            self.assertTrue(all(c['status'] == 'pending' for c in conditions))

    def test_any_matching_export80_row_satisfies_rule(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('INSERT INTO entries VALUES(?,?,?,?,?)', ('16LT', '0207119200', '', '', json.dumps({'code': '0207119200', 'export': '1', 'suffix': '80'})))
        tree = fixture_tree();change_cn(tree, '92')
        self.assertEqual(self.check(tree)[0], [])

    def test_restore_repeated_restore_preserves_both_items_and_packaging(self):
        tree = fixture_tree();baseline = copy.deepcopy(tree);before = self.check(tree)
        change_cn(tree, '91');self.assertEqual(len(self.check(tree)[0]), 1)
        self.assertEqual(goods(tree, 1), goods(baseline, 1))
        self.assertEqual([n for n in goods(tree)['children'] if n['tag'] == 'Packaging'], [n for n in goods(baseline)['children'] if n['tag'] == 'Packaging'])
        change_cn(tree, '90');self.assertEqual(tree, baseline)
        self.assertEqual(self.check(tree), before);self.assertEqual(self.check(tree), before)

    def test_non_ex_profiles_do_not_gain_this_rule(self):
        for fid in ['im-ie415-3.10', 'tr-cc015c-4.00']:
            spec = profile(fid);result = validate_commodity_conditions(spec, blank(spec['tree']), on=DAY)
            self.assertEqual((result[0], result[1], result[2]['rules']), ([], [], []))

    def test_real_available_source_positive_is_not_latest_or_global_pass(self):
        with patch('app.services.ex_commodity_validation.SNAPSHOT', SNAPSHOT):
            issues, conditions, coverage = self.check(fixture_tree())
            self.assertEqual(issues, [])
            self.assertTrue(all(c['status'] == 'constraint' for c in conditions))
            self.assertFalse(coverage['complete'])

    def test_actual_route_reports_precise_rule_and_path_and_preserves_tree(self):
        app = FastAPI();app.include_router(router, prefix='/api')
        app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=1, client_id=1, role=SimpleNamespace(name='admin'))
        tree = fixture_tree();baseline = copy.deepcopy(tree)
        def check(client):
            source = copy.deepcopy(tree)
            response = client.post('/api/record-templates/forms/check', json={'profile_id': SPEC['id'], 'request_id': 'dcde712b-0890-4e19-b4c2-40d0493201b5', 'declaration': tree})
            self.assertEqual(response.status_code, 200);self.assertEqual(tree, source)
            report = response.json();self.assertFalse(report['business_rules_checked']);self.assertFalse(report['ready_for_submission']);self.assertFalse(report['conditional_checks']['complete'])
            self.assertEqual(report['conditional_checks']['rules'].count('R942LT'), 1)
            assert_ex_rule_coverage(self, report)
            return report
        with TestClient(app) as client:
            before = check(client)
            self.assertFalse(any(i.get('kind') == 'conditional' and i['rules'] == ['R942LT'] for i in before['issues']))
            for cn in ['91', '92', '93', '94', '95']:
                change_cn(tree, cn);after = check(client)
                target = [i for i in after['issues'] if i.get('kind') == 'conditional' and i['rules'] == ['R942LT']]
                self.assertEqual([i['path'] for i in target], [HS2])
                self.assertEqual(target[0]['source_pages'], [478])
            change_cn(tree, '90');self.assertEqual(tree, baseline)
            self.assertEqual(check(client), before);self.assertEqual(check(client), before)
            goods(tree)['children'] = [n for n in goods(tree)['children'] if n['tag'] != 'CommodityCode']
            report = check(client)
            self.assertTrue(any(i['path'] == ITEM2 + '/CommodityCode' and i['rules'] == [] for i in report['issues']))
            self.assertTrue(any(c['path'] == ITEM2 + '/CommodityCode' and c['rules'] == ['R942LT'] and c['status'] == 'pending' for c in report['field_conditions']))


if __name__ == '__main__':
    unittest.main()
