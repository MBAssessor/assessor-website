"""Approved manual EX cost metadata: saved versions, identity, copy and rejection."""

import copy
import json
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import text

from test_customs_forms import TestCustomsForms
from test_records_api import _request
from app.api.v1.endpoints.record_templates import (
    ArchiveCopyIn, CustomsFormEdit, CustomsFormIn, CustomsMessageIn,
    check_customs_form, copy_archive_template, edit_customs_form,
    get_template_draft, save_customs_form, save_customs_message,
    start_record_form, template_history,
)
from app.services.customs_forms import blank, profile
from app.services.ex_editor_metadata import reconcile_ex_metadata


PATH1 = 'Declaration/GoodsShipment[1]/GoodsItem[1]'
PATH2 = 'Declaration/GoodsShipment[1]/GoodsItem[2]'
SHIPMENT = 'Declaration/GoodsShipment[1]'


def tree(two=True):
    result = blank(profile('ex-ie515-3.10')['tree'])
    if two:
        shipment = next(node for node in result['children'] if node['tag'] == 'GoodsShipment')
        first = next(node for node in shipment['children'] if node['tag'] == 'GoodsItem')
        next(node for node in first['children'] if node['tag'] == 'descriptionOfGoods')['text'] = 'Prekė A'
        second = copy.deepcopy(first)
        next(node for node in second['children'] if node['tag'] == 'descriptionOfGoods')['text'] = 'Prekė B'
        shipment['children'].append(second)
    return result


def identities(first, second=None):
    rows = [{'goods_id': str(first), 'path': PATH1}]
    if second is not None:
        rows.append({'goods_id': str(second), 'path': PATH2})
    return rows


def costs(first, second, *, line_ids=None):
    line_ids = line_ids or (uuid4(), uuid4())
    return {'shipment_path': SHIPMENT, 'mode': 'manual', 'lines': [
        {'line_id': str(line_ids[0]), 'label': 'Transporto papildomos išlaidos',
         'total_amount_text': '0012.3400',
         'items': [{'goods_id': str(first), 'amount_text': '0007.3400'},
                   {'goods_id': str(second), 'amount_text': None}]},
        {'line_id': str(line_ids[1]), 'label': 'Sandėlio papildomos išlaidos',
         'items': [{'goods_id': str(first), 'amount_text': '0'}]},
    ]}


class TestExMifManualCosts(TestCustomsForms):
    def setUp(self):
        super().setUp()
        # Local SQL unit fixture has no lxml; the separate ASGI run uses the real inspector.
        mocked = patch('app.services.customs_forms.inspect', return_value={'issues': []})
        mocked.start()
        self.addCleanup(mocked.stop)

    def test_create_reopen_version_history_and_legacy_omission(self):
        a, b = uuid4(), uuid4()
        declaration = tree()
        original_costs = costs(a, b)
        invoice = [{'goods_id': str(a), 'invoice_amount_text': '00100.2300'}]
        with self.SessionLocal() as db:
            created = save_customs_form(CustomsFormIn(profile_id='ex-ie515-3.10', request_id=uuid4(),
                declaration=declaration, goods_identity_v1=identities(a, b),
                mif_item_invoice_v1=invoice, mif_non_insurance_costs_v1=original_costs),
                _request(), db, self.admin)
            first = get_template_draft(created['id'], db, self.admin)
            self.assertEqual(first['mif_non_insurance_costs_v1'], original_costs)
            self.assertNotIn('total_amount_text', first['mif_non_insurance_costs_v1']['lines'][1])
            self.assertIsNone(first['mif_non_insurance_costs_v1']['lines'][0]['items'][1]['amount_text'])
            self.assertEqual(first['mif_non_insurance_costs_v1']['lines'][1]['items'][0]['amount_text'], '0')
            self.assertEqual(first['mif_item_invoice_v1'], invoice)
            changed = copy.deepcopy(original_costs)
            changed['lines'][0]['items'][0]['amount_text'] = '0008.3400'
            changed['lines'][1]['total_amount_text'] = None
            second = edit_customs_form(created['id'], CustomsFormEdit(
                base_dataset_id=first['dataset_id'], declaration=declaration,
                reason='Tik rankinių MIF išlaidų pataisa',
                mif_non_insurance_costs_v1=changed), _request(), db, self.admin)
            self.assertEqual(second['version_no'], 2)
            self.assertEqual(second['declaration'], declaration)
            self.assertEqual(second['lrn'], first['lrn'])
            self.assertEqual(second['mif_non_insurance_costs_v1'], changed)
            old_data = json.loads(db.execute(text('SELECT dataset_json FROM record_datasets WHERE id=:id'),
                                            {'id': first['dataset_id']}).scalar_one())
            self.assertEqual(old_data['metadata']['mif_non_insurance_costs_v1'], original_costs)
            history = template_history(created['id'], before_id=None, limit=20, db=db, current_user=self.admin)
            edited = next(row for row in history['items'] if row['version_no'] == 2)
            cost_changes = [row for row in edited['changes'] if row['field'] == 'MIF ne draudimo išlaidų eilutė']
            self.assertEqual(len(cost_changes), 2)
            for row in cost_changes:
                self.assertIsInstance(row['before'], str)
                self.assertIsInstance(row['after'], str)
                self.assertNotIn('[object Object]', row['before'] + row['after'])
                for line in changed['lines']:
                    self.assertNotIn(line['line_id'], row['before'] + row['after'])
                self.assertNotIn(str(a), row['before'] + row['after'])
                self.assertNotIn(str(b), row['before'] + row['after'])
            previous_text = ' '.join(row['before'] for row in cost_changes)
            current_text = ' '.join(row['after'] for row in cost_changes)
            self.assertIn('Įvesta 0007.3400', previous_text)
            self.assertIn('Įvesta 0008.3400', current_text)
            self.assertIn('Prekė 2: Patvirtinta tuščia', current_text)
            self.assertIn('bendra suma: Patvirtinta tuščia', current_text)
            self.assertIn('Prekė 2: Neįvesta', current_text)
            self.assertIn('Prekė 1: Įvesta 0', current_text)
            with self.assertRaises(HTTPException) as stale:
                edit_customs_form(created['id'], CustomsFormEdit(base_dataset_id=first['dataset_id'],
                    declaration=declaration, reason='Pasenusi versija', mif_non_insurance_costs_v1=changed),
                    _request(), db, self.admin)
            self.assertEqual(stale.exception.status_code, 409)
            altered = copy.deepcopy(declaration)
            next(node for node in altered['children'] if node['tag'] == 'declarationType')['text'] = 'EX'
            legacy = edit_customs_form(created['id'], CustomsFormEdit(base_dataset_id=second['dataset_id'],
                declaration=altered, reason='Senas klientas praleido išlaidas'), _request(), db, self.admin)
            self.assertEqual(legacy['mif_non_insurance_costs_v1'], changed)
            self.assertEqual(legacy['mif_item_invoice_v1'], invoice)

    def test_remove_and_add_goods_prunes_only_removed_item_without_balancing(self):
        a, b, c = uuid4(), uuid4(), uuid4()
        declaration = tree()
        source_costs = {'shipment_path': SHIPMENT, 'mode': 'manual', 'lines': [
            {'line_id': str(uuid4()), 'label': 'Neperbalansuoti', 'total_amount_text': '100.00',
             'items': [{'goods_id': str(a), 'amount_text': '40.00'},
                       {'goods_id': str(b), 'amount_text': '60.00'}]}]}
        with self.SessionLocal() as db:
            created = save_customs_form(CustomsFormIn(profile_id='ex-ie515-3.10', request_id=uuid4(),
                declaration=declaration, goods_identity_v1=identities(a, b),
                mif_non_insurance_costs_v1=source_costs), _request(), db, self.admin)
            first = get_template_draft(created['id'], db, self.admin)
            removed = copy.deepcopy(declaration)
            shipment = next(node for node in removed['children'] if node['tag'] == 'GoodsShipment')
            shipment['children'] = [node for node in shipment['children']
                                    if node['tag'] != 'GoodsItem' or next(
                                        child for child in node['children'] if child['tag'] == 'descriptionOfGoods')['text'] != 'Prekė A']
            second = edit_customs_form(created['id'], CustomsFormEdit(base_dataset_id=first['dataset_id'],
                declaration=removed, reason='Pašalinta A, palikta B',
                goods_identity_v1=identities(b)), _request(), db, self.admin)
            line = second['mif_non_insurance_costs_v1']['lines'][0]
            self.assertEqual(line['total_amount_text'], '100.00')
            self.assertEqual(line['items'], [{'goods_id': str(b), 'amount_text': '60.00'}])
            added = copy.deepcopy(removed)
            shipment = next(node for node in added['children'] if node['tag'] == 'GoodsShipment')
            second_goods = copy.deepcopy(next(node for node in shipment['children'] if node['tag'] == 'GoodsItem'))
            next(node for node in second_goods['children'] if node['tag'] == 'descriptionOfGoods')['text'] = 'Prekė C'
            shipment['children'].append(second_goods)
            third = edit_customs_form(created['id'], CustomsFormEdit(base_dataset_id=second['dataset_id'],
                declaration=added, reason='Nauja prekė be išgalvotos sumos',
                goods_identity_v1=identities(b, c)), _request(), db, self.admin)
            self.assertEqual(third['mif_non_insurance_costs_v1']['lines'][0]['items'], line['items'])
            self.assertEqual(third['mif_non_insurance_costs_v1']['lines'][0]['total_amount_text'], '100.00')
            self.assertEqual(first['mif_non_insurance_costs_v1'], source_costs)

    def test_saved_version_copy_remaps_goods_and_line_ids_and_replays(self):
        a, b = uuid4(), uuid4()
        declaration = tree()
        first_costs = costs(a, b)
        with self.SessionLocal() as db:
            source = save_customs_form(CustomsFormIn(profile_id='ex-ie515-3.10', request_id=uuid4(),
                declaration=declaration, goods_identity_v1=identities(a, b),
                mif_non_insurance_costs_v1=first_costs), _request(), db, self.admin)
            original = get_template_draft(source['id'], db, self.admin)
            newer_costs = copy.deepcopy(first_costs)
            newer_costs['lines'][0]['items'][0]['amount_text'] = '99.00'
            latest = edit_customs_form(source['id'], CustomsFormEdit(base_dataset_id=original['dataset_id'],
                declaration=declaration, reason='Naujesnė išlaidų versija',
                mif_non_insurance_costs_v1=newer_costs), _request(), db, self.admin)
            args = ArchiveCopyIn(request_id=uuid4(), source_dataset_id=original['dataset_id'])
            copied = copy_archive_template(source['id'], args, _request(), db, self.admin)
            clone = get_template_draft(copied['id'], db, self.admin)
            self.assertNotEqual(copied['lrn'], source['lrn'])
            new_goods = [row['goods_id'] for row in clone['goods_identity_v1']]
            self.assertTrue(set(new_goods).isdisjoint({str(a), str(b)}))
            new_lines = clone['mif_non_insurance_costs_v1']['lines']
            self.assertTrue({row['line_id'] for row in new_lines}.isdisjoint(
                {row['line_id'] for row in first_costs['lines']}))
            self.assertEqual(new_lines[0]['items'], [
                {'goods_id': new_goods[0], 'amount_text': '0007.3400'},
                {'goods_id': new_goods[1], 'amount_text': None}])
            self.assertEqual(new_lines[0]['total_amount_text'], '0012.3400')
            self.assertNotIn('total_amount_text', new_lines[1])
            self.assertEqual(new_lines[1]['items'], [{'goods_id': new_goods[0], 'amount_text': '0'}])
            replay = copy_archive_template(source['id'], args, _request(), db, self.admin)
            self.assertTrue(replay['replayed'])
            self.assertEqual(replay['id'], copied['id'])
            self.assertEqual(get_template_draft(source['id'], db, self.admin)['dataset_id'], latest['dataset_id'])
            self.assertEqual(get_template_draft(source['id'], db, self.admin)['mif_non_insurance_costs_v1'], newer_costs)

    def test_rejects_invalid_manual_cost_source_without_creating_record(self):
        a, b = uuid4(), uuid4()
        declaration = tree()
        valid = costs(a, b)
        cases = []
        for mutate in (
            lambda value: value.update(mode='auto'),
            lambda value: value.update(shipment_path='Declaration/GoodsShipment[2]'),
            lambda value: value.update(unexpected='x'),
            lambda value: value['lines'].append(copy.deepcopy(value['lines'][0])),
            lambda value: value['lines'][0].update(label='x' * 121),
            lambda value: value['lines'][0].update(total_amount_text='1,23'),
            lambda value: value['lines'][0].update(total_amount_text='-1'),
            lambda value: value['lines'][0].update(total_amount_text='1' * 201),
            lambda value: value['lines'][0]['items'].append(copy.deepcopy(value['lines'][0]['items'][0])),
            lambda value: value['lines'][0]['items'][0].update(goods_id=str(uuid4())),
            lambda value: value['lines'][0]['items'][0].update(amount_text='1e3'),
            lambda value: value['lines'][0].update(extra='x'),
            lambda value: value['lines'][0].pop('line_id'),
            lambda value: value.update(lines=[{**copy.deepcopy(value['lines'][0]), 'line_id': str(uuid4())}
                                              for _ in range(101)]),
        ):
            candidate = copy.deepcopy(valid)
            mutate(candidate)
            cases.append(candidate)
        with self.SessionLocal() as db:
            before = db.execute(text('SELECT count(*) FROM records')).scalar_one()
            for index, candidate in enumerate(cases):
                with self.subTest(case=index):
                    with self.assertRaises(HTTPException) as failure:
                        save_customs_form(CustomsFormIn(profile_id='ex-ie515-3.10', request_id=uuid4(),
                            declaration=declaration, goods_identity_v1=identities(a, b),
                            mif_non_insurance_costs_v1=candidate), _request(), db, self.admin)
                    self.assertEqual(failure.exception.status_code, 422)
                    db.rollback()
            self.assertEqual(db.execute(text('SELECT count(*) FROM records')).scalar_one(), before)
            two_shipments = copy.deepcopy(declaration)
            shipment = next(node for node in two_shipments['children'] if node['tag'] == 'GoodsShipment')
            two_shipments['children'].append(copy.deepcopy(shipment))
            with self.assertRaises(HTTPException) as multi:
                reconcile_ex_metadata(two_shipments, identities(a, b) + [
                    {'goods_id': str(uuid4()), 'path': 'Declaration/GoodsShipment[2]/GoodsItem[1]'},
                    {'goods_id': str(uuid4()), 'path': 'Declaration/GoodsShipment[2]/GoodsItem[2]'}],
                    costs=valid)
            self.assertEqual(multi.exception.status_code, 422)

    def test_explicit_null_and_unsupported_paths_reject(self):
        a, b = uuid4(), uuid4()
        declaration = tree()
        payload = dict(profile_id='ex-ie515-3.10', request_id=uuid4(), declaration=declaration,
                       goods_identity_v1=identities(a, b), mif_non_insurance_costs_v1=None)
        with self.SessionLocal() as db:
            with self.assertRaises(HTTPException) as null_source:
                save_customs_form(CustomsFormIn(**payload), _request(), db, self.admin)
            self.assertEqual(null_source.exception.status_code, 422)
            with self.assertRaises(HTTPException) as check:
                check_customs_form(CustomsFormIn(**payload), self.admin)
            self.assertEqual(check.exception.status_code, 422)
            with self.assertRaises(HTTPException) as message:
                save_customs_message(self.rid, CustomsMessageIn(**payload, base_dataset_id=1,
                    reason='Išlaidos čia neleistinos'), _request(), db, self.admin)
            self.assertEqual(message.exception.status_code, 422)
            with self.assertRaises(HTTPException) as non_ex:
                save_customs_form(CustomsFormIn(profile_id='im-ie415-3.10', request_id=uuid4(),
                    declaration=blank(profile('im-ie415-3.10')['tree']),
                    mif_non_insurance_costs_v1={'shipment_path': SHIPMENT, 'mode': 'manual', 'lines': []}),
                    _request(), db, self.admin)
            self.assertEqual(non_ex.exception.status_code, 422)

    def test_existing_empty_card_start_keeps_costs_and_replay(self):
        a, b = uuid4(), uuid4()
        declaration = tree()
        source_costs = costs(a, b)
        with self.SessionLocal() as db:
            db.execute(text("UPDATE records SET mrn=NULL,lrn='26L3033176429000042' WHERE id=:id"),
                       {'id': self.rid})
            db.commit()
            payload = CustomsFormIn(profile_id='ex-ie515-3.10', request_id=uuid4(), declaration=declaration,
                goods_identity_v1=identities(a, b), mif_non_insurance_costs_v1=source_costs)
            first = start_record_form(self.rid, payload, _request(), db, self.admin)
            self.assertEqual(first['mif_non_insurance_costs_v1'], source_costs)
            replay = start_record_form(self.rid, payload, _request(), db, self.admin)
            self.assertEqual(replay['dataset_id'], first['dataset_id'])
            payload.mif_non_insurance_costs_v1 = {**source_costs, 'lines': []}
            with self.assertRaises(HTTPException) as changed:
                start_record_form(self.rid, payload, _request(), db, self.admin)
            self.assertEqual(changed.exception.status_code, 409)


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(TestExMifManualCosts(name)
                              for name in TestExMifManualCosts.__dict__ if name.startswith('test_'))
