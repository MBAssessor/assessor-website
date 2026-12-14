from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.domain.document_register.transport_modes import (
    invoice_shipment_scope, candidates, vehicle_candidates, augment_proposal,
)
from test_cmr_shipment_layout import fixture as cmr_fixture
from test_document_layout_tables import context, word


def fixture():
    _, _, layout = cmr_fixture(plate='OC8747/PN292', confidence=50.44)
    specs = [(w['text'], w['left'], w['top'], w['width'], w['height'], w['confidence']) for w in layout['words']]
    review, document, layout = context([[word('CMR', 450, 30), *specs]], width=700, height=1000)
    review['complete'] = True
    cmr = {'logical_id': 'CMR1', 'document_id': document['document_id'], 'document_kind': 'cmr',
           'confirmed': True, 'document_number': 'VP0163771', 'page_start': 1, 'page_end': 1}
    invoice = {'logical_id': 'INV1', 'document_id': 2, 'document_kind': 'invoice',
               'confirmed': True, 'document_number': 'AVP No.6953836', 'page_start': 2, 'page_end': 3}
    registry = {'source_current': True, 'documents': [cmr, invoice],
                'applied': {'current': True, 'logical_ids': ['CMR1', 'INV1']}, 'revision': 2}
    source = {'files': [{'document_id': 1, 'state': 'available', 'sha256': document['source_sha256']}],
              'source_fingerprint': 'b' * 64}
    return registry, source, [{'logical_document_id': 'INV1'}], {1: review}, {1: layout}


REF = {'list_id': '465COM', 'code': '3'}


class InvoiceScopeTests(unittest.TestCase):
    def test_exact_invoice_scope_allows_modes_with_unreadable_vehicle(self):
        args = fixture(); original = deepcopy(args)
        scope = invoice_shipment_scope(*args)
        self.assertEqual(scope['invoice_logical_document_id'], 'INV1')
        road = candidates(args[0], args[1], {}, args[3], REF, scope)
        self.assertEqual(road['status'], 'proposed')
        self.assertEqual([f['value'] for f in road['fields']], ['3', '3'])
        vehicle = vehicle_candidates(args[0], args[1], {}, args[3], REF, road)
        self.assertEqual(vehicle['status'], 'todo')
        self.assertEqual(vehicle['fields'], [])
        self.assertEqual(args, original)

    def test_wrong_selected_invoice_or_reference_does_not_bind(self):
        for change in ('selection', 'number', 'unconfirmed', 'unapplied'):
            args = fixture()
            if change == 'selection': args[2][0]['logical_document_id'] = 'OTHER'
            if change == 'number': args[0]['documents'][1]['document_number'] = 'AVP69538360'
            if change == 'unconfirmed': args[0]['documents'][1]['confirmed'] = False
            if change == 'unapplied': args[0]['applied']['logical_ids'] = ['CMR1']
            self.assertIsNone(invoice_shipment_scope(*args), change)

    def test_multiple_cmr_or_invoice_scope_and_duplicate_number_are_ambiguous(self):
        for change in ('two_cmr', 'two_selected', 'duplicate_invoice'):
            args = fixture()
            if change == 'two_cmr': args[0]['documents'].append({**args[0]['documents'][0], 'logical_id': 'CMR2'})
            if change == 'two_selected': args[2].append({'logical_document_id': 'INV2'})
            if change == 'duplicate_invoice': args[0]['documents'].append({**args[0]['documents'][1], 'logical_id': 'INV2'})
            self.assertIsNone(invoice_shipment_scope(*args), change)

    def test_repeated_lines_of_same_invoice_remain_one_shipment_scope(self):
        args = fixture(); args[2].append({'logical_document_id': 'INV1'})
        self.assertIsNotNone(invoice_shipment_scope(*args))

    def test_stale_sources_bad_layout_and_low_confidence_reference_fail_closed(self):
        for change in ('stale', 'missing', 'sha', 'confidence'):
            args = fixture()
            if change == 'stale': args[0]['applied']['current'] = False
            if change == 'missing': args[1]['files'][0]['state'] = 'unavailable'
            if change == 'sha': args[4][1]['source_sha256'] = 'f' * 64
            if change == 'confidence': next(w for w in args[4][1]['words'] if w['text'] == 'AVP6953836')['confidence'] = 50
            self.assertIsNone(invoice_shipment_scope(*args), change)

    def test_modal_change_other_header_and_multiple_transport_still_block_modes(self):
        for change in ('modal', 'header', 'awb'):
            args = fixture(); scope = invoice_shipment_scope(*args)
            if change == 'modal': args[3][3] = {'text': 'Multimodal transport'}
            if change == 'header': args[3][3] = {'text': 'Air waybill', 'pages': [{'start': 0, 'end': 11}]}
            if change == 'awb': args[0]['documents'].append({**args[0]['documents'][0], 'logical_id': 'AWB2', 'document_kind': 'awb'})
            self.assertEqual(candidates(args[0], args[1], {}, args[3], REF, scope)['status'], 'todo', change)

    def test_invoice_scope_does_not_authorize_a_different_vehicle_source(self):
        args = fixture(); scope = invoice_shipment_scope(*args)
        fields = {'vehicle': {'value': 'OC8747/PN292', 'logical_document_id': 'OTHER', 'page': 1}}
        road = candidates(args[0], args[1], fields, args[3], REF, scope)
        self.assertEqual(road['status'], 'proposed')
        self.assertEqual(vehicle_candidates(args[0], args[1], fields, args[3], REF, road)['fields'], [])

    def test_server_augment_passes_verified_layout_scope_without_registry_lookup(self):
        args = fixture(); doc = SimpleNamespace(id=1, sha256=args[1]['files'][0]['sha256'])
        job = SimpleNamespace(extraction={'layout_v1': args[4][1]})
        with patch('app.domain.document_register.transport_modes.preview._source', return_value=(args[3][1], job)), \
                patch('app.domain.document_register.transport_modes.road_reference', return_value=REF), \
                patch('app.domain.document_register.transport_modes.apply_to_proposal', side_effect=lambda p, r: {**p, 'transport_modes': r}), \
                patch('app.domain.document_register.transport_modes.apply_vehicle_to_proposal', side_effect=lambda p, r: {**p, 'transport_vehicle': r}), \
                patch('app.domain.document_register.shipment_countries.apply_to_proposal', side_effect=lambda p, r: {**p, 'shipment_countries': r}), \
                patch('app.domain.document_register.shipment_countries.reference', return_value=None):
            result = augment_proposal(None, None, [doc], 1, args[0], args[1], {}, {}, selected_lines=args[2])
        self.assertEqual(result['transport_modes']['status'], 'proposed')
        self.assertEqual(result['transport_vehicle']['fields'], [])


if __name__ == '__main__':
    unittest.main()
