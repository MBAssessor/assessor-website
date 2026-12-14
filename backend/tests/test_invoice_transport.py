from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.domain.document_register import invoice_transport, transport_modes
from app.domain.preparation.declaration_proposal import _set_leaf
from app.services.customs_forms import blank, profile
from test_document_layout_tables import context, word


def fixture(numbers=('QC8747/PN292', 'QC8747/PN292'), confidence=95):
    pages = [[word('Truck', 20, 80, 45), word('No:', 75, 80, 25),
              word(value, 110, 80, 160, confidence=confidence), word('/', 280, 80)] for value in numbers]
    review, document, layout = context(pages); review['complete'] = True
    invoice = {'logical_id': 'INV1', 'document_id': 1, 'document_kind': 'invoice',
               'confirmed': True, 'document_number': 'INV-42', 'page_start': 1, 'page_end': len(pages)}
    registry = {'source_current': True, 'documents': [invoice],
                'applied': {'current': True, 'logical_ids': ['INV1']}}
    source = {'files': [{'document_id': 1, 'state': 'available', 'sha256': document['source_sha256']}]}
    scope = {'binding': 'cmr_box5_selected_invoice_v1', 'invoice_logical_document_id': 'INV1'}
    road = {'status': 'proposed', 'binding': {}, 'sources': [{'document_kind': 'cmr', 'scope_source': scope}]}
    return registry, source, [{'logical_document_id': 'INV1'}], {1: review}, {1: layout}, road


class InvoiceTransportTests(unittest.TestCase):
    def test_repeated_identical_invoice_values_corroborate_without_changing_input(self):
        args = fixture(); before = deepcopy(args)
        result = invoice_transport.candidates(*args)
        self.assertEqual(result['status'], 'proposed')
        self.assertEqual({f['field']: f['value'] for f in result['fields']},
                         {'sequence': '1', 'departure_identification': 'QC8747/PN292'})
        self.assertEqual(len(result['sources']), 2)
        self.assertEqual(result['fields'][1]['source']['document_kind'], 'invoice')
        self.assertFalse(result['ready_for_submission'])
        self.assertEqual(args, before)
        for item in result['sources']:
            evidence = item['evidence']
            self.assertEqual(args[3][1]['text'][evidence['start']:evidence['end']], evidence['raw_value'])

    def test_different_invoice_page_values_fail_closed(self):
        result = invoice_transport.candidates(*fixture(('QC8747/PN292', 'OTHER45/PN292')))
        self.assertEqual(result['fields'], [])
        self.assertIn('invoice_transport_conflicting_values', result['todo'])

    def test_low_confidence_no_header_wrong_geometry_or_unverified_layout_is_todo(self):
        for change in ('confidence', 'header', 'geometry', 'layout'):
            args = fixture(numbers=('QC8747/PN292',), confidence=84 if change == 'confidence' else 95)
            if change == 'header':
                args[3][1]['text'] = args[3][1]['text'].replace('Truck', 'Other')
            if change == 'geometry':
                args[4][1]['words'][2]['top'] = 140
            if change == 'layout':
                args[4][1]['source_sha256'] = 'b' * 64
            self.assertEqual(invoice_transport.candidates(*args)['fields'], [], change)

    def test_wrong_invoice_multiple_selected_stale_unapplied_and_nonroad_are_todo(self):
        for change in ('selection', 'multiple', 'stale', 'unapplied', 'unconfirmed', 'road', 'missing_layout'):
            args = fixture()
            if change == 'selection': args[2][0]['logical_document_id'] = 'OTHER'
            if change == 'multiple': args[2].append({'logical_document_id': 'INV2'})
            if change == 'stale': args[0]['source_current'] = False
            if change == 'unapplied': args[0]['applied']['logical_ids'] = []
            if change == 'unconfirmed': args[0]['documents'][0]['confirmed'] = False
            if change == 'road': args[5]['status'] = 'todo'
            if change == 'missing_layout': args[4].clear()
            self.assertEqual(invoice_transport.candidates(*args)['fields'], [], change)

    def test_cannot_take_identifier_outside_selected_invoice_pages(self):
        args = fixture(); args[0]['documents'][0].update(page_start=3, page_end=3)
        self.assertEqual(invoice_transport.candidates(*args)['fields'], [])

    def test_only_formatting_separator_is_removed_and_letters_are_never_repaired(self):
        result = invoice_transport.candidates(*fixture(('OC8747/PN292/',)))
        self.assertEqual(result['fields'][1]['value'], 'OC8747/PN292')
        self.assertTrue(result['sources'][0]['formatting_suffix_removed'])

    def test_nationality_type_and_border_vehicle_are_not_inferred(self):
        result = invoice_transport.candidates(*fixture())
        self.assertEqual(len(result['fields']), 2)
        self.assertEqual(len(result['todo']), 3)
        self.assertTrue(all('/DepartureTransportMeans/' in f['path'] for f in result['fields']))

    def test_existing_different_target_is_preserved_without_partial_sequence(self):
        proposal = {'declaration': blank(profile('ex-ie515-3.10')['tree'])}
        _set_leaf(proposal['declaration'], profile('ex-ie515-3.10')['tree'],
                  transport_modes.VEHICLE_PATHS['departure_identification'], 'KEEP123')
        before = deepcopy(proposal)
        result = transport_modes.apply_vehicle_to_proposal(proposal, invoice_transport.candidates(*fixture()))
        self.assertEqual(result['declaration'], before['declaration'])
        self.assertEqual(result['transport_vehicle']['status'], 'todo')

    def test_augment_never_uses_fallback_for_an_explicitly_blank_or_selected_vehicle(self):
        from test_document_transport_invoice_scope import fixture as cmr_fixture
        args = cmr_fixture(); doc = SimpleNamespace(id=1, sha256=args[1]['files'][0]['sha256'])
        job = SimpleNamespace(extraction={'layout_v1': args[4][1]})
        for fields in ({'vehicle': {}}, {'vehicle': {'value': 'KEEP', 'logical_document_id': 'OTHER', 'page': 1}}):
            with patch.object(transport_modes.preview, '_source', return_value=(args[3][1], job)), \
                 patch.object(transport_modes, 'road_reference', return_value={'list_id': '465COM', 'code': '3'}), \
                 patch.object(transport_modes, 'apply_to_proposal', side_effect=lambda p,r:{**p,'transport_modes':r}), \
                 patch.object(transport_modes, 'apply_vehicle_to_proposal', side_effect=lambda p,r:{**p,'transport_vehicle':r}), \
                 patch('app.domain.document_register.shipment_countries.reference', return_value=None), \
                 patch('app.domain.document_register.shipment_countries.apply_to_proposal', side_effect=lambda p,r:p), \
                 patch.object(invoice_transport, 'candidates', side_effect=AssertionError('Explicit vehicle must be preserved')):
                transport_modes.augment_proposal(None, None, [doc], 1, args[0], args[1], fields, {}, selected_lines=args[2])


if __name__ == '__main__': unittest.main()
