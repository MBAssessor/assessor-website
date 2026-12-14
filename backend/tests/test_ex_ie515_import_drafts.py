"""Local IE515 import save path: canonical tree and provenance survive versioned edits."""
import copy
import json
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import text

from test_records_api import TestRecordsApi
from test_records_api import _request, _User, _Role
from app.api.v1.endpoints.record_templates import (
    CustomsFormIn, CustomsFormEdit, check_customs_form, edit_customs_form,
    get_template_draft, preview, save_customs_form,
)
from app.api.v1.endpoints.records import create_record_dataset_xml_preview
from app.customs.xml.preview import generate_xml_preview
from app.services.customs_forms import blank, profile


PROFILE = 'ex-ie515-3.10'
SOURCE = {'name': 'synthetic-ie515.xml', 'sha256': 'a' * 64,
          'omitted_paths': ['/IE515/messageIdentification', '/IE515/Declaration/lrn']}


def child(node, tag):
    return next(row for row in node['children'] if row['tag'] == tag)


def add_group(parent, parent_schema, tag, **fields):
    row = blank(child(parent_schema, tag))
    for field, value in fields.items():
        child(row, field)['text'] = value
    parent['children'].append(row)
    return row


def imported_tree():
    schema = profile(PROFILE)['tree']
    tree = blank(schema)
    child(tree, 'declarationType')['text'] = 'EX'
    shipment_schema = child(schema, 'GoodsShipment')
    shipment = child(tree, 'GoodsShipment')
    item_schema = child(shipment_schema, 'GoodsItem')
    item1 = child(shipment, 'GoodsItem')
    child(item1, 'goodsItemNumber')['text'] = '1'
    child(item1, 'descriptionOfGoods')['text'] = 'Pirma prekė – ąžuolas'
    item2 = blank(item_schema)
    child(item2, 'goodsItemNumber')['text'] = '2'
    child(item2, 'descriptionOfGoods')['text'] = '  Antra prekė  &  <literal>\nAntra eilutė  '
    shipment['children'].append(item2)
    for index in (1, 2):
        add_group(shipment, shipment_schema, 'PreviousDocument', sequenceNumber=str(index),
                  type='NMRN', referenceNumber=f'SHIP-PREV-{index}')
        add_group(shipment, shipment_schema, 'SupportingDocument', sequenceNumber=str(index),
                  type='N380', referenceNumber=f'SHIP-SUPPORT-{index}')
    consignment_schema = child(shipment_schema, 'Consignment')
    consignment = next((c for c in shipment['children'] if c['tag'] == 'Consignment'), None)
    if consignment is None:
        consignment = blank(consignment_schema)
        shipment['children'].append(consignment)
    for index in (1, 2):
        add_group(consignment, consignment_schema, 'TransportDocument', sequenceNumber=str(index),
                  type='N730', referenceNumber=f'SHIP-TRANSPORT-{index}')
    for item_no, item in enumerate((item1, item2), 1):
        for index in (1, 2):
            add_group(item, item_schema, 'PreviousDocument', sequenceNumber=str(index),
                      type='NMRN', referenceNumber=f'ITEM-{item_no}-PREV-{index}')
            add_group(item, item_schema, 'SupportingDocument', sequenceNumber=str(index),
                      type='N380', referenceNumber=f'ITEM-{item_no}-SUPPORT-{index}')
            add_group(item, item_schema, 'TransportDocument', sequenceNumber=str(index),
                      type='N730', referenceNumber=f'ITEM-{item_no}-TRANSPORT-{index}')
    return tree


def canonical_leaves(node, path=''):
    """Compare values by structural path, independent of different-tag schema order."""
    here = path + '/' + node['tag']
    children = node.get('children', [])
    if not children:
        return {here: node.get('text', '')}
    found = {}
    ordinals = {}
    for row in children:
        tag = row['tag']
        ordinals[tag] = ordinals.get(tag, 0) + 1
        found.update(canonical_leaves(row, here + f'[{ordinals[tag]}]'))
    return found


def xml_leaves(element, path=''):
    here = path + '/' + element.tag
    children = list(element)
    if not children:
        return {here: element.text or ''}
    found = {}
    ordinals = {}
    for row in children:
        ordinals[row.tag] = ordinals.get(row.tag, 0) + 1
        found.update(xml_leaves(row, here + f'[{ordinals[row.tag]}]'))
    return found


def assert_canonical_xml(testcase, tree, xml_text, lrn):
    root = ET.fromstring(xml_text)
    testcase.assertEqual(root.tag, 'DeclarationPreview')
    testcase.assertEqual(root.attrib['format'], 'canonical-draft')
    testcase.assertEqual(root.attrib['profile'], PROFILE)
    testcase.assertEqual(root.attrib['readyForSubmission'], 'false')
    testcase.assertEqual(root.attrib['transmissionRulesApplied'], 'false')
    exported = root.find('Declaration')
    testcase.assertIsNotNone(exported)
    testcase.assertEqual(xml_leaves(exported), canonical_leaves(tree))
    testcase.assertNotIn(SOURCE['name'], xml_text)
    testcase.assertNotIn(SOURCE['sha256'], xml_text)
    testcase.assertNotIn(lrn, xml_text)
    testcase.assertNotIn('messageIdentification', xml_text)
    testcase.assertNotIn('sourceXML', xml_text)
    testcase.assertEqual(len(exported.findall('./GoodsShipment/GoodsItem')), 2)
    for path in ('./GoodsShipment/PreviousDocument', './GoodsShipment/SupportingDocument',
                 './GoodsShipment/Consignment/TransportDocument',
                 './GoodsShipment/GoodsItem/PreviousDocument',
                 './GoodsShipment/GoodsItem/SupportingDocument',
                 './GoodsShipment/GoodsItem/TransportDocument'):
        testcase.assertEqual(len(exported.findall(path)), 2 if '/GoodsItem/' not in path else 4,
                             path)


class TestExIe515ImportDrafts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        TestRecordsApi.setUpClass.__func__(cls)
        with cls.engine.begin() as conn:
            for migration in ('0187_records_links.sql', '0188_record_template_copies.sql'):
                sql = (Path(__file__).parents[1] / 'app/db/migrations' / migration).read_text()
                for statement in sql.split(';'):
                    if statement.strip() not in ('', 'BEGIN', 'COMMIT'):
                        conn.execute(text(statement))
            conn.execute(text('CREATE TABLE order_submissions(id INTEGER PRIMARY KEY,lrn TEXT)'))

    @classmethod
    def tearDownClass(cls):
        TestRecordsApi.tearDownClass.__func__(cls)

    def setUp(self):
        TestRecordsApi.setUp(self)
        with self.engine.begin() as conn:
            conn.execute(text('DELETE FROM record_template_copies'))
            conn.execute(text('DELETE FROM order_submissions'))
        self.admin = _User(id=1, client_id=1, role=_Role('admin'))

    def test_import_save_edit_reopen_canonical_export_preserves_business_values(self):
        original = imported_tree()
        payload = CustomsFormIn(profile_id=PROFILE, request_id=uuid4(),
                                declaration=original, import_source=SOURCE)
        with self.SessionLocal() as db:
            created = save_customs_form(payload, _request(), db, self.admin)
            first = get_template_draft(created['id'], db, self.admin)
            edited = copy.deepcopy(original)
            second_item = [row for row in child(edited, 'GoodsShipment')['children']
                           if row['tag'] == 'GoodsItem'][1]
            child(second_item, 'descriptionOfGoods')['text'] = '  Pataisyta & <prekė>\nTikslus tekstas  '
            child([row for row in second_item['children'] if row['tag'] == 'TransportDocument'][1],
                  'referenceNumber')['text'] = 'ITEM-2-TRANSPORT-2-EDIT'
            saved = edit_customs_form(created['id'], CustomsFormEdit(
                base_dataset_id=first['dataset_id'], declaration=edited,
                reason='Importo antros prekės pataisymas'), _request(), db, self.admin)
            db.commit()

        with self.SessionLocal() as db:
            reopened = get_template_draft(created['id'], db, self.admin)
            self.assertEqual(reopened['declaration'], edited)
            self.assertEqual(reopened['dataset_id'], saved['dataset_id'])
            first_data = json.loads(db.execute(text('SELECT dataset_json FROM record_datasets WHERE id=:id'),
                                               {'id': first['dataset_id']}).scalar_one())
            second_data = json.loads(db.execute(text('SELECT dataset_json FROM record_datasets WHERE id=:id'),
                                                {'id': reopened['dataset_id']}).scalar_one())
            self.assertEqual(first_data['metadata']['declaration_template'], original)
            self.assertEqual(second_data['metadata']['declaration_template'], edited)
            self.assertEqual(first_data['metadata']['import_source'], SOURCE)
            self.assertEqual(second_data['metadata']['import_source'], SOURCE)
            first_xml = generate_xml_preview('EX', first_data)
            assert_canonical_xml(self, original, first_xml, created['lrn'])
            before_data = copy.deepcopy(second_data)
            response = create_record_dataset_xml_preview(created['id'], reopened['dataset_id'],
                                                         _request(), db, self.admin)
            assert_canonical_xml(self, edited, response.xml_text, created['lrn'])
            self.assertTrue(response.xsd_validation['checked'])
            self.assertFalse(response.xsd_validation['valid'])
            self.assertFalse(response.xsd_validation['ready_for_submission'])
            self.assertFalse(response.xsd_validation['business_rules_checked'])
            self.assertEqual(response.xsd_validation['scope'], 'DeclarationCT')
            self.assertGreater(response.xsd_validation['total_issues'], 0)
            self.assertEqual(json.loads(db.execute(text(
                'SELECT dataset_json FROM record_datasets WHERE id=:id'),
                {'id': reopened['dataset_id']}).scalar_one()), before_data)

    def test_save_edit_reopen_retains_order_text_and_provenance(self):
        tree = imported_tree()
        payload = CustomsFormIn(profile_id=PROFILE, request_id=uuid4(), declaration=tree,
                                import_source=SOURCE)
        with self.SessionLocal() as db:
            before = preview(db, self.admin)
            self.assertFalse(check_customs_form(CustomsFormIn(
                profile_id=PROFILE, request_id=uuid4(), declaration=tree), self.admin)['ready_for_submission'])
            self.assertEqual(preview(db, self.admin), before)
            created = save_customs_form(payload, _request(), db, self.admin)
            original = get_template_draft(created['id'], db, self.admin)
            self.assertEqual(original['declaration'], tree)
            self.assertEqual(original['import_source'], SOURCE)
            self.assertEqual(original['customs_form_id'], PROFILE)
            self.assertEqual(original['lrn'], created['lrn'])
            self.assertEqual(save_customs_form(payload, _request(), db, self.admin)['id'], created['id'])
            self.assertEqual(db.execute(text('SELECT count(*) FROM record_datasets WHERE record_id=:rid'),
                                        {'rid': created['id']}).scalar_one(), 1)
            stored = json.loads(db.execute(text('SELECT dataset_json FROM record_datasets WHERE id=:id'),
                                           {'id': original['dataset_id']}).scalar_one())
            self.assertEqual(stored['metadata']['source_name'], SOURCE['name'])
            self.assertEqual(stored['metadata']['import_source'], SOURCE)
            self.assertNotIn('sourceXML', stored['metadata'])

            edited = copy.deepcopy(tree)
            item2 = [x for x in child(edited, 'GoodsShipment')['children'] if x['tag'] == 'GoodsItem'][1]
            child(item2, 'descriptionOfGoods')['text'] = 'Antroji pataisyta – & < >'
            edit = CustomsFormEdit(base_dataset_id=original['dataset_id'], declaration=edited,
                                   reason='Antros prekės taisymas')
            changed = edit_customs_form(created['id'], edit, _request(), db, self.admin)
            self.assertEqual(changed['version_no'], 2)
            self.assertEqual(changed['lrn'], created['lrn'])
            self.assertEqual(changed['import_source'], SOURCE)
            self.assertEqual(changed['declaration'], edited)
            old = json.loads(db.execute(text('SELECT dataset_json FROM record_datasets WHERE id=:id'),
                                        {'id': original['dataset_id']}).scalar_one())
            self.assertEqual(old['metadata']['declaration_template'], tree)
            self.assertEqual(old['metadata']['import_source'], SOURCE)
            with self.assertRaises(HTTPException) as stale:
                edit_customs_form(created['id'], edit, _request(), db, self.admin)
            self.assertEqual(stale.exception.status_code, 409)
            db.commit()

        with self.SessionLocal() as db:
            reopened = get_template_draft(created['id'], db, self.admin)
            self.assertEqual(reopened['declaration'], edited)
            self.assertEqual(reopened['import_source'], SOURCE)
            self.assertEqual(reopened['lrn'], created['lrn'])
            again = save_customs_form(CustomsFormIn(profile_id=PROFILE, request_id=uuid4(),
                                    declaration=tree, import_source=SOURCE), _request(), db, self.admin)
            self.assertNotEqual(again['id'], created['id'])
            self.assertNotEqual(again['lrn'], created['lrn'])

    def test_request_fingerprint_includes_import_source(self):
        payload = CustomsFormIn(profile_id=PROFILE, request_id=uuid4(),
                                declaration=imported_tree(), import_source=SOURCE)
        with self.SessionLocal() as db:
            created = save_customs_form(payload, _request(), db, self.admin)
            different = payload.model_copy(update={'import_source': payload.import_source.model_copy(
                update={'sha256': 'b' * 64})})
            with self.assertRaises(HTTPException) as replay:
                save_customs_form(different, _request(), db, self.admin)
            self.assertEqual(replay.exception.status_code, 409)
            self.assertEqual(db.execute(text('SELECT count(*) FROM record_template_copies')).scalar_one(), 1)
            self.assertEqual(get_template_draft(created['id'], db, self.admin)['import_source'], SOURCE)

    def test_invalid_structure_provenance_and_scope_are_rejected(self):
        tree = imported_tree()
        for source in (
            {**SOURCE, 'name': '../private.xml'},
            {**SOURCE, 'sha256': 'bad'},
            {**SOURCE, 'omitted_paths': ['']},
            {**SOURCE, 'sourceXML': '<IE515 />'},
        ):
            with self.assertRaises(ValidationError):
                CustomsFormIn(profile_id=PROFILE, request_id=uuid4(), declaration=tree,
                              import_source=source)
        payload = CustomsFormIn(profile_id=PROFILE, request_id=uuid4(), declaration=tree,
                                import_source=SOURCE)
        with self.SessionLocal() as db:
            with self.assertRaises(HTTPException) as forbidden:
                save_customs_form(payload, _request(), db,
                                  _User(id=2, client_id=2, role=_Role('client')))
            self.assertEqual(forbidden.exception.status_code, 403)
            for tag in ('forged', 'lrn'):
                bad_tree = copy.deepcopy(tree)
                bad_tree['children'].append({'tag': tag, 'text': 'X', 'children': []})
                with self.assertRaises(HTTPException) as bad:
                    save_customs_form(payload.model_copy(update={'declaration': bad_tree}),
                                      _request(), db, self.admin)
                self.assertEqual(bad.exception.status_code, 422)
            im = CustomsFormIn(profile_id='im-ie415-3.10', request_id=uuid4(),
                               declaration=blank(profile('im-ie415-3.10')['tree']),
                               import_source=SOURCE)
            with self.assertRaises(HTTPException) as wrong_profile:
                save_customs_form(im, _request(), db, self.admin)
            self.assertEqual(wrong_profile.exception.status_code, 422)
            self.assertEqual(db.execute(text('SELECT count(*) FROM record_template_copies')).scalar_one(), 0)

    def test_imported_draft_read_is_tenant_scoped(self):
        payload = CustomsFormIn(profile_id=PROFILE, request_id=uuid4(),
                                declaration=imported_tree(), import_source=SOURCE)
        with self.SessionLocal() as db:
            created = save_customs_form(payload, _request(), db, self.admin)
            foreign_client = _User(id=2, client_id=2, role=_Role('client'))
            with self.assertRaises(HTTPException) as scoped:
                get_template_draft(created['id'], db, foreign_client)
            self.assertIn(scoped.exception.status_code, (403, 404))
            self.assertEqual(get_template_draft(created['id'], db, self.admin)['client_id'],
                             self.admin.client_id)


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(TestExIe515ImportDrafts(name)
                              for name in TestExIe515ImportDrafts.__dict__ if name.startswith('test_'))
