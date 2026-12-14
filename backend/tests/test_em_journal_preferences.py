"""Session-scoped persistence, conflicts and atomic audit in private RAM SQLite."""
import asyncio,copy,json
from unittest.mock import patch
import httpx
from fastapi import HTTPException
from sqlalchemy import text
from app.models.audit_log import AuditLog
from app.services import em_journal_preferences as prefs
import test_em_journal as journal_tests

class PreferenceTests(journal_tests.JournalTests):
    def test_legacy_columns_read_only_and_explicit_carrier_upgrade_cas(self):
        legacy=self.put();self.assertEqual(legacy.status_code,200)
        with self.engine.begin() as c:
            raw=c.execute(text('SELECT filters_json FROM list_profiles')).scalar_one()
            c.execute(text('UPDATE list_profiles SET filters_json=:raw'),dict(raw=json.dumps(json.loads(raw),indent=2)))
        with self.factory() as db:before=db.execute(text('SELECT filters_json FROM list_profiles')).scalar_one()
        self.assertEqual(len(self.get('/preferences/me').json()['columns']),13)
        with self.factory() as db:self.assertEqual(db.execute(text('SELECT filters_json FROM list_profiles')).scalar_one(),before)
        extended=self.columns+[dict(id='carrier',visible=True,width=140,wrap=False)]
        result=self.put(columns=extended,revision=1);self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(len(result.json()['columns']),14);self.assertEqual(self.put(columns=extended,revision=1).status_code,409)
        self.assertEqual(self.put(columns=extended[:-2]+[extended[-1]],revision=2).status_code,422)
        self.assertEqual(self.put(columns=self.columns+[self.columns[0]],revision=2).status_code,422)
    def setUp(self):
        super().setUp()
        AuditLog.__table__.create(self.engine,checkfirst=True)
        with self.engine.begin() as c:
            c.execute(text('CREATE TABLE list_profiles(id INTEGER PRIMARY KEY,client_id INTEGER NOT NULL,owner_user_id INTEGER,name TEXT NOT NULL,is_shared BOOLEAN NOT NULL DEFAULT false,filters_json TEXT NOT NULL,created_at TIMESTAMP,updated_at TIMESTAMP,UNIQUE(client_id,owner_user_id,name))'))
        self.columns=[{'id':name,'visible':True,'width':120,'wrap':False} for name in prefs.IDS]
    def put(self,columns=None,revision=0,uid=1,**extra):
        body={'expected_revision':revision,'expected_client_id':2 if uid==4 else 1,'expected_actor_user_id':uid,'columns':columns or self.columns,**extra}
        async def request():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app,raise_app_exceptions=False),base_url='http://synthetic.invalid') as c:
                return await c.put('/api/v1/admin/em_journal/preferences/me',json=body,cookies={'assessor_session':f'SYN-COOKIE-{uid}'})
        return asyncio.run(request())
    def test_preferences_persist_and_are_private_to_each_actor_and_client(self):
        self.assertEqual(self.get('/preferences/me').json()['revision'],0)
        columns=copy.deepcopy(self.columns);columns[2]['visible']=False;columns[1]['width']=310;columns[0]['wrap']=True;columns.reverse()
        self.assertEqual(self.put(columns).status_code,200)
        self.assertEqual(self.get('/preferences/me').json()['columns'],columns)
        for uid in (2,4):self.assertEqual(self.get('/preferences/me',uid).json()['revision'],0)
        self.assertEqual(self.put(uid=2).status_code,200)
        self.assertEqual(self.get('/preferences/me').json()['columns'],columns)
        with self.factory() as db:self.assertEqual(db.execute(text("SELECT count(*) FROM audit_log WHERE event_type='em_journal.columns.updated'")).scalar(),2)
    def test_preferences_stale_revision_cannot_overwrite(self):
        self.assertEqual(self.put().status_code,200)
        stale=copy.deepcopy(self.columns);stale[1]['width']=600
        self.assertEqual(self.put(stale).status_code,409)
        self.assertEqual(self.get('/preferences/me').json()['revision'],1)
        self.assertEqual(self.put(stale,revision=1).status_code,200)
    def test_preferences_new_authenticated_session_keeps_same_user_layout(self):
        from datetime import datetime,timedelta
        self.assertEqual(self.put().status_code,200)
        with self.factory() as db:
            db.add(journal_tests.CookieSession(user_id=1,token_hash=journal_tests.hash_token('SYN-NEW-LOGIN'),created_at=datetime.utcnow(),expires_at=datetime.utcnow()+timedelta(hours=1)))
            db.commit()
        async def read():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url='http://synthetic.invalid',cookies={'assessor_session':'SYN-NEW-LOGIN'}) as c:
                return await c.get('/api/v1/admin/em_journal/preferences/me')
        response=asyncio.run(read())
        self.assertEqual(response.status_code,200);self.assertEqual(response.json()['columns'],self.columns)
    def test_preferences_strict_shape_and_session_binding(self):
        for change in (lambda c:c.pop(),lambda c:c[1].update(id=c[0]['id']),lambda c:c[0].update(width=True),lambda c:c[0].update(width=641),lambda c:c[0].update(wrap='false'),lambda c:[x.update(visible=False) for x in c]):
            columns=copy.deepcopy(self.columns);change(columns);self.assertEqual(self.put(columns).status_code,422)
        self.assertEqual(self.put(expected_actor_user_id=2).status_code,403)
        self.assertEqual(self.put(expected_client_id=2).status_code,403)
        self.assertEqual(self.put(owner_user_id=2).status_code,422)
        self.assertEqual(self.put(uid=3).status_code,403)
        self.assertEqual(self.put(uid=5).status_code,401)
        self.assertEqual(self.get('/preferences/me',None).status_code,401)
    def test_preferences_audit_failure_rolls_back_profile(self):
        with patch.object(prefs,'log_event',side_effect=RuntimeError('synthetic audit fault')):self.assertEqual(self.put().status_code,500)
        self.assertEqual(self.get('/preferences/me').json()['revision'],0)
        with self.factory() as db:self.assertEqual(db.execute(text('SELECT count(*) FROM list_profiles')).scalar(),0)
    def test_preferences_reserved_namespace_not_accessible_through_archive_profiles(self):
        from app.api.v1.endpoints import records
        from app.schemas.record import RecordProfileCreateIn,RecordProfileUpdateIn
        from types import SimpleNamespace
        self.assertEqual(self.put().status_code,200)
        actor=SimpleNamespace(id=1,client_id=1,is_active=True,role=SimpleNamespace(name='admin'))
        with self.factory() as db:
            rid=db.execute(text('SELECT id FROM list_profiles')).scalar()
            self.assertEqual(records.list_record_profiles(db,actor),[])
            with self.assertRaises(HTTPException) as blocked:records._ensure_profile_scope_or_404(db,profile_id=rid,current_user=actor)
            self.assertEqual(blocked.exception.status_code,404)
            with self.assertRaises(HTTPException):records.create_record_profile(RecordProfileCreateIn(name=prefs.PROFILE_NAME),None,db,actor)
