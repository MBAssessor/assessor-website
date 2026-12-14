from copy import deepcopy
from hashlib import sha256
import json,unittest
from types import SimpleNamespace
from unittest.mock import Mock
from app.domain.preparation.current_shipment_source_freshness import _latest
from app.domain.declarations import attachment_packager as packages

class CurrentJSONBTests(unittest.TestCase):
    def database(self,raw,digest,client=1):
        def result(row):
            out=Mock();out.mappings.return_value.first.return_value=row;return out
        db=Mock();db.get_bind.return_value.dialect.name='postgresql'
        db.execute.side_effect=[result({'id':1,'client_id':client,'record_type':'EX'}),
            result({'id':19,'version_no':19,'dataset_json':raw,'dataset_sha256':digest})]
        return db
    def data(self):return {'record_type':'EX','metadata':{'customs_form_id':'ex-ie515-3.10',
        'declaration_template':{'tag':'Declaration','text':'','children':[]}}}
    def test_pg13_jsonb_and_exact_serialized_data_have_the_same_verified_metadata(self):
        data=self.data();raw=json.dumps(data,sort_keys=True,ensure_ascii=False);digest=sha256(raw.encode()).hexdigest()
        left=_latest(self.database(raw,digest),1,1)
        right=_latest(self.database(data,digest),1,1)
        self.assertEqual(left[1],right[1]);self.assertEqual(data,self.data())
    def test_jsonb_content_change_is_not_accepted_by_recanonicalization(self):
        data=self.data();digest=sha256(json.dumps(data,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        data['metadata']['declaration_template']['text']='changed'
        with self.assertRaises(packages.DeclarationAttachmentValidationError):
            _latest(self.database(data,digest),1,1)
    def test_other_client_is_still_denied_before_reading_dataset(self):
        with self.assertRaises(packages.DeclarationAttachmentAccessError):
            _latest(self.database(self.data(),'a'*64,client=2),1,1)
