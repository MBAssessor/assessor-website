"""ASGI endpoints with real cookie/session lookup and actual isolated PG writes."""
from datetime import datetime, timedelta
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from daybreak_pg_fixture import pg_security_db, create_tables
from app.api.v1.endpoints import admin_clients, agent
from app.core import global_mb_policy
from app.core.deps import get_db
from app.core.security import hash_token, verify_password, get_password_hash
from app.models.client import Client
from app.models.role import Role
from app.models.user import User
from app.models.session import Session
from app.models.audit_log import AuditLog


@pytest.fixture
def cookie_api(pg_security_db, monkeypatch):
    engine, sessions = pg_security_db
    create_tables(engine, [Client, Role, User, Session, AuditLog])
    password_hash = get_password_hash('synthetic-login-password')
    with sessions() as db:
        db.add_all([Client(id=1, name='Organization'), Client(id=2, name='Other tenant')])
        db.add_all([Role(id=1, name='admin'), Role(id=2, name='manager'), Role(id=3, name='client')])
        db.flush()
        for uid, cid, role, active in [(1,1,1,True), (2,1,2,True), (3,1,1,True),
                                        (4,1,1,False), (5,2,3,True)]:
            db.add(User(id=uid, client_id=cid, role_id=role, email=f'user{uid}@example.com',
                        is_active=active, password_hash=password_hash))
        db.flush()
        for uid in range(1,6):
            db.add(Session(user_id=uid, token_hash=hash_token(f'synthetic-cookie-{uid}'),
                           created_at=datetime.utcnow(), expires_at=datetime.utcnow()+timedelta(hours=1)))
        db.commit()
    with engine.begin() as conn:
        conn.exec_driver_sql('''CREATE TABLE agent_devices (
            id INTEGER PRIMARY KEY, user_id INTEGER, client_id INTEGER, device_name TEXT,
            is_active BOOLEAN, last_seen_at TIMESTAMP, created_at TIMESTAMP);
            CREATE TABLE agent_jobs(id INTEGER PRIMARY KEY,client_id INTEGER,status TEXT,
                record_id INTEGER,submission_id INTEGER,dataset_id INTEGER,payload_json TEXT,payload_hash TEXT,
                result_summary_json TEXT,error_class TEXT,claimed_by_device_id INTEGER,
                claimed_at TIMESTAMP,completed_at TIMESTAMP,created_at TIMESTAMP,updated_at TIMESTAMP);
            CREATE TABLE records(id INTEGER PRIMARY KEY,client_id INTEGER,record_type TEXT);
            CREATE TABLE record_datasets(id INTEGER PRIMARY KEY,record_id INTEGER,dataset_json TEXT);
            CREATE TABLE record_submissions(id INTEGER PRIMARY KEY,record_id INTEGER,dataset_id INTEGER);
            INSERT INTO agent_devices VALUES (2,5,2,'foreign',TRUE,NULL,CURRENT_TIMESTAMP);
            INSERT INTO agent_devices VALUES (1,2,1,'own',TRUE,NULL,CURRENT_TIMESTAMP);
            INSERT INTO records VALUES (1,1,'IM');
            INSERT INTO record_datasets VALUES (10,1,'{}');
            INSERT INTO record_submissions VALUES (20,1,10);
            INSERT INTO agent_jobs(id,client_id,status) VALUES (2,2,'queued');
            INSERT INTO agent_jobs(id,client_id,status,record_id,submission_id,dataset_id,payload_json,payload_hash,created_at,updated_at)
                VALUES(1,1,'queued',1,20,10,'{"method":"GET"}','synthetic',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP);''')
    # Synthetic public designation is the ONLY I/O seam. The real policy parser,
    # identity checks, cookie hash/session expiry/active-user and RBAC all run.
    policy = json.dumps({'schema':'VM120_GLOBAL_MB_ADMIN_PRINCIPALS_V1', 'principals':[
        {'user_id':1, 'expected_role':'admin', 'expected_normalized_email':'user1@example.com',
         'expected_organization_client_id':1}]}).encode()
    monkeypatch.setattr(global_mb_policy, '_read_fixed_policy', lambda: policy)
    from app.main import app
    previous_overrides = dict(app.dependency_overrides)
    def database():
        with sessions() as db:
            yield db
    app.dependency_overrides[get_db] = database
    assert all(getattr(dep, '__name__', '') != 'get_current_user' for dep in app.dependency_overrides)
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            yield client, engine, sessions
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous_overrides)


def authenticate(client, uid):
    client.cookies.clear()
    client.cookies.set('assessor_session', f'synthetic-cookie-{uid}')


def snapshot(engine):
    with engine.connect() as conn:
        return {name: [tuple(r) for r in conn.execute(text('SELECT * FROM ' + name + ' ORDER BY id'))]
                for name in ('clients','users','agent_devices','agent_jobs','audit_log')}


@pytest.mark.parametrize('uid', [2,3])
def test_cookie_manager_and_nonglobal_admin_cannot_mutate_foreign_objects_or_jobs(cookie_api, uid):
    client, engine, sessions = cookie_api
    authenticate(client, uid)
    before = snapshot(engine)
    assert client.patch('/api/admin/clients/2', json={'name':'forbidden'}).status_code == 404
    assert client.get('/api/agent/jobs/next?device_id=2').status_code == 404
    assert client.post('/api/agent/jobs/2/result', json={'status':'done'}).status_code == 404
    assert client.post('/api/admin/users/5/reset_password', json={'new_password':'forbidden'}).status_code == 403
    assert snapshot(engine) == before


@pytest.mark.parametrize('uid', [2,3,4])
def test_account_administration_denied_via_real_cookie_without_side_effects(cookie_api, uid):
    client, engine, sessions = cookie_api
    authenticate(client, uid)
    before = snapshot(engine)
    expected = 401 if uid == 4 else 403
    assert client.get('/api/admin/clients/2/users').status_code == expected
    assert client.post('/api/admin/clients/2/users', json={
        'email':'new@example.test', 'password':'never-written'}).status_code == expected
    assert client.post('/api/admin/users/5/reset_password', json={'new_password':'never-written'}).status_code == expected
    assert snapshot(engine) == before


def test_designated_global_admin_resets_valid_foreign_target_atomically(cookie_api):
    client, engine, sessions = cookie_api
    authenticate(client, 1)
    response = client.post('/api/admin/users/5/reset_password', json={'new_password':'synthetic-new-password'})
    assert response.status_code == 200
    with sessions() as db:
        assert verify_password('synthetic-new-password', db.get(User,5).password_hash)
        event = db.scalar(select(AuditLog).where(AuditLog.event_type=='admin.user.reset_password'))
        assert (event.client_id, event.user_id) == (2,1)
        assert json.loads(event.meta_json)['target_user_id'] == 5
    assert client.get('/api/admin/clients/2/users').status_code == 200


@pytest.mark.parametrize('owner', [0,999])
def test_global_actor_does_not_authorize_invalid_or_missing_target_client(cookie_api, owner):
    client, engine, sessions = cookie_api
    # Build legacy corrupt owner data explicitly in this private schema only.
    with engine.begin() as conn:
        conn.exec_driver_sql('ALTER TABLE users DROP CONSTRAINT users_client_id_fkey')
        conn.execute(text('UPDATE users SET client_id=:owner WHERE id=5'), {'owner':owner})
    authenticate(client, 1)
    before = snapshot(engine)
    assert client.post('/api/admin/users/5/reset_password', json={'new_password':'forbidden'}).status_code == 403
    assert snapshot(engine) == before


def test_password_change_rolls_back_if_audit_fails(cookie_api, monkeypatch):
    client, engine, sessions = cookie_api
    authenticate(client, 1)
    def fail(**kwargs):
        raise RuntimeError('synthetic audit unavailable')
    monkeypatch.setattr(admin_clients, 'log_event', fail)
    before = snapshot(engine)
    assert client.post('/api/admin/users/5/reset_password', json={'new_password':'must-rollback'}).status_code == 500
    assert snapshot(engine) == before


def test_missing_cookie_cannot_read_accounts(cookie_api):
    client, engine, sessions = cookie_api
    assert client.get('/api/admin/clients/2/users').status_code == 401


def test_real_login_set_cookie_full_main_then_expired_and_disabled_actor(cookie_api):
    client, engine, sessions = cookie_api
    response = client.post('/api/auth/login', json={
        'email':'user1@example.com', 'password':'synthetic-login-password'})
    assert response.status_code == 200
    assert 'HttpOnly' in response.headers['set-cookie']
    assert 'samesite=' in response.headers['set-cookie'].lower()
    token = client.cookies.get('assessor_session')
    assert token and token != 'synthetic-cookie-1'
    assert client.get('/api/me').json()['id'] == 1
    assert client.get('/api/admin/clients/2/users').status_code == 200
    assert client.get('/api/me').headers['x-content-type-options'] == 'nosniff'
    with sessions() as db:
        row = db.scalar(select(Session).where(Session.token_hash==hash_token(token)))
        assert row and row.user_id == 1
        row.expires_at = datetime.utcnow()-timedelta(seconds=1)
        db.commit()
    assert client.get('/api/me').status_code == 401
    with sessions() as db:
        row = db.scalar(select(Session).where(Session.token_hash==hash_token(token)))
        row.expires_at = datetime.utcnow()+timedelta(hours=1)
        db.get(User,1).is_active = False
        db.commit()
    assert client.get('/api/me').status_code == 401
    assert client.get('/api/admin/clients/2/users').status_code == 401


def test_cookie_authorized_own_agent_claim_and_result_on_postgresql(cookie_api):
    client, engine, sessions = cookie_api
    authenticate(client, 2)
    response = client.get('/api/agent/jobs/next?device_id=1')
    assert response.status_code == 200 and response.json()['id'] == 1
    assert response.json()['status'] == 'claimed'
    result = client.post('/api/agent/jobs/1/result', json={'status':'done','http_status':200})
    assert result.status_code == 200 and result.json()['status'] == 'done'
    with engine.connect() as conn:
        assert conn.execute(text('SELECT status,claimed_by_device_id FROM agent_jobs WHERE id=1')).one() == ('done',1)
        assert conn.execute(text('SELECT status FROM agent_jobs WHERE id=2')).scalar_one() == 'queued'
        assert conn.execute(text("SELECT count(*) FROM audit_log WHERE event_type IN ('agent.job_claimed','agent.job_completed')")).scalar_one() == 2
