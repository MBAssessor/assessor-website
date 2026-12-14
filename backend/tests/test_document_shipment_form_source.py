"""Pure source-binding tests: no database or server access."""
from copy import deepcopy
from unittest.mock import Mock, patch
from uuid import uuid4
import unittest

from pydantic import ValidationError

from app.domain.declarations import attachment_packager as packages
from app.domain.document_register.shipment import ShipmentFormSourceIn
from app.domain.document_register.shipment_proposal import build_proposal
from app.domain.preparation import form_source


LINE = '064b5001-f721-4ab7-a2d5-b108781a9712'
INVOICE = '28085676-d3e0-46c3-967a-879052942090'


def projection():
    def choice(value):
        return {'value': value, 'logical_document_id': INVOICE, 'page': 1,
                'reason': 'Synthetic source reviewed'}
    return {'binding': {'source_fingerprint': 'a' * 64, 'registry_revision': 2,
                        'goods_revision': 1, 'shipment_revision': 1,
                        'shipment_receipt_sha256': 'b' * 64},
            'fields': {'currency': choice('EUR'), 'total_amount': choice('6.00'),
                       'gross_weight': choice('4')},
            'lines': [{'line_id': LINE, 'logical_document_id': INVOICE,
                       'description': 'Synthetic reviewed goods', 'quantity': '2', 'unit': 'kg',
                       'unit_price': '3', 'line_amount': '6.00', 'currency': 'EUR',
                       'net_weight': '3', 'mass_unit': 'kg', 'field_provenance': {},
                       'manual_reason': 'Synthetic original reviewed'}]}


def proposal():
    value = build_proposal(draft_id=19, client_id=1, projection=projection())
    value['evidence_fingerprint'] = value['binding']['source_fingerprint']
    value['scope_reviewed_by'] = 1
    value['proposal_fingerprint'] = packages._digest({k: v for k, v in value.items()
                                                     if k != 'proposal_fingerprint'})
    return value


def reference(value):
    return {'source_kind': 'document_register_shipment', 'draft_id': 19,
            'expected_shipment_revision': value['binding']['shipment_revision'],
            'expected_shipment_receipt_sha256': value['binding']['shipment_receipt_sha256'],
            'expected_source_fingerprint': value['binding']['source_fingerprint'],
            'expected_proposal_fingerprint': value['proposal_fingerprint'], 'reviewed_scope': True}


def node(tree, *parts):
    for tag in parts:
        tree = next(c for c in tree['children'] if c['tag'] == tag)
    return tree


class ShipmentFormSourceTests(unittest.TestCase):
    def test_incremental_document_order_does_not_misidentify_saved_references(self):
        shipment=node(self.proposal['declaration'],'GoodsShipment')
        def document(sequence,code,number):
            return {'tag':'SupportingDocument','text':'','children':[
                {'tag':k,'text':v,'children':[]} for k,v in [('sequenceNumber',sequence),('type',code),('referenceNumber',number)]]}
        # Existing INV first; veterinarian appended later. Proposal enumerates
        # the same reviewed documents in another order.
        invoice=document('1','N380','INV-1');vet=document('3','C657','VET-1')
        shipment['children'].extend([invoice,vet])
        fields=[]
        for index,values in enumerate([('1','C657','VET-1'),('2','N380','INV-1')],1):
            for field,value in zip(['sequenceNumber','type','referenceNumber'],values):
                fields.append({'field':field,'path':f'Declaration/GoodsShipment[1]/SupportingDocument[{index}]/{field}','value':value})
        self.proposal['document_references']={'status':'proposed','fields':fields,'local_dates':[]}
        before=deepcopy(self.proposal['declaration'])
        result=self.validate()['document_register_shipment']['document_references']['fields']
        self.assertTrue(all(f['state']=='preserved' for f in result))
        self.assertTrue(any(f['value']=='VET-1' and '/SupportingDocument[2]/' in f['path'] for f in result))
        self.assertEqual(self.proposal['declaration'],before)
        shipment['children'].append(deepcopy(vet))
        result=self.validate()['document_register_shipment']['document_references']['fields']
        self.assertTrue(any(f['state']!='preserved' for f in result))

    def setUp(self):
        self.proposal = proposal()
        self.reference = reference(self.proposal)
        self.db = Mock(spec=['expire_all'])
        self.metadata = {'goods_identity_v1': deepcopy(self.proposal['initial_goods_identity']),
                         'mif_item_invoice_v1': deepcopy(self.proposal['initial_mif_invoice'])}

    def validate(self, tree=None, reference=None, *, client_id=1, profile_id='ex-ie515-3.10',
                 metadata=True, built=None):
        with patch('app.domain.document_register.shipment.build_proposal_in_session',
                   return_value=self.proposal if built is None else built):
            return form_source.validate_form_source(self.db, 1, client_id, profile_id,
                self.proposal['declaration'] if tree is None else tree,
                self.reference if reference is None else reference,
                editor_metadata=self.metadata if metadata is True else metadata)

    def test_current_binding_preserves_tree_goods_and_actual_mif_without_old_office_claims(self):
        before = deepcopy((self.proposal, self.reference, self.metadata))
        with patch('app.domain.document_register.shipment.build_proposal_in_session',
                   return_value=self.proposal) as rebuild:
            result = form_source.validate_form_source(self.db, 1, 1, 'ex-ie515-3.10',
                self.proposal['declaration'], self.reference, editor_metadata=self.metadata)
        rebuild.assert_called_once_with(self.db, 19, 1, expected_revision=1)
        self.db.expire_all.assert_called_once_with()
        self.assertEqual(before, (self.proposal, self.reference, self.metadata))
        self.assertEqual(result['source_kind'], 'document_register_shipment')
        self.assertEqual(result['kind'], 'preparation_form_source')
        self.assertEqual(result['snapshot_scope'], 'initial_save_only')
        self.assertTrue(all(f['state'] == 'preserved' for f in result['applied_fields']))
        goods = result['document_register_shipment']['register_goods'][0]
        self.assertEqual(goods['identity_state'], 'preserved')
        self.assertEqual([f['state'] for f in goods['saved_fields']], ['preserved', 'preserved'])
        self.assertEqual(result['document_register_shipment']['mif_item_invoice'][0]['state'], 'preserved')
        self.assertNotIn('goods_candidate_ids', result)
        self.assertNotIn('applied_goods', result)
        self.assertNotIn('ready_for_submission', result)

    def test_employee_overrides_and_removed_values_do_not_become_source_facts(self):
        tree = deepcopy(self.proposal['declaration'])
        node(tree, 'invoiceCurrency')['text'] = 'USD'
        node(tree, 'totalAmountInvoiced')['text'] = ''
        item = node(tree, 'GoodsShipment', 'GoodsItem')
        node(item, 'descriptionOfGoods')['text'] = 'Employee changed goods'
        node(item, 'netMass')['text'] = ''
        self.metadata['mif_item_invoice_v1'][0]['invoice_amount_text'] = '7.00'
        result = self.validate(tree)
        fields = {f['field']: f for f in result['applied_fields']}
        self.assertEqual(fields['currency']['state'], 'manual_override')
        self.assertEqual(fields['currency']['value'], 'EUR')
        self.assertEqual(fields['total_amount']['state'], 'removed')
        goods = result['document_register_shipment']['register_goods'][0]
        self.assertEqual([f['state'] for f in goods['saved_fields']], ['manual_override', 'removed'])
        self.assertEqual(result['document_register_shipment']['mif_item_invoice'][0]['state'], 'manual_override')

    def test_omitted_editor_metadata_is_unverified_not_assumed_from_proposal(self):
        result = self.validate(metadata=None)['document_register_shipment']
        self.assertFalse(result['editor_metadata_checked'])
        self.assertEqual(result['register_goods'][0]['identity_state'], 'unverified')
        self.assertTrue(all(f['state'] == 'unresolved' for f in result['register_goods'][0]['saved_fields']))
        self.assertEqual(result['mif_item_invoice'][0]['state'], 'unverified')

    def test_omitted_invoice_metadata_is_removed_not_preserved(self):
        self.metadata['mif_item_invoice_v1'] = []
        result = self.validate()['document_register_shipment']['mif_item_invoice'][0]
        self.assertEqual(result['state'], 'removed')
        self.assertIsNone(result['saved_value'])

    def test_invalid_or_foreign_editor_identity_is_not_trusted(self):
        for metadata in ({'goods_identity_v1': [], 'mif_item_invoice_v1': []},
                         {'goods_identity_v1': self.metadata['goods_identity_v1'],
                          'mif_item_invoice_v1': [{'goods_id': str(uuid4()), 'invoice_amount_text': '6.00'}]}):
            with self.subTest(metadata=metadata), self.assertRaises(packages.DeclarationAttachmentValidationError):
                self.validate(metadata=metadata)

    def test_changed_identity_marks_original_row_removed(self):
        new_id = str(uuid4())
        self.metadata['goods_identity_v1'][0]['goods_id'] = new_id
        self.metadata['mif_item_invoice_v1'][0]['goods_id'] = new_id
        result = self.validate()['document_register_shipment']
        self.assertEqual(result['register_goods'][0]['identity_state'], 'removed')
        self.assertTrue(all(f['state'] == 'removed' for f in result['register_goods'][0]['saved_fields']))
        self.assertEqual(result['mif_item_invoice'][0]['state'], 'removed')

    def test_revision_receipt_source_and_proposal_must_all_match(self):
        for key, value in [('expected_shipment_revision', 2),
                           ('expected_shipment_receipt_sha256', 'c' * 64),
                           ('expected_source_fingerprint', 'c' * 64),
                           ('expected_proposal_fingerprint', 'c' * 64)]:
            with self.subTest(key=key), self.assertRaises(packages.DeclarationAttachmentConflictError):
                self.validate(reference={**self.reference, key: value})

    def test_current_catalog_and_no_final_authority_are_required(self):
        for change in ({'catalog_sha256': 'c' * 64}, {'ready_for_submission': True},
                       {'handoff_available': True}):
            with self.subTest(change=change), self.assertRaises((packages.DeclarationAttachmentConflictError,
                                                               packages.DeclarationAttachmentValidationError)):
                self.validate(built={**self.proposal, **change})

    def test_cross_client_wrong_profile_and_unreviewed_contract_fail(self):
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            self.validate(client_id=2)
        with self.assertRaises(packages.DeclarationAttachmentValidationError):
            self.validate(profile_id='im-other')
        for change in ({'reviewed_scope': False}, {'reviewed_scope': 1}, {'draft_id': '19'},
                       {'expected_shipment_revision': True}, {'extra': 'no'}):
            with self.subTest(change=change), self.assertRaises(packages.DeclarationAttachmentValidationError):
                self.validate(reference={**self.reference, **change})

    def test_stale_builder_failure_is_not_replaced_with_a_cached_snapshot(self):
        with patch('app.domain.document_register.shipment.build_proposal_in_session',
                   side_effect=packages.DeclarationAttachmentConflictError('document_register_shipment_stale')):
            with self.assertRaisesRegex(packages.DeclarationAttachmentConflictError, 'shipment_stale'):
                form_source.validate_form_source(self.db, 1, 1, 'ex-ie515-3.10',
                    self.proposal['declaration'], self.reference, editor_metadata=self.metadata)

    def test_same_input_is_deterministic_for_existing_record_save_rechecks(self):
        self.assertEqual(self.validate(), self.validate())

    def test_unknown_source_kind_cannot_silently_use_the_new_validator(self):
        with self.assertRaises(packages.DeclarationAttachmentValidationError):
            self.validate(reference={**self.reference, 'source_kind': 'unrecognized'})

    def test_old_office_source_contract_remains_a_distinct_path(self):
        ref = {'draft_id': 19, 'fields': ['currency', 'total_amount'],
               'expected_evidence_fingerprint': 'a' * 64,
               'expected_proposal_fingerprint': self.proposal['proposal_fingerprint'], 'reviewed_scope': True}
        with patch.object(form_source, 'build_declaration_proposal_in_session', return_value=self.proposal) as old:
            result = form_source.validate_form_source(self.db, 1, 1, 'ex-ie515-3.10',
                                                     self.proposal['declaration'], ref)
        old.assert_called_once()
        self.assertNotIn('source_kind', result)
        self.assertNotIn('document_register_shipment', result)

    def test_forms_api_union_and_wrapper_pass_actual_validated_editor_metadata(self):
        from app.api.v1.endpoints import record_templates as api
        payload = api.CustomsFormIn(profile_id='ex-ie515-3.10', declaration=self.proposal['declaration'],
                                   request_id=uuid4(), preparation_source=self.reference)
        self.assertIsInstance(payload.preparation_source, ShipmentFormSourceIn)
        user = Mock(id=1)
        with patch.object(form_source, 'validate_form_source', return_value={'ok': True}) as validator:
            self.assertEqual(api._preparation_form_source(self.db, user, 1, 'ex-ie515-3.10',
                self.proposal['declaration'], self.reference, self.metadata), {'ok': True})
        validator.assert_called_once_with(self.db, 1, 1, 'ex-ie515-3.10', self.proposal['declaration'],
                                          self.reference, editor_metadata=self.metadata)
        with self.assertRaises(ValidationError):
            api.CustomsFormIn(profile_id='ex-ie515-3.10', declaration=self.proposal['declaration'],
                             request_id=uuid4(), preparation_source={**self.reference, 'reviewed_scope': 1})


if __name__ == '__main__':
    unittest.main()
