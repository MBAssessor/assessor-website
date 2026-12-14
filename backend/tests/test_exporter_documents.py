"""MT archive documents and actual IE515 references; disposable PG13 schemas only."""
from copy import deepcopy
import json
import unittest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import text
from app.schemas.party_registry import RegistryDocument, PartyDetails
from app.services import exporter_archive as gate
from tests import test_exporter_archive as fixtures
tree=fixtures.tree


class ExporterDocumentTests(unittest.TestCase):
    def setUp(self):
        self.fx=fixtures.ExporterArchiveTests();self.fx.setUp();self.addCleanup(self.fx.doCleanups)

    def documents(self,rows,**details):
        self.fx.extend_linux_party({'documents':rows,**details})

    def read_details(self):
        with self.fx.fx.sessions() as db:
            value=db.execute(text('SELECT details_json FROM declaration_parties WHERE id=:id'),{'id':self.fx.ident}).scalar_one()
            return json.loads(value) if isinstance(value,str) else value

    def test_document_date_schema_legacy_empty_and_strict_iso(self):
        self.assertEqual(RegistryDocument(code='9L32',number='SYNTHETIC').date,'')
        self.assertEqual(RegistryDocument(code='9L32',date='2017-07-26').date,'2017-07-26')
        for value in ['2017-7-26','2017-02-30','yesterday','20170726']:
            with self.subTest(value=value),self.assertRaises(ValidationError):RegistryDocument(date=value)
        restored=PartyDetails.model_validate({'documents':[{'code':'9L32','number':'SYNTHETIC','note':'Retain note'}]})
        self.assertEqual(restored.documents[0].note,'Retain note')

    def test_get_exposes_unique_archive_contract_without_save_or_seed(self):
        document={'code':'9L32','number':'MT-FROM-ARCHIVE','date':'2017-07-26','note':'Private retained note'}
        self.documents([document],phone='Private phone')
        before=self.fx.snapshot();state=self.fx.state()
        self.assertEqual(state['archive_contract'],{'mt_number':'MT-FROM-ARCHIVE','mt_date':'2017-07-26','valid_to':None})
        self.assertIsNone(state['saved']);self.assertFalse(state['confirmed']);self.assertEqual(state['revision'],0)
        self.assertNotIn('Private',json.dumps(state));self.assertEqual(before,self.fx.snapshot())

    def test_explicit_save_synchronizes_document_and_contract_preserving_all_other_fields(self):
        other={'code':'N380','number':'INVOICE-KEEP','date':'2026-01-01','note':'Keep exact note'}
        old={'code':'9L32','number':'OLD','note':'Keep contract note'}
        self.documents([other,old],phone='KEEP PHONE',bank_account='KEEP BANK')
        saved=self.fx.save();details=self.read_details()
        self.assertEqual(details['documents'][0],other)
        self.assertEqual(details['documents'][1],{'code':'9L32','number':'MT-PRIVATE-TEST','date':'2026-01-01','note':'Keep contract note'})
        self.assertEqual(details['phone'],'KEEP PHONE');self.assertEqual(details['bank_account'],'KEEP BANK')
        self.assertFalse(saved['confirmed']);self.assertEqual(saved['data_blockers'],[])
        self.fx.write('confirm',self.fx.confirmation());self.assertTrue(self.fx.check()['ready'])

    def test_identical_duplicates_preserved_but_different_contracts_block_without_overwrite(self):
        source={'code':'9L32','number':'OLD','date':'2017-07-26','note':'A'}
        self.documents([source,{**source,'note':'B'}])
        state=self.fx.state();self.assertEqual(state['archive_document_blockers'],[])
        self.fx.save();rows=self.read_details()['documents']
        self.assertEqual(len(rows),2);self.assertEqual([r['note'] for r in rows],['A','B'])
        self.documents([source,{**source,'number':'DIFFERENT'}]);before=self.fx.snapshot()
        self.assertIn('mt_document_ambiguous',self.fx.state()['blockers'])
        with self.assertRaises(HTTPException) as caught:self.fx.save()
        self.assertEqual(caught.exception.detail['reason'],'exporter_archive_document_conflict')
        self.assertEqual(before,self.fx.snapshot())

    def test_missing_archive_date_stays_unknown_and_metadata_edit_invalidates_existing_confirmation(self):
        self.documents([{'code':'9L32','number':'KNOWN','note':'No date supplied'}])
        self.assertEqual(self.fx.state()['archive_contract']['mt_date'],'')
        self.assertIn('mt_document_date_missing',self.fx.state()['blockers'])
        self.fx.approved();before=self.fx.state();history=before['history']
        details=self.read_details();details['documents'][0]['date']='2025-01-01'
        self.documents(details['documents'])
        state=self.fx.state();self.assertFalse(state['confirmed'])
        self.assertIn('mt_document_contract_mismatch',state['blockers']);self.assertEqual(state['history'],history)

    def test_actual_document_projection_required_for_each_item_or_shared_once(self):
        self.fx.approved();value=tree();shipment=value['children'][1];item=shipment['children'][0]
        second=deepcopy(item);shipment['children'].append(second)
        self.assertTrue(self.fx.check(value)['ready'])
        second['children']=[]
        self.assertIn('mt_document_projection_missing',self.fx.check(value)['blockers'])
        shared=deepcopy(item['children'][0]);item['children']=[];shipment['children'].append(shared)
        self.assertTrue(self.fx.check(value)['ready'])
        second['children'].append(deepcopy(shared))
        self.assertIn('mt_document_projection_duplicate',self.fx.check(value)['blockers'])
        shipment['children'].remove(shared);item['children'].append(deepcopy(shared))
        second['children'][0]['children'].append({'tag':'dateOfValidity','text':'2025-01-01','children':[]})
        self.assertIn('mt_document_validity_mismatch',self.fx.check(value)['blockers'])
        second['children'][0]['children'].pop()
        second['children'].append(deepcopy(shared))
        self.assertIn('mt_document_projection_duplicate',self.fx.check(value)['blockers'])

    def test_snapshot_only_contract_does_not_authorize_xml_and_legacy_history_retained(self):
        self.fx.approved();history=self.fx.state()['history'];value=tree()
        value['children'][0]['registry_snapshot']={'details':{'documents':[{'code':'9L32','number':'MT-PRIVATE-TEST','date':'2026-01-01'}]}}
        value['children'][1]['children'][0]['children']=[]
        self.assertIn('mt_document_projection_missing',self.fx.check(value)['blockers'])
        details=self.read_details();details.pop('documents');self.documents([],phone='Retain')
        state=self.fx.state();self.assertIn('mt_document_missing',state['blockers']);self.assertEqual(state['history'],history)
        self.fx.save();self.assertFalse(self.fx.state()['confirmed']);self.assertEqual(len(self.fx.state()['history']),3)

    def test_audit_failure_rolls_back_document_core_and_ledger_together(self):
        from unittest.mock import patch
        before=self.fx.snapshot()
        with patch.object(gate,'log_event_system',side_effect=RuntimeError('synthetic audit fail')):
            with self.assertRaisesRegex(RuntimeError,'audit fail'):self.fx.save()
        self.assertEqual(before,self.fx.snapshot())

class MTValiditySemanticsTests(unittest.TestCase):
    def test_missing_validity_is_not_missing_issue_date(self):
        value=tree();contract={'mt_number':'MT-PRIVATE-TEST','mt_date':'2026-01-01','valid_to':None}
        self.assertEqual(gate.declaration_document_blockers(value,contract),[])
        doc=value['children'][1]['children'][0]['children'][0]
        doc['children'].append({'tag':'dateOfValidity','text':'2026-01-01','children':[]})
        self.assertIn('mt_document_validity_mismatch',gate.declaration_document_blockers(value,contract))
        contract['valid_to']='2028-01-01'
        self.assertIn('mt_document_validity_mismatch',gate.declaration_document_blockers(value,contract))
        doc['children'][-1]['text']='2028-01-01'
        self.assertEqual(gate.declaration_document_blockers(value,contract),[])
    def test_archive_date_metadata_cannot_masquerade_as_pdf_evidence(self):
        from app.schemas.paper_data import validate_paper_data
        data={'version':1,'profile':'ex-ie515-3.10','archive_contract_date':{'value':'2017-07-26','reference_number':'MT','type':'9L32','party_id':'synthetic','party_version':1}}
        self.assertEqual(validate_paper_data('SupportingDocument',data),data)
        data['archive_contract_date']['value']='2017-02-30'
        with self.assertRaises(ValueError):validate_paper_data('SupportingDocument',data)
