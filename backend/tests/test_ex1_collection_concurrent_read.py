from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import MagicMock,patch
import unittest
from sqlalchemy.exc import OperationalError
from app.api.v1.endpoints import record_templates as api
from app.domain.declarations import attachment_packager as packages

class CollectionConcurrentReadTests(unittest.TestCase):
    def call(self,effect):
        db=MagicMock();actor=SimpleNamespace(id=1)
        state=({}, {'id':19,'version_no':19}, {'metadata':{'customs_form_id':'ex-ie515-3.10',
            'preparation_source_v1':{'source_kind':'document_register_shipment','draft_id':22}}},
            {'tag':'Declaration','children':[]},True)
        with ExitStack() as stack:
            stack.enter_context(patch.object(api,'staff'))
            stack.enter_context(patch.object(api,'template_state',return_value=state))
            stack.enter_context(patch('app.services.customs_forms.profile',return_value={}))
            stack.enter_context(patch('app.services.customs_forms.inspect',return_value={}))
            stack.enter_context(patch('app.domain.document_register.ex1_collection_catalog.evaluate',return_value={}))
            stack.enter_context(patch('app.domain.preparation.current_shipment_source_freshness.inspect_current_shipment_sources_in_session',side_effect=effect))
            result=api.check_saved_ex1_collection(1,19,db,actor)
        db.commit.assert_not_called()
        return result,db
    def test_lock_timeout_returns_unavailable_without_approval_and_rolls_back_savepoint(self):
        result,db=self.call(OperationalError('select',{},Exception('lock timeout')))
        self.assertEqual(result['collection_current_sources']['state'],'unavailable')
        self.assertFalse(result['collection_current_sources']['can_send'])
        self.assertNotIn('transfer_groups',result['collection_report'])
        self.assertIsNotNone(db.begin_nested.return_value.__exit__.call_args.args[0])
    def test_access_error_is_not_misrepresented_as_temporary_unavailability(self):
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            self.call(packages.DeclarationAttachmentAccessError('denied'))
    def test_successful_comparison_preserves_groups(self):
        result,_=self.call(lambda *args:{'state':'mismatch','collection_transfer':{'groups':[
            {'group':'invoice','status':'proposed','fields':['currency','total_amount']}]}})
        self.assertEqual(result['collection_report']['transfer_groups'][0]['group'],'invoice')
