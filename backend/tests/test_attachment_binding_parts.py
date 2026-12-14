import unittest
from unittest.mock import patch,MagicMock
from types import SimpleNamespace
from app.domain.document_register import attachment_binding as binding

class BindingPartsTests(unittest.TestCase):
    def test_new_profile_uses_current_registered_candidates_and_one_logical_copy(self):
        row={'document_id':60,'candidate_id':'a'*64,'source_sha256':'b'*64,'pages':[5,6]}
        output={**row,'job_id':'job','state':'needs_review','source_current':True,'output_sha256':'c'*64,
            'output_size':100,'copy_profile':'page_parts_2500k_v1','parts':[{'part_number':1},{'part_number':2}]}
        record={k:None for k in ('record_id','lrn','status','mrn','latest_dataset_id','latest_version_no','latest_dataset_status','dataset_sha256','catalog_sha256')}
        record['record_id']=1;source={'source_fingerprint':'d'*64}
        db=MagicMock();db.execute.return_value.scalar_one.return_value=False
        draft=SimpleNamespace(id=22)
        with patch.object(binding.saved_forms,'_ledger',return_value={'items':[{'record_id':1}]}), \
             patch.object(binding.shipment_context,'_latest',return_value=record), \
             patch.object(binding.jobs,'_source',return_value=(source,4)) as current, \
             patch.object(binding.reviews,'_ledger',return_value={}), \
             patch.object(binding.reviews,'_response',return_value={'revision':4,'source_current':True}), \
             patch.object(binding.selection,'_policy',return_value=({},None)), \
             patch.object(binding.jobs,'_load',return_value={}), \
             patch.object(binding.jobs,'_response',return_value={'jobs':[output]}), \
             patch.object(binding.jobs,'_job_candidates',return_value=[row]) as candidates, \
             patch.object(binding,'_xml',return_value={}):
            result=binding._observe(db,draft,[],1,1,1)
        current.assert_called_once_with(db,draft,1)
        candidates.assert_called_once_with(source,[],'page_parts_2500k_v1')
        self.assertEqual(result['copy_candidate_count'],1)
        self.assertEqual(result['current_copy_receipt_count'],1)
        self.assertEqual(len(result['copies'][0]['parts']),2)
