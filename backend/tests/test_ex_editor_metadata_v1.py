"""EX editor MIF source: saved versions, row ownership and copy isolation."""

import copy
import json
import unittest
from uuid import uuid4
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import text

from test_customs_forms import TestCustomsForms
from test_records_api import _request
from app.api.v1.endpoints.record_templates import (
    ArchiveCopyIn, CustomsFormEdit, CustomsFormIn, copy_archive_template,
    edit_customs_form, get_template_draft, save_customs_form, start_record_form, template_history,
)
from app.services.customs_forms import blank, profile


PATH1 = 'Declaration/GoodsShipment[1]/GoodsItem[1]'
PATH2 = 'Declaration/GoodsShipment[1]/GoodsItem[2]'


def _tree(two=False):
    tree = blank(profile('ex-ie515-3.10')['tree'])
    if two:
        shipment = next(n for n in tree['children'] if n['tag'] == 'GoodsShipment')
        first = next(n for n in shipment['children'] if n['tag'] == 'GoodsItem')
        next(n for n in first['children'] if n['tag'] == 'descriptionOfGoods')['text'] = 'Pirma'
        second = copy.deepcopy(first)
        next(n for n in second['children'] if n['tag'] == 'descriptionOfGoods')['text'] = 'Antra'
        shipment['children'].append(second)
    return tree


def _ids(*pairs):
    return [{'goods_id': str(gid), 'path': path} for gid, path in pairs]


def _invoices(*pairs):
    return [{'goods_id': str(gid), 'invoice_amount_text': value} for gid, value in pairs]


class TestExEditorMetadata(TestCustomsForms):
    def setUp(self):
        super().setUp()
        # This suite exercises the editor metadata path. The EX validator's
        # independently tested lxml dependency is absent in this local venv.
        inspector = patch('app.services.customs_forms.inspect', return_value={'issues': []})
        inspector.start()
        self.addCleanup(inspector.stop)

    def test_save_reopen_same_xml_and_mif_only_immutable_version(self):
        gid = uuid4()
        tree = _tree()
        payload = CustomsFormIn(profile_id='ex-ie515-3.10', request_id=uuid4(), declaration=tree,
                                goods_identity_v1=_ids((gid, PATH1)),
                                mif_item_invoice_v1=_invoices((gid, '001.2300')))
        with self.SessionLocal() as db:
            out = save_customs_form(payload, _request(), db, self.admin)
            first = get_template_draft(out['id'], db, self.admin)
            self.assertEqual(first['declaration'], tree)
            self.assertEqual(first['mif_item_invoice_v1'], _invoices((gid, '001.2300')))
            self.assertEqual(save_customs_form(payload, _request(), db, self.admin)['id'], out['id'])
            changed = CustomsFormEdit(base_dataset_id=first['dataset_id'], declaration=tree, reason='MIF suma',
                                      goods_identity_v1=_ids((gid, PATH1)),
                                      mif_item_invoice_v1=_invoices((gid, '0')))
            second = edit_customs_form(out['id'], changed, _request(), db, self.admin)
            self.assertEqual(second['version_no'], 2)
            self.assertEqual(second['declaration'], tree)
            self.assertEqual(second['lrn'], first['lrn'])
            original = json.loads(db.execute(text('SELECT dataset_json FROM record_datasets WHERE id=:id'),
                                             {'id': first['dataset_id']}).scalar_one())
            self.assertEqual(original['metadata']['mif_item_invoice_v1'], _invoices((gid, '001.2300')))
            self.assertEqual(original['metadata']['declaration_template'], tree)
            self.assertEqual(second['mif_item_invoice_v1'], _invoices((gid, '0')))
            history = template_history(out['id'], before_id=None, limit=20, db=db, current_user=self.admin)
            edit = next(item for item in history['items'] if item['version_no'] == 2)
            mif = next(item for item in edit['changes'] if item['field'] == 'MIF prekės faktūrinė vertė')
            self.assertEqual(mif['before'], '001.2300')
            self.assertEqual(mif['after'], '0')
            self.assertIsInstance(mif['path'], list)
            with self.assertRaises(HTTPException) as stale:
                edit_customs_form(out['id'], changed, _request(), db, self.admin)
            self.assertEqual(stale.exception.status_code, 409)

    def test_unavailable_known_empty_and_legacy_omission(self):
        gid = uuid4()
        tree = _tree()
        with self.SessionLocal() as db:
            base = save_customs_form(CustomsFormIn(profile_id='ex-ie515-3.10', request_id=uuid4(),
                declaration=tree, goods_identity_v1=_ids((gid, PATH1))), _request(), db, self.admin)
            first = get_template_draft(base['id'], db, self.admin)
            self.assertNotIn('mif_item_invoice_v1', first)
            with_empty = edit_customs_form(base['id'], CustomsFormEdit(base_dataset_id=first['dataset_id'],
                declaration=tree, reason='Patikimai tuščia', mif_item_invoice_v1=_invoices((gid, None))),
                _request(), db, self.admin)
            self.assertEqual(with_empty['mif_item_invoice_v1'], _invoices((gid, None)))
            altered = copy.deepcopy(tree)
            next(n for n in altered['children'] if n['tag'] == 'declarationType')['text'] = 'EX'
            legacy = edit_customs_form(base['id'], CustomsFormEdit(base_dataset_id=with_empty['dataset_id'],
                declaration=altered, reason='Seno kliento laukas'), _request(), db, self.admin)
            self.assertEqual(legacy['goods_identity_v1'], _ids((gid, PATH1)))
            self.assertEqual(legacy['mif_item_invoice_v1'], _invoices((gid, None)))
            changed_goods = copy.deepcopy(altered)
            item = next(n for n in next(n for n in changed_goods['children'] if n['tag']=='GoodsShipment')['children'] if n['tag']=='GoodsItem')
            next(n for n in item['children'] if n['tag']=='descriptionOfGoods')['text'] = 'Kita prekė'
            with self.assertRaises(HTTPException) as stale_mapping:
                edit_customs_form(base['id'], CustomsFormEdit(base_dataset_id=legacy['dataset_id'],
                    declaration=changed_goods, reason='Nepateikti identifikatoriai'), _request(), db, self.admin)
            self.assertEqual(stale_mapping.exception.status_code, 409)

    def test_copy_saved_version_new_ids_values_and_replay(self):
        first_id, second_id = uuid4(), uuid4()
        tree = _tree(two=True)
        with self.SessionLocal() as db:
            source = save_customs_form(CustomsFormIn(profile_id='ex-ie515-3.10', request_id=uuid4(),
                declaration=tree, goods_identity_v1=_ids((first_id, PATH1), (second_id, PATH2)),
                mif_item_invoice_v1=_invoices((first_id, '100.00'), (second_id, None))), _request(), db, self.admin)
            original = get_template_draft(source['id'], db, self.admin)
            args = ArchiveCopyIn(request_id=uuid4(), source_dataset_id=original['dataset_id'])
            copied = copy_archive_template(source['id'], args, _request(), db, self.admin)
            clone = get_template_draft(copied['id'], db, self.admin)
            self.assertNotEqual(copied['lrn'], source['lrn'])
            self.assertEqual(clone['declaration'], tree)
            self.assertEqual([r['path'] for r in clone['goods_identity_v1']], [PATH1, PATH2])
            new_ids = [r['goods_id'] for r in clone['goods_identity_v1']]
            self.assertTrue(set(new_ids).isdisjoint({str(first_id), str(second_id)}))
            self.assertEqual([r['invoice_amount_text'] for r in clone['mif_item_invoice_v1']], ['100.00', None])
            self.assertEqual([r['goods_id'] for r in clone['mif_item_invoice_v1']], new_ids)
            self.assertEqual(original, get_template_draft(source['id'], db, self.admin))
            replay = copy_archive_template(source['id'], args, _request(), db, self.admin)
            self.assertTrue(replay['replayed'])
            self.assertEqual(replay['id'], copied['id'])

    def test_rejects_missing_duplicate_foreign_and_invalid_metadata(self):
        tree = _tree(two=True)
        first_id, second_id = uuid4(), uuid4()
        cases = [
            {'goods_identity_v1': _ids((first_id, PATH1))},
            {'goods_identity_v1': _ids((first_id, PATH1), (first_id, PATH2))},
            {'goods_identity_v1': _ids((first_id, PATH1), (second_id, PATH1))},
            {'goods_identity_v1': _ids((first_id, PATH1), (second_id, 'Declaration/GoodsShipment[2]/GoodsItem[1]'))},
            {'goods_identity_v1': _ids((first_id, PATH1), (second_id, PATH2)),
             'mif_item_invoice_v1': _invoices((uuid4(), '1'))},
            {'goods_identity_v1': _ids((first_id, PATH1), (second_id, PATH2)),
             'mif_item_invoice_v1': _invoices((first_id, '-1'))},
            {'goods_identity_v1': _ids((first_id, PATH1), (second_id, PATH2)),
             'mif_item_invoice_v1': _invoices((first_id, '1,2'))},
            {'goods_identity_v1': _ids((first_id, PATH1), (second_id, PATH2)),
             'mif_item_invoice_v1': _invoices((first_id, '1'*201))},
            {'goods_identity_v1': None},
        ]
        with self.SessionLocal() as db:
            for fields in cases:
                with self.subTest(fields=fields):
                    with self.assertRaises(HTTPException) as failure:
                        save_customs_form(CustomsFormIn(profile_id='ex-ie515-3.10', request_id=uuid4(),
                            declaration=tree, **fields), _request(), db, self.admin)
                    self.assertEqual(failure.exception.status_code, 422)
                    db.rollback()
            with self.assertRaises(HTTPException) as wrong_profile:
                save_customs_form(CustomsFormIn(profile_id='im-ie415-3.10', request_id=uuid4(),
                    declaration=blank(profile('im-ie415-3.10')['tree']),
                    goods_identity_v1=_ids((first_id, PATH1))), _request(), db, self.admin)
            self.assertEqual(wrong_profile.exception.status_code, 422)

    def test_copy_uses_selected_old_mif_version_after_newer_edit(self):
        gid = uuid4()
        tree = _tree()
        with self.SessionLocal() as db:
            source = save_customs_form(CustomsFormIn(profile_id='ex-ie515-3.10', request_id=uuid4(),
                declaration=tree, goods_identity_v1=_ids((gid, PATH1)),
                mif_item_invoice_v1=_invoices((gid, '12.3400'))), _request(), db, self.admin)
            first = get_template_draft(source['id'], db, self.admin)
            latest = edit_customs_form(source['id'], CustomsFormEdit(base_dataset_id=first['dataset_id'],
                declaration=tree, reason='Naujesnė MIF versija', goods_identity_v1=_ids((gid, PATH1)),
                mif_item_invoice_v1=_invoices((gid, '99.00'))), _request(), db, self.admin)
            copy = copy_archive_template(source['id'], ArchiveCopyIn(request_id=uuid4(),
                source_dataset_id=first['dataset_id']), _request(), db, self.admin)
            clone = get_template_draft(copy['id'], db, self.admin)
            self.assertEqual(clone['mif_item_invoice_v1'][0]['invoice_amount_text'], '12.3400')
            self.assertEqual(get_template_draft(source['id'], db, self.admin)['dataset_id'], latest['dataset_id'])
            self.assertEqual(latest['mif_item_invoice_v1'][0]['invoice_amount_text'], '99.00')
            self.assertNotEqual(clone['goods_identity_v1'][0]['goods_id'], str(gid))

    def test_changed_content_cannot_move_prior_uuid_to_different_row(self):
        first_id, second_id = uuid4(), uuid4()
        tree = _tree(two=True)
        with self.SessionLocal() as db:
            src = save_customs_form(CustomsFormIn(profile_id='ex-ie515-3.10', request_id=uuid4(),
                declaration=tree, goods_identity_v1=_ids((first_id, PATH1), (second_id, PATH2))),
                _request(), db, self.admin)
            state = get_template_draft(src['id'], db, self.admin)
            with self.assertRaises(HTTPException) as swapped:
                edit_customs_form(src['id'], CustomsFormEdit(base_dataset_id=state['dataset_id'],
                    declaration=tree, reason='Sukeisti neteisingai',
                    goods_identity_v1=_ids((first_id, PATH2), (second_id, PATH1))),
                    _request(), db, self.admin)
            self.assertEqual(swapped.exception.status_code, 422)

    def test_reorder_keeps_exact_invoice_bound_to_uuid(self):
        first_id, second_id = uuid4(), uuid4()
        tree = _tree(two=True)
        with self.SessionLocal() as db:
            src = save_customs_form(CustomsFormIn(profile_id='ex-ie515-3.10', request_id=uuid4(),
                declaration=tree, goods_identity_v1=_ids((first_id, PATH1), (second_id, PATH2)),
                mif_item_invoice_v1=_invoices((first_id, '10.00'), (second_id, '20.00'))),
                _request(), db, self.admin)
            state = get_template_draft(src['id'], db, self.admin)
            reordered = copy.deepcopy(tree)
            shipment = next(n for n in reordered['children'] if n['tag']=='GoodsShipment')
            goods_positions = [i for i,n in enumerate(shipment['children']) if n['tag']=='GoodsItem']
            shipment['children'][goods_positions[0]],shipment['children'][goods_positions[1]] = (
                shipment['children'][goods_positions[1]],shipment['children'][goods_positions[0]])
            saved = edit_customs_form(src['id'], CustomsFormEdit(base_dataset_id=state['dataset_id'],
                declaration=reordered, reason='Prekių eilė',
                goods_identity_v1=_ids((second_id, PATH1), (first_id, PATH2)),
                mif_item_invoice_v1=_invoices((first_id, '10.00'), (second_id, '20.00'))),
                _request(), db, self.admin)
            self.assertEqual(saved['goods_identity_v1'], _ids((second_id, PATH1), (first_id, PATH2)))
            self.assertEqual(saved['mif_item_invoice_v1'], _invoices((first_id, '10.00'), (second_id, '20.00')))
            self.assertEqual(saved['declaration'], reordered)

    def test_existing_empty_card_start_keeps_metadata_and_replay(self):
        gid = uuid4()
        tree = _tree()
        with self.SessionLocal() as db:
            db.execute(text("UPDATE records SET mrn=NULL,lrn='26L3033176429000042' WHERE id=:id"), {'id': self.rid})
            db.commit()
            payload = CustomsFormIn(profile_id='ex-ie515-3.10', request_id=uuid4(), declaration=tree,
                goods_identity_v1=_ids((gid, PATH1)), mif_item_invoice_v1=_invoices((gid, None)))
            first = start_record_form(self.rid, payload, _request(), db, self.admin)
            self.assertEqual(first['goods_identity_v1'], _ids((gid, PATH1)))
            self.assertEqual(first['mif_item_invoice_v1'], _invoices((gid, None)))
            self.assertEqual(start_record_form(self.rid, payload, _request(), db, self.admin)['dataset_id'], first['dataset_id'])
            payload.mif_item_invoice_v1 = _invoices((gid, '1'))
            with self.assertRaises(HTTPException) as changed_replay:
                start_record_form(self.rid, payload, _request(), db, self.admin)
            self.assertEqual(changed_replay.exception.status_code, 409)

    def test_unchanged_tree_cannot_rebind_identical_goods_uuid(self):
        tree = _tree(two=True)
        shipment = next(n for n in tree['children'] if n['tag']=='GoodsShipment')
        items = [n for n in shipment['children'] if n['tag']=='GoodsItem']
        items[1]['children'] = copy.deepcopy(items[0]['children'])
        first_id, second_id = uuid4(), uuid4()
        with self.SessionLocal() as db:
            source = save_customs_form(CustomsFormIn(profile_id='ex-ie515-3.10', request_id=uuid4(),
                declaration=tree, goods_identity_v1=_ids((first_id,PATH1),(second_id,PATH2)),
                mif_item_invoice_v1=_invoices((first_id,'10.00'),(second_id,'20.00'))), _request(), db, self.admin)
            state = get_template_draft(source['id'],db,self.admin)
            with self.assertRaises(HTTPException) as failure:
                edit_customs_form(source['id'],CustomsFormEdit(base_dataset_id=state['dataset_id'],
                    declaration=tree,reason='Nepakeisto medžio tapatybių sukeitimas',
                    goods_identity_v1=_ids((second_id,PATH1),(first_id,PATH2))),_request(),db,self.admin)
            self.assertEqual(failure.exception.status_code,422)
            self.assertEqual(get_template_draft(source['id'],db,self.admin)['dataset_id'],state['dataset_id'])

    def test_remove_and_edit_survivor_preserves_its_uuid(self):
        tree = _tree(two=True)
        first_id, second_id = uuid4(),uuid4()
        with self.SessionLocal() as db:
            source = save_customs_form(CustomsFormIn(profile_id='ex-ie515-3.10', request_id=uuid4(),
                declaration=tree,goods_identity_v1=_ids((first_id,PATH1),(second_id,PATH2)),
                mif_item_invoice_v1=_invoices((first_id,'10.00'),(second_id,'20.000'))),_request(),db,self.admin)
            state=get_template_draft(source['id'],db,self.admin)
            changed=copy.deepcopy(tree);shipment=next(n for n in changed['children'] if n['tag']=='GoodsShipment')
            items=[n for n in shipment['children'] if n['tag']=='GoodsItem'];shipment['children']=[n for n in shipment['children'] if n is not items[0]]
            next(n for n in items[1]['children'] if n['tag']=='descriptionOfGoods')['text']='Išlikusi ir redaguota antra'
            result=edit_customs_form(source['id'],CustomsFormEdit(base_dataset_id=state['dataset_id'],
                declaration=changed,reason='Pašalinta pirma, pataisyta antra',goods_identity_v1=_ids((second_id,PATH1))),_request(),db,self.admin)
            self.assertEqual(result['goods_identity_v1'],_ids((second_id,PATH1)))
            self.assertEqual(result['mif_item_invoice_v1'],_invoices((second_id,'20.000')))

    def test_unsupported_message_and_check_metadata_is_not_discarded(self):
        from app.api.v1.endpoints.record_templates import CustomsMessageIn, check_customs_form, save_customs_message
        for field in ('goods_identity_v1','mif_item_invoice_v1'):
            data=dict(profile_id='ex-ie515-3.10',request_id=uuid4(),declaration=_tree(),**{field:None})
            with self.assertRaises(HTTPException) as check:
                check_customs_form(CustomsFormIn(**data),self.admin)
            self.assertEqual(check.exception.status_code,422)
            with self.SessionLocal() as db:
                with self.assertRaises(HTTPException) as message:
                    save_customs_message(self.rid,CustomsMessageIn(**data,base_dataset_id=1,reason='Ne taikymo sritis'),_request(),db,self.admin)
                self.assertEqual(message.exception.status_code,422)


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(TestExEditorMetadata(name) for name in TestExEditorMetadata.__dict__ if name.startswith('test_'))
