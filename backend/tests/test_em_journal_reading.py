"""Real cookie/session ASGI; personal markers never mutate business state."""
import asyncio,json
from unittest.mock import patch
import httpx
from sqlalchemy import text
from app.models.audit_log import AuditLog
from app.services import em_journal_reading as reading
import test_em_journal as journal_tests

class ReadingTests(journal_tests.JournalTests):
    def setUp(self):
        super().setUp();AuditLog.__table__.create(self.engine,checkfirst=True)
    def put(self,uid=1,rid=10,sid=42,mid=52,**extra):
        msg=self.get(f'/{rid}/submissions/{sid}/messages/{mid}',uid) if uid in (1,2) and mid==52 and sid==42 and rid==10 else None
        body=dict(expected_client_id=2 if uid==4 else 1,expected_actor_user_id=uid,
            expected_revision=0,expected_sha256=msg.json()['sha256'] if msg and msg.status_code==200 else 'a'*64,is_read=True)
        body.update(extra)
        async def request():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app,raise_app_exceptions=False),base_url='http://synthetic.invalid') as c:
                return await c.put(f'/api/v1/admin/em_journal/{rid}/submissions/{sid}/messages/{mid}/reading',json=body,cookies={'assessor_session':f'SYN-COOKIE-{uid}'})
        return asyncio.run(request())
    def state(self,uid=1):return self.get('/10/submissions',uid).json()['items'][0]['messages'][0]['reading']
    def business(self):
        with self.factory() as db:return {t:[tuple(r) for r in db.execute(text('SELECT * FROM '+t))] for t in ('records','record_submissions','order_submissions','order_submission_messages','order_submission_attempts')}
    def test_read_unread_persists_per_employee_without_customs_changes(self):
        before=self.business();self.assertEqual(self.state(),dict(is_read=False,revision=0))
        self.get('/10/submissions/42/messages/52');self.assertEqual(self.state()['revision'],0)
        result=self.put();self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(self.state(),dict(is_read=True,revision=1));self.assertFalse(self.state(2)['is_read'])
        self.assertEqual(self.put(uid=2).status_code,200)
        self.assertEqual(self.put(expected_revision=1,is_read=False).status_code,200)
        self.assertFalse(self.state()['is_read']);self.assertTrue(self.state(2)['is_read'])
        self.assertEqual(before,self.business())
        latest=self.get().json()['items'][0]['response'];self.assertEqual(latest['reading'],dict(is_read=False,revision=2))
        with self.factory() as db:self.assertEqual(db.execute(text("SELECT count(*) FROM audit_log WHERE event_type='em_journal.message.reading.updated'")).scalar(),3)
    def test_concurrent_revision_and_message_sha_fail_closed(self):
        self.assertEqual(self.put().status_code,200)
        self.assertEqual(self.put(is_read=False).status_code,409)
        self.assertEqual(self.put(expected_revision=1,expected_sha256='b'*64).status_code,409)
        self.assertTrue(self.state()['is_read'])
    def test_scope_roles_and_strict_shape(self):
        for kw,code in [(dict(uid=4),404),(dict(rid=11),404),(dict(sid=40),404),(dict(mid=51),404),(dict(uid=3),403),(dict(uid=5),401),
                        (dict(expected_actor_user_id=2),403),(dict(expected_client_id=2),403),(dict(is_read='true'),422),(dict(is_read=1),422),(dict(expected_revision=True),422),(dict(expected_sha256='bad'),422),(dict(customs_status='accepted'),422)]:
            r=self.put(**kw);self.assertEqual(r.status_code,code,(kw,r.text))
        self.assertEqual(self.state()['revision'],0)
    def test_audit_failure_rolls_back_marker(self):
        with patch.object(reading,'log_event',side_effect=RuntimeError('synthetic audit failure')):self.assertEqual(self.put().status_code,500)
        self.assertEqual(self.state()['revision'],0)
    def test_new_session_keeps_marker_and_changed_content_does_not_inherit_read(self):
        from datetime import datetime,timedelta
        self.assertEqual(self.put().status_code,200)
        with self.factory() as db:
            db.add(journal_tests.CookieSession(user_id=1,token_hash=journal_tests.hash_token('SYN-READ-NEW-LOGIN'),created_at=datetime.utcnow(),expires_at=datetime.utcnow()+timedelta(hours=1)));db.commit()
        async def read():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url='http://synthetic.invalid',cookies={'assessor_session':'SYN-READ-NEW-LOGIN'}) as c:
                return await c.get('/api/v1/admin/em_journal/10/submissions')
        self.assertTrue(asyncio.run(read()).json()['items'][0]['messages'][0]['reading']['is_read'])
        with self.engine.begin() as c:c.execute(text("UPDATE order_submission_messages SET payload_sha256=:sha WHERE id=52"),dict(sha='b'*64))
        self.assertEqual(self.state(),dict(is_read=False,revision=1))

    def test_reading_filter_uses_actor_and_latest_bound_inbound_not_older_history(self):
        self.assertEqual(self.get('?reading=all').json()['total'],2)
        self.assertEqual([r['id'] for r in self.get('?reading=unread').json()['items']],[10])
        self.assertEqual(self.get('?reading=read').json()['total'],0)
        # An older message cannot make the latest displayed response read.
        with self.engine.begin() as c:
            c.execute(text('INSERT INTO em_journal_message_reading VALUES(1,1,50,:sha,true,1,CURRENT_TIMESTAMP)'),dict(sha=journal_tests.hashlib.sha256(self.payload).hexdigest()))
        self.assertEqual(self.get('?reading=read').json()['total'],0)
        self.assertEqual(self.put().status_code,200)
        for mode,total in [('all',2),('read',1),('unread',0)]:
            response=self.get('?reading='+mode).json();self.assertEqual(response['total'],total);self.assertEqual(response['reading'],mode)
        self.assertEqual(self.get('?reading=read',2).json()['total'],0)
        self.assertEqual(self.get('?reading=unread',2).json()['total'],1)
        self.assertEqual([r['id'] for r in self.get('?reading=unread',4).json()['items']],[11])
        self.assertEqual(self.put(expected_revision=1,is_read=False).status_code,200)
        self.assertEqual(self.get('?reading=unread').json()['total'],1)

    def test_reading_filter_precedes_count_limit_offset_and_combines_with_existing_filters(self):
        with self.engine.begin() as c:c.execute(text('INSERT INTO record_submissions VALUES(23,13,33,1)'))
        with self.factory() as db:
            db.add(journal_tests.OrderSubmission(id=43,order_id=None,record_submission_id=23,transport='direct_emvartai',status='failed',sha256='a'*64,retry_count=0,max_retries=0,created_at=journal_tests.datetime(2026,10,21,11)));db.commit()
        self.write_message(54,43,b'<NACK/>','NACK','2026-10-21T11:01:00')
        with self.engine.begin() as c:c.execute(text('INSERT INTO em_journal_message_reading VALUES(1,1,54,:sha,true,1,CURRENT_TIMESTAMP)'),dict(sha=journal_tests.hashlib.sha256(b'<NACK/>').hexdigest()))
        # First unfiltered row would be #13; unread filter must still find #10.
        value=self.get('?reading=unread&limit=1&sort=lrn&direction=asc').json()
        self.assertEqual(value['total'],1);self.assertEqual(value['items'][0]['id'],10)
        value=self.get('?reading=unread&limit=1&offset=1').json();self.assertEqual(value['total'],1);self.assertEqual(value['items'],[])
        self.assertEqual(self.get('?reading=read&q=SYN-%25_&status=draft&date_from=2026-10-21&date_to=2026-10-21').json()['total'],1)
        self.assertEqual(self.get('?reading=read&q=missing').json()['total'],0)

    def test_reading_filter_changed_sha_invalid_values_and_read_only(self):
        self.assertEqual(self.put().status_code,200)
        with self.engine.begin() as c:c.execute(text("UPDATE order_submission_messages SET payload_sha256=:sha WHERE id=52"),dict(sha='b'*64))
        before=self.business();self.statements=[]
        self.assertEqual(self.get('?reading=read').json()['total'],0)
        self.assertEqual(self.get('?reading=unread').json()['total'],1)
        for value in ('READ','false','unknown'):
            self.assertEqual(self.get('?reading='+value).status_code,422)
        self.assertEqual(before,self.business())
        self.assertTrue(all(s.lstrip().upper().startswith(('SELECT','PRAGMA')) for s in self.statements))

    def test_last_record_window_keeps_order_and_count_across_pages(self):
        first=self.get('?sort=lrn&direction=asc&limit=1').json()
        last=self.get('?sort=lrn&direction=asc&limit=1&record_window=last').json()
        self.assertEqual([r['id'] for r in first['items']],[13]);self.assertEqual([r['id'] for r in last['items']],[10])
        self.assertEqual(last['total'],2);self.assertEqual(last['record_window'],'last')
        next_page=self.get('?sort=lrn&direction=asc&limit=1&record_window=last&offset=1').json()
        self.assertEqual([r['id'] for r in next_page['items']],[13])
        self.assertEqual(self.get('?record_window=last&offset=2').json()['items'],[])
        self.assertEqual(self.get('?record_window=bad').status_code,422)
