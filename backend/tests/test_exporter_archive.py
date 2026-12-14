"""Exporter archive save/confirm and final-output boundary: private PG13 only."""
from copy import deepcopy
from datetime import date, timedelta
from uuid import uuid4
import json
import threading
import unittest
from unittest.mock import patch

from fastapi import FastAPI,HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import text
from starlette.requests import Request
from app.api.v1.endpoints import reference_data as api
from app.core.deps import get_db,get_current_user
from app.models import User
from app.services import exporter_archive as gate
import test_customs_locations as fixtures


def tree(eori='LTTEST123',**changes):
    fields={'name':'Synthetic Exporter','eori':eori,'country':'LT','city':'Vilnius','street':'Test 1','postcode':'12345'}|changes
    leaf=lambda tag,value:{'tag':tag,'text':value,'children':[]}
    return {'tag':'Declaration','text':'','children':[{'tag':'Exporter','text':'','children':[
        leaf('name',fields['name']),leaf('identificationNumber',fields['eori']),
        {'tag':'Address','text':'','children':[leaf(tag,fields[k]) for tag,k in [('country','country'),('city','city'),('streetAndNumber','street'),('postcode','postcode')]]}]},
        {'tag':'GoodsShipment','children':[{'tag':'GoodsItem','children':[{'tag':'SupportingDocument','children':[
            leaf('sequenceNumber','1'),leaf('referenceNumber','MT-PRIVATE-TEST'),leaf('type','9L32')]}]}]}]}


class ExporterArchiveTests(unittest.TestCase):
    def setUp(self):
        self.base=fixtures.LocationsTests();self.base.setUp();self.addCleanup(self.base.doCleanups)
        self.fx=self.base.fx;self.ident=str(uuid4())
        with self.fx.engine.begin() as conn:
            conn.execute(text('''CREATE TABLE declaration_parties(id VARCHAR(36) PRIMARY KEY,client_id INTEGER NOT NULL,
                name VARCHAR(200),eori VARCHAR(35),country VARCHAR(2),city VARCHAR(100),street VARCHAR(200),postcode VARCHAR(35),
                role VARCHAR(20),active INTEGER,version INTEGER,updated_at TIMESTAMP,updated_by INTEGER,
                registry_kind VARCHAR(32) DEFAULT 'lt',organization_id VARCHAR(36),details_json TEXT DEFAULT '{}')'''))
            conn.execute(text('''INSERT INTO declaration_parties(id,client_id,name,eori,country,city,street,postcode,role,active,version)
                VALUES(:id,1,'Synthetic Exporter','LTTEST123','LT','Vilnius','Test 1','12345','sender',1,1)'''),{'id':self.ident})

    def state(self):
        with self.fx.sessions() as db:return gate.response(db,1,1,self.ident)

    def payload(self,**updates):
        state=self.state()
        result={'request_id':str(uuid4()),'expected_revision':state['revision'],'expected_party_version':state['party']['version'],
            'party':{k:state['party'][k] for k in gate.PARTY_FIELDS},
            'contract':{'mt_number':'MT-PRIVATE-TEST','mt_date':'2026-01-01','valid_to':None},'reason':'Synthetic operator saved archive evidence'}
        result.update(updates);return result

    def write(self,operation,payload,client=1):
        with self.fx.sessions() as db:return gate.write(db,client,1,self.ident,operation,payload)

    def save(self,**changes):return self.write('save',self.payload(**changes))

    def confirmation(self):
        s=self.state()
        return {'request_id':str(uuid4()),'expected_revision':s['revision'],'expected_party_version':s['party']['version'],
            'expected_party_sha256':s['party_sha256'],'expected_contract_sha256':s['contract_sha256'],
            'reviewed':True,'reason':'Synthetic operator explicitly confirmed saved contract'}

    def approved(self):
        self.save();return self.write('confirm',self.confirmation())

    def check(self,value=None):
        with self.fx.sessions() as db:return gate.check(db,1,value or tree(),actor=1)

    def snapshot(self):
        with self.fx.sessions() as db:
            return (db.execute(text('select count(*) from audit_log')).scalar_one(),
                [(r[0],deepcopy(r[1])) for r in db.execute(text('select key,value_json from system_settings order by key'))],
                [dict(r) for r in db.execute(text('select * from declaration_parties order by id')).mappings()])

    def test_get_never_seeds_or_auto_confirms_existing_party(self):
        before=self.snapshot();s=self.state()
        self.assertEqual(s['revision'],0);self.assertIsNone(s['saved']);self.assertFalse(s['confirmed'])
        self.assertIn('mt_not_saved',s['blockers']);self.assertEqual(before,self.snapshot())

    def test_save_then_explicit_confirmation_and_exact_replay(self):
        body=self.payload();saved=self.write('save',body)
        self.assertFalse(saved['confirmed']);self.assertEqual(saved['data_blockers'],[])
        state=self.snapshot();replay=self.write('save',body)
        self.assertTrue(replay['replayed']);self.assertEqual(replay['operation_receipt'],saved['operation_receipt']);self.assertEqual(state,self.snapshot())
        confirmation=self.confirmation();confirmed=self.write('confirm',confirmation)
        self.assertTrue(confirmed['confirmed']);self.assertEqual(confirmed['revision'],2)
        state=self.snapshot();replay=self.write('confirm',confirmation)
        self.assertTrue(replay['confirmed']);self.assertEqual(state,self.snapshot())
        self.assertTrue(self.check()['ready'])

    def test_empty_mt_is_saved_as_draft_but_cannot_confirm_or_form(self):
        self.save(contract={'mt_number':'','mt_date':'','valid_to':None})
        before=self.snapshot()
        with self.assertRaises(HTTPException):self.write('confirm',self.confirmation())
        self.assertEqual(before,self.snapshot());self.assertFalse(self.check()['ready'])

    def test_mt_date_validity_optional_end_and_future_dates(self):
        tomorrow=(date.today()+timedelta(days=5)).isoformat()
        self.save(contract={'mt_number':'TEST','mt_date':tomorrow,'valid_to':None})
        self.assertIn('mt_date_in_future',self.state()['data_blockers'])
        self.save(contract={'mt_number':'TEST','mt_date':'2020-01-01','valid_to':'2020-12-31'})
        self.assertIn('mt_expired',self.state()['data_blockers'])

    def test_party_edit_in_other_existing_endpoint_invalidates_confirmation(self):
        self.approved()
        with self.fx.engine.begin() as conn:conn.execute(text("UPDATE declaration_parties SET city='Other city',version=version+1 WHERE id=:id"),{'id':self.ident})
        s=self.state();self.assertFalse(s['confirmed']);self.assertIn('party_changed_since_save',s['blockers'])
        self.assertFalse(self.check()['ready'])

    def test_saved_mt_change_invalidates_confirmation_without_deleting_history(self):
        self.approved();self.save(contract={'mt_number':'MT-NEW','mt_date':'2026-02-02','valid_to':None})
        s=self.state();self.assertEqual(s['revision'],3);self.assertFalse(s['confirmed']);self.assertEqual(len(s['history']),3)

    def test_cas_and_changed_uuid_intent_rejected_without_write(self):
        body=self.payload();self.write('save',body);before=self.snapshot()
        for bad in [{**body,'reason':'Changed meaning'},self.payload(expected_revision=0),self.payload(expected_party_version=99)]:
            with self.assertRaises(HTTPException):self.write('save',bad)
            self.assertEqual(before,self.snapshot())

    def test_cross_client_entry_inaccessible_and_no_write(self):
        before=self.snapshot()
        with self.fx.sessions() as db:
            with self.assertRaises(HTTPException) as e:gate.response(db,2,1,self.ident)
            self.assertEqual(e.exception.status_code,404)
        with self.assertRaises(HTTPException):self.write('save',self.payload(),client=2)
        self.assertEqual(before,self.snapshot())

    def test_inactive_recipient_incomplete_and_oversize_not_confirmable(self):
        for updates in [{'active':False},{'role':'recipient'},{'eori':''},{'street':''}]:
            body=self.payload();body['party'].update(updates);self.write('save',body)
            self.assertTrue(self.state()['data_blockers'])
            with self.assertRaises(HTTPException):self.write('confirm',self.confirmation())

    def test_matching_eori_alone_does_not_hide_conflicting_original_exporter(self):
        self.approved()
        for changes in [{'name':'Other'},{'city':'Other'},{'country':'US'},{'street':'Elsewhere'},{'postcode':'00000'}]:
            state=self.check(tree(**changes));self.assertFalse(state['ready']);self.assertTrue(any('mismatch' in b for b in state['blockers']))
        duplicate=tree();duplicate['children'].append(deepcopy(duplicate['children'][0]));self.assertFalse(self.check(duplicate)['ready'])

    def test_duplicate_archive_eori_is_ambiguous_even_if_one_party_approved(self):
        self.approved()
        with self.fx.engine.begin() as conn:conn.execute(text("INSERT INTO declaration_parties(id,client_id,name,eori,country,city,street,postcode,role,active,version,updated_at,updated_by) SELECT :new_id,client_id,name,eori,country,city,street,postcode,role,active,version,updated_at,updated_by FROM declaration_parties WHERE id=:id"),{'id':self.ident,'new_id':str(uuid4())})
        self.assertEqual(self.check()['blockers'],['exporter_archive_ambiguous'])

    def test_legacy_or_missing_exporter_fails_closed_without_lookup_guess(self):
        self.approved()
        for value in [{'exporter':{'eori':'LTTEST123'}},{'metadata':{}},{'tag':'Declaration','children':[]},{'tag':'Declaration','children':[{'tag':'Exporter','children':[]}]}]:
            self.assertFalse(self.check(value)['ready'])

    def test_actual_require_boundary_refuses_incomplete_then_accepts_current_dataset(self):
        with self.fx.sessions() as db:
            with self.assertRaises(HTTPException):gate.require_exporter(db,1,{'metadata':{'declaration_template':tree()}})
        self.approved()
        with self.fx.sessions() as db:
            binding=gate.require_exporter(db,1,{'metadata':{'declaration_template':tree()}})
            self.assertEqual(binding['party_id'],self.ident);self.assertEqual(binding['contract_revision'],2)

    def test_readonly_require_retains_gate_without_mutation_locks(self):
        from sqlalchemy import event
        statements=[]
        def observe(connection,cursor,statement,parameters,context,executemany):
            if 'FOR UPDATE' in statement.upper():statements.append(statement)
        with self.fx.sessions() as db:
            with self.assertRaises(HTTPException):gate.require_exporter(db,1,tree(),for_update=False)
        self.approved()
        event.listen(self.fx.engine,'before_cursor_execute',observe)
        try:
            with self.fx.sessions() as db:
                self.assertEqual(gate.require_exporter(db,1,tree(),for_update=False)['party_id'],self.ident)
        finally:event.remove(self.fx.engine,'before_cursor_execute',observe)
        self.assertEqual(statements,[])

    def test_save_and_confirm_audit_failure_roll_back_business_changes(self):
        before=self.snapshot()
        with patch.object(gate,'log_event_system',side_effect=RuntimeError('synthetic audit insert failure')):
            with self.assertRaises(RuntimeError):self.save()
        self.assertEqual(before,self.snapshot())
        self.save();before=self.snapshot()
        with patch.object(gate,'log_event_system',side_effect=RuntimeError('synthetic audit insert failure')):
            with self.assertRaises(RuntimeError):self.write('confirm',self.confirmation())
        self.assertEqual(before,self.snapshot())

    def test_http_origin_roles_and_no_store_contract(self):
        app=FastAPI();app.include_router(api.router,prefix='/api')
        def database():
            with self.fx.sessions() as db:yield db
        app.dependency_overrides[get_db]=database
        with self.fx.sessions() as db:
            actor=db.get(User,1);_=actor.role;db.expunge(actor)
        app.dependency_overrides[get_current_user]=lambda:actor
        path='/api/reference-data/parties/'+self.ident+'/exporter_contract'
        with TestClient(app) as client:
            r=client.get(path);self.assertEqual(r.status_code,200);self.assertEqual(r.headers['cache-control'],'no-store')
            body=self.payload();r=client.post(path+'/save',json=body);self.assertEqual(r.status_code,403)
            r=client.post(path+'/save',json=body,headers={'Origin':'http://testserver','X-Exporter-Archive-Action':'save'})
            self.assertEqual(r.status_code,200,r.text)
            r=client.post('/api/reference-data/exporter/check',json={'declaration':tree()});self.assertFalse(r.json()['ready'])
        app.dependency_overrides[get_current_user]=lambda:(_ for _ in ()).throw(HTTPException(401,'unauthenticated'))
        with TestClient(app) as client:
            r=client.get(path);self.assertEqual(r.status_code,401);self.assertEqual(r.headers['cache-control'],'no-store')

    def test_false_review_unknown_fields_and_untrusted_dates_rejected(self):
        self.save()
        for body in [{**self.confirmation(),'reviewed':False},{**self.confirmation(),'ignored':True}]:
            with self.assertRaises(ValidationError):self.write('confirm',body)
        body=self.payload();body['contract']['mt_date']='not a date'
        with self.assertRaises(ValidationError):self.write('save',body)

    def test_history_byte_limit_rolls_back_party_change_before_any_commit(self):
        before=self.snapshot();body=self.payload();body['party']['city']='Operator edit before rejected history append'
        with patch.object(gate,'MAX_HISTORY_BYTES',100):
            with self.assertRaises(HTTPException) as e:self.write('save',body)
            self.assertEqual(e.exception.detail,'exporter_archive_history_limit')
        self.assertEqual(before,self.snapshot())

    def extend_linux_party(self,details=None):
        with self.fx.engine.begin() as conn:
            conn.execute(text("UPDATE declaration_parties SET registry_kind='lt',details_json=:details WHERE id=:id"),
                {'id':self.ident,'details':json.dumps(details or {'name2':'Second line','phone':'synthetic-test-only'})})

    def test_linux_extended_name_and_identity_only_snapshot_preserved(self):
        self.extend_linux_party();self.approved();p=self.state()['party']
        self.assertEqual(p['name2'],'Second line');self.assertNotIn('details',p)
        self.assertNotIn('synthetic-test-only',json.dumps(p))
        self.assertTrue(self.check(tree(name='Synthetic Exporter Second line'))['ready'])
        current=tree(name='',country='',city='',street='',postcode='')
        snapshot={k:p[k] for k in ('id','version','registry_kind','name','eori','country','city','street','postcode')}
        snapshot['details']={'name2':'Second line'}
        current['children'][0]['registry_snapshot']=snapshot
        self.assertTrue(self.check(current)['ready'])
        stale=deepcopy(current);stale['children'][0]['registry_snapshot']['version']=99
        self.assertIn('exporter_archive_snapshot_stale',self.check(stale)['blockers'])
        changed=deepcopy(current);changed['children'][0]['registry_snapshot']['details']['name2']='Other'
        self.assertIn('exporter_archive_snapshot_mismatch',self.check(changed)['blockers'])

    def test_long_archive_name_can_be_confirmed_but_not_emitted_past_xml_limits(self):
        long_name='X'*90
        body=self.payload();body['party']['name']=long_name;self.write('save',body)
        self.write('confirm',self.confirmation())
        self.assertTrue(self.state()['confirmed'])
        self.assertIn('party_ex_field_length',self.check(tree(name=long_name))['blockers'])
        self.assertTrue(self.check(tree(name='',country='',city='',street='',postcode=''))['ready'])

    def test_linux_metadata_change_invalidates_confirmation_without_copying_private_details(self):
        self.extend_linux_party();self.approved()
        with self.fx.engine.begin() as conn:
            conn.execute(text('UPDATE declaration_parties SET details_json=:details WHERE id=:id'),
                {'id':self.ident,'details':json.dumps({'name2':'Second line','phone':'changed-synthetic-phone'})})
        self.assertIn('party_changed_since_save',self.state()['blockers'])
        self.assertNotIn('changed-synthetic-phone',json.dumps(self.state()))

    def test_linux_registry_kind_country_change_is_not_implicitly_promoted(self):
        self.extend_linux_party();before=self.snapshot();body=self.payload();body['party']['country']='US'
        with self.assertRaises(HTTPException) as e:self.write('save',body)
        self.assertEqual(e.exception.detail['reason'],'exporter_archive_registry_kind_conflict')
        self.assertEqual(before,self.snapshot())

    def test_pg_gate_holds_archive_identity_against_concurrent_operator_update(self):
        if self.fx.engine.dialect.name!='postgresql':self.skipTest('authoritative private PG13 lock acceptance')
        self.approved();started=threading.Event();finished=threading.Event();errors=[]
        def edit():
            try:
                with self.fx.sessions() as other:
                    actor=other.get(User,1);_=actor.role
                    state=self.state()
                    payload=api.PartyIn(**{k:state['party'][k] for k in gate.PARTY_FIELDS},version=state['party']['version'])
                    payload.city='New operator city'
                    started.set()
                    api.update_party(self.ident,payload,Request({'type':'http','headers':[],'client':('127.0.0.1',1)}),other,actor)
            except Exception as exc:errors.append(exc)
            finally:finished.set()
        with self.fx.sessions() as db:
            gate.require_exporter(db,1,tree())
            thread=threading.Thread(target=edit,daemon=True);thread.start()
            try:
                self.assertTrue(started.wait(5));self.assertFalse(finished.wait(.2),'operator update must wait behind gate transaction')
            finally:db.commit()
            self.assertTrue(finished.wait(10));thread.join(1)
        self.assertEqual(errors,[]);self.assertFalse(self.check()['ready'])
