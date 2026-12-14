"""Read-only tenant carrier lookup. All writes below are synthetic fixture setup."""
from copy import deepcopy
import json,unittest
from uuid import uuid4
from unittest.mock import patch
from sqlalchemy import text
from app.domain.document_register import carrier_registry as carrier
import test_attachment_packages as fixtures

REF={'list_id':'419COM','sha256':'a'*64,'on':'2026-11-03','aliases':{'UZ':['UZBEKISTAN'],'LT':['LITHUANIA']}}
def observation(**values):
    fields={}
    for key,value in {'name':'PE „TILLA KAMAZ“','country_name':'UZBEKISTAN',**values}.items():
        if value is None:continue
        fields[key]={'value':value,'confidence':95,'evidence':{'document_id':1,'source_sha256':'b'*64,'page':1,'start':0,'end':len(value),'raw_value':value},
            'layout_evidence':{'role':'cmr_box16_carrier','words':[{'text':value}],'anchors':[{'text':'16'}]}}
    return {'version':'cmr_carrier_v1','document_id':1,'source_sha256':'b'*64,'fields':fields,
        'observations':[{'role':'cmr_box16_carrier','fields':deepcopy(fields)}]}

class CarrierRegistryTests(unittest.TestCase):
    def setUp(self):
        self.fx=fixtures.AttachmentPackageTests();self.fx.setUp();self.addCleanup(self.fx.doCleanups)
        self.enterContext(patch('app.domain.document_register.shipment_countries.reference',return_value=REF))
        with self.fx.engine.begin() as db:
            db.execute(text('''CREATE TABLE declaration_parties(id VARCHAR(36) PRIMARY KEY,client_id INTEGER NOT NULL,
                name VARCHAR(200),eori VARCHAR(35),country VARCHAR(2),city VARCHAR(100),street VARCHAR(200),postcode VARCHAR(35),
                role VARCHAR(20),active INTEGER,version INTEGER,updated_at TIMESTAMP,updated_by INTEGER,
                registry_kind VARCHAR(32),organization_id VARCHAR(36),details_json TEXT)'''))
    def add(self,**changes):
        row={'id':str(uuid4()),'client_id':1,'name':'PE "TILLA KAMAZ"','eori':'PL123456789','country':'UZ',
            'city':'Tashkent','street':'Street 1','postcode':'100000','active':1,'version':1,'registry_kind':'foreign','details_json':'{}',**changes}
        with self.fx.engine.begin() as db:
            db.execute(text('INSERT INTO declaration_parties('+','.join(row)+') VALUES('+','.join(':'+k for k in row)+')'),row)
        return row
    def lookup(self,o=None,client=1):
        with self.fx.sessions() as db:
            if self.fx.engine.dialect.name=='postgresql':db.execute(text('SET TRANSACTION READ ONLY'))
            result=carrier.lookup_carrier(db,client,o or observation())
            self.assertEqual(db.execute(text('SELECT 1')).scalar_one(),1)
            db.rollback();return result
    def test_exact_name_and_official_country_match_has_current_versioned_proof(self):
        self.add();r=self.lookup();self.assertEqual(r['state'],'matched')
        p=r['proposal'];self.assertEqual(p['identification_number'],'PL123456789');self.assertEqual(p['party_snapshot']['version'],1)
        self.assertEqual(p['corroboration'],['country']);self.assertEqual(p['country_reference']['sha256'],REF['sha256'])
        self.assertEqual(p['target'],'GoodsShipment.Consignment.Carrier');self.assertFalse(r['can_apply'] or r['can_send'])
        self.assertIsNone(r['question_draft'])
    def test_tenant_inactive_and_noncompany_records_are_not_candidates(self):
        self.add(client_id=2);self.add(active=0);self.add(registry_kind='representative');self.add(registry_kind='unclassified')
        r=self.lookup();self.assertEqual(r['state'],'not_found');self.assertEqual(r['question_draft']['status'],'prepared_not_sent')
        self.assertEqual(self.lookup(client=2)['state'],'matched')
    def test_no_fuzzy_or_name_only_fallback_and_ambiguous_eori_not_selected(self):
        self.add();self.assertEqual(self.lookup(observation(country_name=None))['state'],'needs_details')
        self.assertEqual(self.lookup(observation(name='TILLA KAMAZ'))['state'],'not_found')
        self.add(eori='DE98765');self.assertEqual(self.lookup()['state'],'ambiguous')
    def test_changed_version_address_and_duplicate_change_fingerprint(self):
        row=self.add();first=self.lookup()
        with self.fx.engine.begin() as db:db.execute(text('UPDATE declaration_parties SET version=2,street=:s WHERE id=:id'),{'id':row['id'],'s':'Changed 2'})
        changed=self.lookup();self.assertNotEqual(first['proposal']['proposal_sha256'],changed['proposal']['proposal_sha256'])
        self.assertNotEqual(first['registry_fingerprint'],changed['registry_fingerprint'])
        self.add();self.assertEqual(self.lookup()['state'],'ambiguous')
    def test_invalid_or_missing_eori_never_derived_from_company_or_vat(self):
        for eori in ('','PL 123','pl123','LT999999999999999'):
            with self.fx.engine.begin() as db:db.execute(text('DELETE FROM declaration_parties'))
            self.add(eori=eori,details_json=json.dumps({'company_code':'123456789','vat_number':'PL123456789'}))
            r=self.lookup();self.assertEqual(r['state'],'eori_missing_or_invalid');self.assertIsNone(r['proposal'])
    def test_conflicting_country_identifiers_or_roles_stay_unresolved(self):
        self.add()
        self.assertEqual(self.lookup(observation(eori='DE98765'))['state'],'needs_details')
        self.assertEqual(self.lookup(observation(country_name='LITHUANIA'))['state'],'needs_details')
        self.assertEqual(self.lookup(observation(address='Another Street'))['state'],'matched')
        o=observation();other=deepcopy(o['observations'][0]);other['role']='cmr_box23_carrier';other['fields']['name']['value']='OTHER COMPANY';o['observations'].append(other)
        self.assertEqual(self.lookup(o)['state'],'source_conflict')
    def test_unavailable_table_or_country_reference_is_not_a_client_missing_data_claim(self):
        self.add()
        with patch('app.domain.document_register.shipment_countries.reference',return_value=None):
            r=self.lookup();self.assertEqual(r['state'],'registry_unavailable');self.assertIsNone(r['question_draft'])
        with self.fx.engine.begin() as db:db.execute(text('DROP TABLE declaration_parties'))
        r=self.lookup();self.assertEqual(r['state'],'registry_unavailable');self.assertIsNone(r['question_draft'])
    def test_wrong_role_forged_aggregate_weak_or_wrong_sha_sources_are_not_used(self):
        self.add()
        for change in ('role','aggregate','confidence','sha'):
            o=observation()
            if change=='role':o['observations'][0]['role']='consignor'
            elif change=='aggregate':o['fields']['name']['value']='FORGED'
            elif change=='confidence':
                o['fields']['name']['confidence']=50;o['observations'][0]['fields']['name']['confidence']=50
            else:o['fields']['name']['evidence']['source_sha256']='c'*64
            r=self.lookup(o);self.assertEqual(r['state'],'source_unavailable');self.assertIsNone(r['question_draft'])
    def test_malformed_observation_fails_closed_without_lookup_or_question(self):
        self.add()
        for key,value in [('source_sha256',None),('fields',None),('observations',[None])]:
            o=observation();o[key]=value
            self.assertEqual(self.lookup(o)['state'],'source_unavailable')
        o=observation();o['fields']['name']['evidence']=None
        self.assertEqual(self.lookup(o)['state'],'source_unavailable')

if __name__=='__main__':unittest.main()
