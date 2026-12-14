import unittest
from unittest.mock import patch
from app.domain.declarations import attachment_packager as packages
from app.domain.document_register import attachment_selection as selection
import test_attachment_packages as fixtures


class C657PlanTests(unittest.TestCase):
    def setUp(self):
        self.fx=fixtures.AttachmentPackageTests();self.fx.setUp();self.addCleanup(self.fx.doCleanups)
        self.fx.add_document(2,fixtures.pdf_bytes(2),filename='transit.pdf')
        self.fx.add_document(3,fixtures.pdf_bytes(2),filename='export.pdf')

    def plan(self):
        return {'declaration_version':'local-existing-v12','references':[
            {'kind':'supporting','logical_type':'INV','code':'N380','number':'INV-1','files':[{'document_id':1,'pages':[2]}]},
            {'kind':'supporting','logical_type':'VETERINARY_CERTIFICATE','code':'C657','number':'TRANSIT-1','date':'2026-10-27','files':[{'document_id':2,'pages':[1,2]}]},
            {'kind':'supporting','logical_type':'VETERINARY_CERTIFICATE','code':'C657','number':'EXPORT-1','date':'2026-10-27','files':[{'document_id':3,'pages':[1,2]}]}],'excluded':[]}

    def test_two_certificates_same_code_distinct_references_and_no_approval(self):
        before=self.fx.root.joinpath('document_pipeline').exists()
        result=packages.save_attachment_plan(1,1,self.plan())
        refs=[r for r in result['selection']['references'] if r['code']=='C657']
        self.assertEqual(len(refs),2);self.assertNotEqual(refs[0]['number'],refs[1]['number'])
        self.assertNotEqual(refs[0]['files'],refs[1]['files'])
        self.assertFalse(result['package_ready'] or result['sent'])
        replay=packages.save_attachment_plan(1,1,self.plan(),expected_fingerprint=result['fingerprint'])
        self.assertEqual(result['fingerprint'],replay['fingerprint'])
        self.assertTrue(before)

    def test_audit_failure_rolls_back_plan(self):
        with patch.object(packages,'log_event_system',side_effect=RuntimeError('synthetic audit failure')):
            with self.assertRaises(RuntimeError):packages.save_attachment_plan(1,1,self.plan())
        self.assertEqual(packages.get_attachment_plan(1,1)['state'],'unplanned')

    def test_existing_plan_CAS_conflict_preserves_previous_selection(self):
        result=packages.save_attachment_plan(1,1,self.plan())
        with self.assertRaises(packages.DeclarationAttachmentConflictError):
            packages.save_attachment_plan(1,1,self.plan(),expected_fingerprint='0'*64)
        self.assertEqual(packages.get_attachment_plan(1,1)['fingerprint'],result['fingerprint'])
