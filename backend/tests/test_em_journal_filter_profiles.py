"""Real cookie/ASGI tests for private named filter collections."""
import asyncio,copy
from datetime import datetime,timedelta
from unittest.mock import patch
import httpx
from sqlalchemy import text
from fastapi import HTTPException
from app.models.audit_log import AuditLog
from app.services import em_journal_filter_profiles as p
import test_em_journal as base

FILTERS=dict(q='',status='',date_from='',date_to='',sort='last_message_at',direction='desc',reading='read')
ID='11111111-1111-4111-8111-111111111111'
class FilterProfileTests(base.JournalTests):
    def test_print_settings_private_persist_cas_and_legacy_unchanged(self):
        from app.services.em_journal_print_settings import PrintSettings
        self.assertEqual(self.put().status_code,200)
        before=self.profiles();entry=copy.deepcopy(before['profiles'][0])
        self.assertNotIn('print_settings',entry['settings'])
        entry['settings']['print_settings']=PrintSettings(paper='A3',margin_top=15,title='Darbuotojo').model_dump()
        response=self.put(expected_revision=1,profiles=[entry]);self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(self.profiles()['profiles'],[entry]);self.assertEqual(self.profiles(uid=2)['profiles'],[])
        self.assertEqual(self.put(expected_revision=1,profiles=[entry]).status_code,409)
        self.assertEqual(self.put(expected_revision=2,expected_actor_user_id=2,profiles=[entry]).status_code,403)
        for change in ({'paper':'A0'},{'margin_top':-1},{'header_size':25},{'lines':'true'},{'title':'a\nb'},{'page_numbers':1},{'repeat_headers':'true'}):
            invalid=copy.deepcopy(entry);invalid['settings']['print_settings'].update(change)
            self.assertEqual(self.put(expected_revision=2,profiles=[invalid]).status_code,422)
        self.assertEqual(self.profiles()['profiles'],[entry])
    def test_print_styles_require_cookie_and_strict_layout(self):
        from app.services.em_journal_print_settings import PrintSettings
        import json
        from urllib.parse import urlencode
        layout=PrintSettings(paper='A3',header_size=12,header_bold=True,margin_top=15)
        path='/print_styles?'+urlencode({'layout':layout.model_dump_json()})
        response=self.get(path)
        self.assertEqual(response.status_code,200,response.text)
        self.assertIn('text/css',response.headers['content-type'])
        self.assertIn('size:A3 landscape',response.text);self.assertIn('margin:15mm 10mm 10mm 10mm',response.text)
        self.assertIn('font-size:12pt;font-weight:bold',response.text);self.assertIn('border:0.5pt solid #444',response.text)
        self.assertEqual(self.get('/print_styles?'+urlencode({'layout':json.dumps({'paper':'invalid'})})).status_code,422)
        self.assertNotEqual(self.get(path,uid=3).status_code,200)
    def test_page_numbers_repeat_headers_legacy_and_private_persistence(self):
        from app.services.em_journal_print_settings import PrintSettings,print_styles
        legacy=PrintSettings(paper='A3').model_dump()
        self.assertNotIn('page_numbers',legacy);self.assertNotIn('repeat_headers',legacy)
        entry=dict(id=ID,name='A3',filters=copy.deepcopy(FILTERS),columns=None,settings=dict(show_count=True,unique_records=False,max_records=2,record_window='last',private=True,print_settings=legacy))
        self.assertEqual(self.put(profiles=[entry]).status_code,200)
        self.assertEqual(self.profiles()['profiles'][0]['settings']['print_settings'],legacy)
        updated=copy.deepcopy(entry);updated['settings']['print_settings'].update(page_numbers=True,repeat_headers=True)
        self.assertEqual(self.put(expected_revision=1,profiles=[updated]).status_code,200)
        self.assertEqual(self.profiles()['profiles'],[updated]);self.assertEqual(self.profiles(uid=2)['profiles'],[])
        css=print_styles(PrintSettings(**updated['settings']['print_settings']))
        self.assertIn('@bottom-center{content:counter(page) " / " counter(pages)',css);self.assertIn('thead{display:table-header-group',css)
        self.assertNotIn('@bottom-center',print_styles(PrintSettings(**legacy)))
        bad=copy.deepcopy(updated);bad['settings']['print_settings']['margin_bottom']=9
        self.assertEqual(self.put(expected_revision=2,profiles=[bad]).status_code,422)
        self.assertEqual(self.profiles()['profiles'],[updated])
    def test_legacy_profile_columns_carrier_extension_is_explicit_and_private(self):
        from app.services.em_journal_preferences import IDS
        cols=[dict(id=k,visible=True,width=120,wrap=False) for k in IDS]
        entry=dict(id=ID,name='Legacy',filters=copy.deepcopy(FILTERS),columns=cols)
        self.assertEqual(self.put(profiles=[entry]).status_code,200)
        with self.factory() as db:before=db.execute(text('SELECT filters_json FROM list_profiles')).scalar_one()
        doc=self.profiles();self.assertEqual(len(doc['profiles'][0]['columns']),13)
        with self.factory() as db:self.assertEqual(db.execute(text('SELECT filters_json FROM list_profiles')).scalar_one(),before)
        doc['profiles'][0]['columns'].append(dict(id='carrier',visible=True,width=140,wrap=False))
        result=self.put(expected_revision=1,profiles=doc['profiles']);self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(len(self.profiles()['profiles'][0]['columns']),14)
        self.assertEqual(self.put(expected_revision=1,profiles=doc['profiles']).status_code,409)
        self.assertEqual(self.profiles(uid=2)['profiles'],[])
    def setUp(self):
        super().setUp();AuditLog.__table__.create(self.engine,checkfirst=True)
        with self.engine.begin() as c:c.execute(text('CREATE TABLE list_profiles(id INTEGER PRIMARY KEY,client_id INTEGER NOT NULL,owner_user_id INTEGER,name TEXT NOT NULL,is_shared BOOLEAN NOT NULL DEFAULT false,filters_json TEXT NOT NULL,created_at TIMESTAMP,updated_at TIMESTAMP,UNIQUE(client_id,owner_user_id,name))'))
    def put(self,uid=1,**extra):
        body=dict(expected_revision=0,expected_client_id=2 if uid==4 else 1,expected_actor_user_id=uid,profiles=[dict(id=ID,name='Skaityti',filters=copy.deepcopy(FILTERS))],active_profile_id=ID);body.update(extra)
        async def request():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app,raise_app_exceptions=False),base_url='http://synthetic.invalid') as c:
                return await c.put('/api/v1/admin/em_journal/filter_profiles/me',json=body,cookies={'assessor_session':f'SYN-COOKIE-{uid}'})
        return asyncio.run(request())
    def profiles(self,uid=1):return self.get('/filter_profiles/me',uid).json()
    def test_profiles_are_private_and_preserve_business_and_columns(self):
        from app.services.em_journal_preferences import get_columns
        with self.factory() as db:before=[tuple(r) for r in db.execute(text('SELECT * FROM order_submissions'))]
        result=self.put();self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(self.profiles()['profiles'][0]['filters'],FILTERS)
        for uid in (2,4):self.assertEqual(self.profiles(uid)['profiles'],[])
        self.assertEqual(self.put(uid=2).status_code,200);self.assertEqual(self.profiles()['revision'],1)
        with self.factory() as db:
            self.assertEqual(before,[tuple(r) for r in db.execute(text('SELECT * FROM order_submissions'))])
            self.assertEqual(get_columns(db,1,1)['revision'],0)
            self.assertEqual(db.execute(text('SELECT count(*) FROM em_journal_message_reading')).scalar(),0)
    def test_cas_active_selection_and_new_session_persist(self):
        self.assertEqual(self.put().status_code,200)
        self.assertEqual(self.put(active_profile_id=None).status_code,409)
        self.assertEqual(self.put(expected_revision=1,active_profile_id=None).status_code,200)
        self.assertIsNone(self.profiles()['active_profile_id']);self.assertEqual(self.profiles()['revision'],2)
        with self.factory() as db:
            db.add(base.CookieSession(user_id=1,token_hash=base.hash_token('SYN-PROFILE-NEW-LOGIN'),created_at=datetime.utcnow(),expires_at=datetime.utcnow()+timedelta(hours=1)));db.commit()
        async def read():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url='http://synthetic.invalid',cookies={'assessor_session':'SYN-PROFILE-NEW-LOGIN'}) as c:return await c.get('/api/v1/admin/em_journal/filter_profiles/me')
        self.assertEqual(asyncio.run(read()).json(),self.profiles())
    def test_strict_filters_names_ids_limits_and_scope(self):
        original=dict(id=ID,name='Skaityti',filters=copy.deepcopy(FILTERS))
        for filters in [dict(FILTERS,reading='bad'),dict(FILTERS,sort='sql'),dict(FILTERS,date_from='2026-02-30'),dict(FILTERS,date_from='2026-10-24',date_to='2026-10-23'),dict(FILTERS,client_id=2),dict(FILTERS,q='a\nb')]:
            self.assertEqual(self.put(profiles=[dict(original,filters=filters)]).status_code,422)
        for profiles in [[original,original],[dict(original,name=' ')],[dict(original,id='bad')],[dict(original,name='a\nb')],[original]*21]:self.assertEqual(self.put(profiles=profiles).status_code,422)
        for extra,code in [(dict(expected_actor_user_id=2),403),(dict(expected_client_id=2),403),(dict(expected_revision=True),422),(dict(active_profile_id='missing'),422),(dict(is_shared=True),422),(dict(uid=3),403),(dict(uid=5),401)]:self.assertEqual(self.put(**extra).status_code,code)
        self.assertEqual(self.get('/filter_profiles/me',None).status_code,401)
        self.assertEqual(self.profiles()['revision'],0)
    def test_audit_failure_rolls_back_and_namespace_is_hidden_from_archive(self):
        with patch.object(p,'log_event',side_effect=RuntimeError('synthetic audit failure')):self.assertEqual(self.put().status_code,500)
        self.assertEqual(self.profiles()['revision'],0)
        self.assertEqual(self.put().status_code,200)
        from app.api.v1.endpoints import records
        from app.schemas.record import RecordProfileCreateIn
        from types import SimpleNamespace
        actor=SimpleNamespace(id=1,client_id=1,is_active=True,role=SimpleNamespace(name='admin'))
        with self.factory() as db:
            rid=db.execute(text('SELECT id FROM list_profiles')).scalar()
            self.assertEqual(records.list_record_profiles(db,actor),[])
            with self.assertRaises(HTTPException):records._ensure_profile_scope_or_404(db,profile_id=rid,current_user=actor)
            with self.assertRaises(HTTPException):records.create_record_profile(RecordProfileCreateIn(name=p.PROFILE_NAME),None,db,actor)

    def test_legacy_document_get_is_read_only_and_first_settings_write_uses_raw_json_cas(self):
        import json
        legacy=dict(format=p.FORMAT,revision=1,active_profile_id=ID,profiles=[dict(id=ID,name='Skaityti',filters=FILTERS)])
        with self.engine.begin() as c:c.execute(text('INSERT INTO list_profiles(client_id,owner_user_id,name,is_shared,filters_json) VALUES(1,1,:name,false,:value)'),dict(name=p.PROFILE_NAME,value=json.dumps(legacy)))
        loaded=self.profiles();self.assertEqual(loaded['profiles'][0]['settings']['max_records'],50);self.assertIsNone(loaded['profiles'][0]['columns'])
        with self.factory() as db:self.assertEqual(json.loads(db.execute(text('SELECT filters_json FROM list_profiles')).scalar()),legacy)
        values=loaded['profiles'];values[0]['settings'].update(max_records=2,record_window='last',show_count=False)
        from app.services.em_journal_preferences import IDS
        values[0]['columns']=[dict(id=key,visible=True,width=45,wrap=False) for key in IDS]
        result=self.put(expected_revision=1,profiles=values);self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(self.profiles()['profiles'][0]['settings']['record_window'],'last')
        self.assertEqual(self.profiles()['profiles'][0]['columns'][0]['width'],45)
        for change in (dict(max_records=0),dict(max_records=101),dict(private=False),dict(private=1),dict(show_count='false'),dict(record_window='sql')):
            invalid=copy.deepcopy(values);invalid[0]['settings'].update(change)
            self.assertEqual(self.put(expected_revision=2,profiles=invalid).status_code,422)
