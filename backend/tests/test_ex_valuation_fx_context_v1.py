"""Approved provisional FX context. Offline reference + direct endpoint SQLite.

The form inspector is stubbed: these tests prove metadata/SQL contracts, not
XSD/business validation, HTTP middleware, PostgreSQL or deployment.
"""
import copy
from datetime import date
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import text

from test_customs_forms import TestCustomsForms
from test_customs_fx import SOURCE, EXPECTED, NOW, _LockSession
from test_records_api import _request, _User, _Role
from app.api.v1.endpoints.record_templates import (
    ArchiveCopyIn, CustomsFormIn, CustomsFormEdit, check_customs_form,
    copy_archive_template, edit_customs_form, get_template_draft,
    save_customs_form, start_record_form, template_history,
)
from app.services.customs_forms import blank, profile
from app.services.customs_fx import INDEX_URL, index_months, lookup_rate, refresh_reference
from app.services.ex_editor_metadata import FX_CONTEXT_KEY as KEY, reconcile_ex_metadata

TRACE=[]
digest=lambda value:hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()

def selection(day='2026-10-01',basis='expected_goods_presentation',currency='AFN'):
    return dict(state='provisional',lookup_date=day,date_basis=basis,currency=currency)

def declaration():
    tree=blank(profile('ex-ie515-3.10')['tree'])
    next(n for n in tree['children'] if n['tag']=='invoiceCurrency')['text']='AFN'
    next(n for n in tree['children'] if n['tag']=='exchangeRate')['text']='1.23456'
    return tree

class TestFx281(TestCustomsForms):
    def setUp(self):
        super().setUp()
        root=os.environ.get('FX281_TEST_ROOT')
        self.temp=TemporaryDirectory(dir=root)
        self.addCleanup(self.temp.cleanup)
        self.store=Path(self.temp.name)
        raw={name:(SOURCE/name).read_bytes() for name in EXPECTED}
        assert all(hashlib.sha256(raw[n]).hexdigest()==h for n,h in EXPECTED.items())
        links=index_months(raw['index.html'])
        def fetch(url):
            if url==INDEX_URL:return raw['index.html']
            return raw[next(month+'.html' for month,path in links.items() if path==url)]
        result=refresh_reference(store=self.store,now=NOW,fetch=fetch,open_session=_LockSession,audit=lambda *args:None)
        assert result['ok']
        self.reference_identity=dict(version=result['version'],sources=EXPECTED,
            sqliteSha256=hashlib.sha256(next((self.store/'versions').glob('*.sqlite')).read_bytes()).hexdigest())
        self.calls=[]
        def lookup(currency,on):
            value=lookup_rate(currency,on=on,store=self.store,now=NOW)
            self.calls.append(copy.deepcopy(value));return value
        p=patch('app.services.ex_editor_metadata._lookup_fx',side_effect=lookup);p.start();self.addCleanup(p.stop)
        p=patch('app.services.customs_forms.inspect',return_value={'issues':[]});p.start();self.addCleanup(p.stop)
        self.tree=declaration();self.before=copy.deepcopy(self.tree)

    def context(self,value=None,**kwargs):
        return reconcile_ex_metadata(self.tree,valuation_fx_context=selection() if value is None else value,**kwargs)[KEY]

    def witness(self,case,**values):
        self.assertEqual(self.tree,self.before)
        TRACE.append(dict(case=case,status='PASS_BOUNDED_LOCAL',reference=self.reference_identity,
            baselineTreeSha256=digest(self.before),afterTreeSha256=digest(self.tree),
            lookupCalls=self.calls,inspector='STUB_NOT_XSD_BUSINESS_PROOF',**values))

    def create(self,db,**fields):
        payload=CustomsFormIn(profile_id='ex-ie515-3.10',request_id=uuid4(),declaration=self.tree,**fields)
        result=save_customs_form(payload,_request(),db,self.admin)
        return result,get_template_draft(result['id'],db,self.admin),payload

    def test_fx281_01_legacy_absence_not_today_or_zero(self):
        self.assertEqual(reconcile_ex_metadata(self.tree),{})
        with self.SessionLocal() as db:
            _,draft,_=self.create(db)
            self.assertNotIn(KEY,draft)
        self.assertEqual(self.calls,[])
        self.witness(1,baseline='ABSENT',after='ABSENT',restored='ABSENT_NO_REFERENCE_CALL')

    def test_fx281_02_invalid_contexts_and_null_rejected(self):
        invalid=[None,{**selection(),'lookup_date':'2026-02-30'},
            {**selection(),'lookup_date':'20261001'},{**selection(),'state':'accepted'},
            {**selection(),'state':'final'},{**selection(),'quote':None},
            {**selection(),'date_basis':'actual_acceptance'}, {**selection(),'currency':'EUR'}]
        for value in invalid:
            with self.subTest(value=value):
                with self.assertRaises(HTTPException) as exc:reconcile_ex_metadata(self.tree,valuation_fx_context=value)
                self.assertEqual(exc.exception.status_code,422)
        with self.SessionLocal() as db:
            with self.assertRaises(HTTPException) as exc:self.create(db,**{KEY:None})
            self.assertEqual(exc.exception.status_code,422)
        self.assertEqual(self.calls,[])
        self.witness(2,rejected=len(invalid)+1,after='NO_WRITE',restored='BASE_UNCHANGED')

    def test_fx281_03_month_boundary_and_restore(self):
        before=self.context(selection('2026-09-30'))
        after=self.context({**selection(), 'quote':before['quote']})
        self.assertEqual(before['quote']['rate'],'75.58179')
        self.assertEqual(after['quote']['rate'],'75.50519')
        self.assertNotEqual(before['quote']['source']['sha256'],after['quote']['source']['sha256'])
        restored=self.context(before);self.assertEqual(restored,before)
        self.witness(3,before=before,changedCondition='lookup_date2026-09-30→2026-10-01',after=after,restored=restored)

    def test_fx281_04_preparation_is_not_acceptance(self):
        value=self.context(selection('2026-10-16','preparation_day'))
        self.assertEqual(value['state'],'provisional')
        self.assertEqual(value['date_basis'],'preparation_day')
        self.assertNotIn('acceptance_date',value)
        self.witness(4,after=value,restored='INPUT_TREE_UNCHANGED_NO_ACCEPTANCE_INFERRED')

    def test_fx281_05_client_quote_is_not_trusted(self):
        value={**selection(),'quote':{'rate':'9999999.1234567','source':{'sha256':'0'*64,'url':'https://evil.invalid/'}}}
        after=self.context(value)
        self.assertEqual(after['quote']['rate'],'75.50519')
        self.assertEqual(after['quote']['source']['sha256'],EXPECTED['2026-10.html'])
        self.assertEqual(value['quote']['rate'],'9999999.1234567')
        original=copy.deepcopy(self.calls[-1])
        malformed=[{**original,'rate':'0'},{**original,'checked_at':'not-a-date'},
                   {**original,'valid_from':'2026-02-30'},
                   {**original,'source':{'url':'https://evil.invalid/','sha256':'0'*64}}]
        for response in malformed:
            with patch('app.services.ex_editor_metadata._lookup_fx',return_value=response):
                self.assertNotIn('quote',self.context(value))
        exact={**original,'rate':'1234567890123.1234567'}
        with patch('app.services.ex_editor_metadata._lookup_fx',return_value=exact):
            self.assertEqual(self.context()['quote']['rate'],exact['rate'])
        self.witness(5,before=value,after=after,restored='CLIENT_INPUT_UNCHANGED_SERVER_SOURCE_USED',
            malformedReaderResponses=4,highPrecisionReaderResponseUnit='1234567890123.1234567_NOT_REAL_SOURCE_RATE')

    def test_fx281_06_stale_reference_date_only_and_restore(self):
        baseline=self.context();path=self.store/'daily-check.json';raw=path.read_bytes()
        check=json.loads(raw);check['day']='2026-10-15'
        try:
            path.write_text(json.dumps(check),encoding='utf8')
            after=self.context({**selection(),'quote':baseline['quote']})
            self.assertNotIn('quote',after)
            with self.SessionLocal() as db:
                _,draft,_=self.create(db,**{KEY:selection()})
                self.assertEqual(draft[KEY],selection())
        finally:path.write_bytes(raw)
        restored=self.context();self.assertEqual(restored,baseline)
        self.witness(6,before=baseline,changedCondition='dailycheckdateonly',after=after,restored=restored,
            dailyCheckRestoredSha256=hashlib.sha256(path.read_bytes()).hexdigest())

    def test_fx281_07_currency_invalidates_quote_preserves_raw(self):
        gid=str(uuid4());ids=[dict(goods_id=gid,path='Declaration/GoodsShipment[1]/GoodsItem[1]')]
        raw=[dict(goods_id=gid,invoice_amount_text='00100.2300')]
        old=reconcile_ex_metadata(self.tree,ids,raw,valuation_fx_context=selection())
        changed=copy.deepcopy(self.tree);next(n for n in changed['children'] if n['tag']=='invoiceCurrency')['text']='EUR'
        after=reconcile_ex_metadata(changed,old_meta=old,old_tree=self.tree)
        self.assertEqual(after[KEY]['currency'],'EUR');self.assertNotIn('quote',after[KEY])
        self.assertEqual(after['mif_item_invoice_v1'],raw)
        refreshed=reconcile_ex_metadata(changed,old_meta=after,old_tree=changed,valuation_fx_context=selection(currency='EUR'))
        self.assertEqual(refreshed[KEY]['quote']['source']['rule'],'EUR=1 identity')
        missing=copy.deepcopy(changed);missing['children']=[n for n in missing['children'] if n['tag']!='invoiceCurrency']
        self.assertNotIn(KEY,reconcile_ex_metadata(missing,old_meta=refreshed,old_tree=changed))
        restored=reconcile_ex_metadata(self.tree,old_meta=after,old_tree=changed,valuation_fx_context=selection())
        self.assertEqual(restored,old)
        with self.SessionLocal() as db:
            record,first,_=self.create(db,goods_identity_v1=ids,mif_item_invoice_v1=raw,**{KEY:selection()})
            updated=edit_customs_form(record['id'],CustomsFormEdit(base_dataset_id=first['dataset_id'],declaration=changed,reason='Currency changed only'),_request(),db,self.admin)
            self.assertNotIn('quote',updated[KEY]);self.assertEqual(updated['mif_item_invoice_v1'],raw)
            cleared=edit_customs_form(record['id'],CustomsFormEdit(base_dataset_id=updated['dataset_id'],declaration=missing,reason='Currency removed only'),_request(),db,self.admin)
            self.assertNotIn(KEY,cleared)
            reopened=edit_customs_form(record['id'],CustomsFormEdit(base_dataset_id=cleared['dataset_id'],declaration=self.tree,reason='Restore currency and select context',**{KEY:selection()}),_request(),db,self.admin)
            self.assertEqual(reopened[KEY],old[KEY]);self.assertEqual(reopened['mif_item_invoice_v1'],raw)
        self.witness(7,before=old,after=after,restored=restored)

    def test_fx281_08_copy_history_reopen_fresh_reference(self):
        with self.SessionLocal() as db:
            record,first,_=self.create(db,**{KEY:selection('2026-09-30')})
            updated=edit_customs_form(record['id'],CustomsFormEdit(base_dataset_id=first['dataset_id'],declaration=self.tree,reason='Pasirinkta kita preliminari data',**{KEY:selection()}),_request(),db,self.admin)
            self.assertEqual(updated[KEY]['lookup_date'],'2026-10-01')
            old=json.loads(db.execute(text('SELECT dataset_json FROM record_datasets WHERE id=:id'),{'id':first['dataset_id']}).scalar_one())
            self.assertEqual(old['metadata'][KEY],first[KEY])
            count=len(self.calls)
            copied=copy_archive_template(record['id'],ArchiveCopyIn(request_id=uuid4(),source_dataset_id=first['dataset_id']),_request(),db,self.admin)
            self.assertGreater(len(self.calls),count)
            reopened=get_template_draft(copied['id'],db,self.admin)
            self.assertEqual(reopened[KEY],first[KEY]);self.assertEqual(reopened[KEY]['state'],'provisional')
            history=template_history(record['id'],before_id=None,limit=20,db=db,current_user=self.admin)
            change=next(c for h in history['items'] for c in h['changes'] if c['field']=='Preliminari kurso data ir šaltinis')
            self.assertIsInstance(change['before'],str);self.assertIsInstance(change['after'],str)
            self.assertIn('2026-09-30',change['before']);self.assertIn('2026-10-01',change['after'])
            self.assertIn('75.50519',change['after']);self.assertIn(EXPECTED['2026-10.html'],change['after'])
        self.witness(8,before=first[KEY],after=updated[KEY],copy=reopened[KEY],restored='HISTORICAL_VERSION_EXACT')

    def test_fx281_09_no_xml_statistical_or_mif_mutation(self):
        gid=str(uuid4());ids=[dict(goods_id=gid,path='Declaration/GoodsShipment[1]/GoodsItem[1]')]
        invoice=[dict(goods_id=gid,invoice_amount_text='00100.2300')]
        costs=dict(shipment_path='Declaration/GoodsShipment[1]',mode='manual',lines=[dict(line_id=str(uuid4()),label='Synthetic transport',items=[dict(goods_id=gid,amount_text='0001.2300')])])
        with self.SessionLocal() as db:
            record,first,_=self.create(db,goods_identity_v1=ids,mif_item_invoice_v1=invoice,mif_non_insurance_costs_v1=costs)
            after=edit_customs_form(record['id'],CustomsFormEdit(base_dataset_id=first['dataset_id'],declaration=self.tree,reason='Tik preliminarus FX kontekstas',**{KEY:selection()}),_request(),db,self.admin)
            self.assertEqual(after['declaration'],first['declaration'])
            self.assertEqual(after['mif_item_invoice_v1'],invoice);self.assertEqual(after['mif_non_insurance_costs_v1'],costs)
        self.witness(9,beforeXml=digest(first['declaration']),afterXml=digest(after['declaration']),rawInvoice=invoice,rawCosts=costs,restored='ORIGINAL_VALUES_EXACT')

    def test_fx281_10_access_cas_idempotency_audit_and_start(self):
        with self.SessionLocal() as db:
            record,first,payload=self.create(db,**{KEY:selection()})
            path=self.store/'daily-check.json';raw=path.read_bytes();check=json.loads(raw);check['checked_at']='2026-10-16T10:01:00+00:00'
            try:
                path.write_text(json.dumps(check),encoding='utf8')
                replay=save_customs_form(payload,_request(),db,self.admin)
                self.assertTrue(replay['replayed']);self.assertEqual(replay['id'],record['id'])
                changed=payload.model_copy(update={KEY:selection('2026-09-30')})
                with self.assertRaises(HTTPException) as exc:save_customs_form(changed,_request(),db,self.admin)
                self.assertEqual(exc.exception.status_code,409)
            finally:path.write_bytes(raw)
            own_client=_User(2,1,_Role('client'));other_client=_User(3,2,_Role('client'))
            for user in (own_client,other_client):
                with self.assertRaises(HTTPException) as exc:save_customs_form(payload,_request(),db,user)
                self.assertEqual(exc.exception.status_code,403)
                with self.assertRaises(HTTPException) as exc:edit_customs_form(record['id'],CustomsFormEdit(base_dataset_id=first['dataset_id'],declaration=self.tree,reason='Forbidden edit',**{KEY:selection()}),_request(),db,user)
                self.assertEqual(exc.exception.status_code,403)
            self.assertEqual(get_template_draft(record['id'],db,own_client)[KEY],first[KEY])
            with self.assertRaises(HTTPException) as exc:get_template_draft(record['id'],db,other_client)
            self.assertEqual(exc.exception.status_code,404)
            edit=CustomsFormEdit(base_dataset_id=first['dataset_id'],declaration=self.tree,reason='Metadata date change',**{KEY:selection('2026-09-30')})
            second=edit_customs_form(record['id'],edit,_request(),db,self.admin)
            with self.assertRaises(HTTPException) as exc:edit_customs_form(record['id'],edit,_request(),db,self.admin)
            self.assertEqual(exc.exception.status_code,409)
            with self.assertRaises(HTTPException) as exc:check_customs_form(payload,self.admin)
            self.assertEqual(exc.exception.status_code,422)
            count=db.execute(text('SELECT count(*) FROM record_datasets')).scalar_one()
            with patch('app.api.v1.endpoints.record_templates.log_event',side_effect=RuntimeError('Synthetic audit failure')):
                with self.assertRaises(RuntimeError):edit_customs_form(record['id'],CustomsFormEdit(base_dataset_id=second['dataset_id'],declaration=self.tree,reason='Rollback metadata',**{KEY:selection()}),_request(),db,self.admin)
            db.rollback();self.assertEqual(db.execute(text('SELECT count(*) FROM record_datasets')).scalar_one(),count)
            start_id=self._insert_record(client_id=1,record_type='EX',status='draft')
            start=start_record_form(start_id,payload,_request(),db,self.admin)
            path.write_text(json.dumps(check),encoding='utf8')
            try:self.assertEqual(start_record_form(start_id,payload,_request(),db,self.admin)['dataset_id'],start['dataset_id'])
            finally:path.write_bytes(raw)
        self.witness(10,access='OWN_READ_ONLY/OTHER404/WRITE403',cas='409',replay='SAME_ID_AFTER_FRESHNESS_CHANGE',auditRollback='DATASET_COUNT_EXACT',startReplay='SAME_DATASET',restored='OWN_SQLITE_ONLY')
