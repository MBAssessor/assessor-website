"""Current selected-value report is separate from initial provenance or approval."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from sqlalchemy import text

from app.domain.declarations import attachment_packager as packages
from app.domain.preparation import current_shipment_source_freshness as current
from app.domain.preparation.form_source import validate_form_source
from app.domain.preparation import form_preflight
from app.models import OrderDraft
import test_document_shipment_save as fixtures
import test_document_shipment_form_source as pure


class CurrentShipmentComparisonTests(unittest.TestCase):
    def setUp(self):
        self.helper = pure.ShipmentFormSourceTests()
        self.helper.setUp()
        self.proof = self.helper.validate()
        self.ids = self.helper.metadata['goods_identity_v1']

    def test_exact_mapped_values_and_stable_ids_and_mif(self):
        checks, missing = current._comparisons(self.proof, self.ids)
        self.assertFalse(missing)
        self.assertTrue(checks and all(c['matches'] for c in checks))
        before = deepcopy(self.proof)
        self.proof['document_register_shipment']['register_goods'][0]['identity_state'] = 'removed'
        self.assertTrue(any(not c['matches'] for c in current._comparisons(self.proof, self.ids)[0]))
        self.proof = before
        self.proof['applied_fields'][0]['state'] = 'manual_override'
        self.assertTrue(any(not c['matches'] for c in current._comparisons(self.proof, self.ids)[0]))

    def test_unresolved_new_group_is_visible_but_not_a_saved_value_mismatch(self):
        self.proof['document_register_shipment']['collection_rules']={
            'current_target_transfer':{'fields':[], 'groups':[
                {'group':'gross_mass','status':'blocked','reason':'condition_pending'}]}}
        checks,missing=current._comparisons(self.proof,self.ids)
        self.assertFalse(missing)
        self.assertTrue(checks and all(row['matches'] for row in checks))
        self.assertEqual(self.proof['document_register_shipment']['collection_rules']
            ['current_target_transfer']['groups'][0]['status'],'blocked')

    def test_missing_or_unverified_and_partial_attribution_never_matches(self):
        for edit in (
            lambda p: p['document_register_shipment'].update(editor_metadata_checked=False),
            lambda p: p['document_register_shipment'].update(mif_item_invoice=[]),
            lambda p: p['document_register_shipment']['register_goods'][0].update(saved_fields=[])):
            proof = deepcopy(self.proof); edit(proof)
            self.assertTrue(current._comparisons(proof, self.ids)[1])
        proof = deepcopy(self.proof)
        proof['document_register_shipment']['mif_item_invoice'][0]['saved_value'] = '999'
        self.assertTrue(any(not c['matches'] for c in current._comparisons(proof, self.ids)[0]))
        self.assertTrue(any(not c['matches'] for c in current._comparisons(self.proof, [])[0]))


class CurrentShipmentPgTests(unittest.TestCase):
    def test_current_same_record_auth_linkage_stale_source_and_unchanged_history(self):
        helper = fixtures.ShipmentSaveTests();helper.setUp();self.addCleanup(helper.doCleanups)
        fx = helper.fx
        with fx.sessions() as db:
            record_id = helper.save(db)['id']
        def inspect(actor=1, rid=None):
            with fx.sessions() as db:
                return current.inspect_current_shipment_sources_in_session(db,1,actor,record_id if rid is None else rid)
        def snapshot():
            with fx.sessions() as db:
                return {table:[tuple(r) for r in db.execute(text('SELECT * FROM '+table+' ORDER BY 1'))]
                        for table in ['records','record_datasets','order_drafts','audit_log']}
        before = snapshot()
        report = inspect()
        self.assertEqual(report['state'], 'current', report)
        self.assertFalse(report['approved']);self.assertFalse(report['ready_for_submission'])
        self.assertFalse(report['new_human_review']);self.assertFalse(report['can_send'])
        self.assertEqual(report['scope'], 'technical_selected_values_only')
        self.assertEqual(report['binding']['record_id'], record_id)
        self.assertTrue(report['binding']['registry_receipt_sha256'])
        self.assertTrue(report['binding']['goods_receipt_sha256'])
        public = form_preflight.inspect_saved_form_preflight(1,1,record_id)
        self.assertEqual(public['current_shipment_source_freshness']['state'],'current')
        self.assertFalse(public['ready_for_submission'])
        with fx.sessions() as db:
            internal = form_preflight.inspect_saved_form_preflight_in_session(
                db,db.get(OrderDraft,1),1,1,record_id)
        self.assertEqual(internal['current_shipment_source_freshness']['state'],'unavailable')
        self.assertEqual(internal['current_shipment_source_freshness']['issues'],['current_actor_required'])
        self.assertNotEqual(public['fingerprint'], internal['fingerprint'])
        with self.assertRaises(packages.DeclarationAttachmentAccessError):inspect(actor=2)
        with self.assertRaises(packages.DeclarationAttachmentAccessError):inspect(rid=999)
        original = current.validate_form_source
        def overridden(*args, **kwargs):
            proof = original(*args, **kwargs)
            proof['document_register_shipment']['mif_item_invoice'][0]['state']='manual_override'
            return proof
        with patch.object(current,'validate_form_source',side_effect=overridden):
            self.assertEqual(inspect()['state'],'mismatch')
        with patch.object(current.shipment,'build_proposal_in_session',
                          side_effect=packages.DeclarationAttachmentConflictError('source_stale')):
            self.assertEqual(inspect()['state'],'unavailable')
        with patch.object(current.shipment,'build_proposal_in_session',
                          side_effect=packages.DeclarationAttachmentConflictError('document_descriptions_approval_required')):
            self.assertEqual(inspect()['issues'],['current_shipment_description_review_required'])
        self.assertEqual(before,snapshot())


class CurrentShipmentLegacyPreflightTests(unittest.TestCase):
    def test_legacy_preflight_does_not_impersonate_or_invoke_shipment_report(self):
        import test_preparation_source_freshness as legacy
        helper=legacy.ScalarSourceFreshnessTests();helper.setUp();self.addCleanup(helper.doCleanups)
        with patch.object(current,'inspect_current_shipment_sources_in_session',
                          side_effect=AssertionError('Legacy form must not invoke shipment report')):
            report=helper.preflight()
        self.assertEqual(report['current_shipment_source_freshness']['state'],'not_applicable')
        self.assertEqual(report['initial_source_freshness']['state'],'current')
        self.assertNotIn('initial_sources_require_review',report['blockers'])


if __name__=='__main__':unittest.main()
