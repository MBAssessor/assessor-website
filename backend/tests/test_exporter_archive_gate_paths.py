"""Real runtime entrypoints with private PG fixtures and inert transport seams.

No production database, HTTP, signing, export files or delivery is permitted.
The service fixture creates a new disposable schema on the explicitly supplied
test PostgreSQL instance. Legacy tests use mocks and never open a DB connection.
"""
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from fastapi import HTTPException

from app.api.v1.endpoints import records, orders, submissions, order_drafts
from app.services import exporter_gate


def assert_blocked(test, call):
    with test.assertRaises(HTTPException) as caught:
        call()
    test.assertEqual(caught.exception.status_code, 409)
    test.assertEqual(caught.exception.detail['reason'], 'exporter_archive_not_ready')


def before_first_await(coroutine):
    # A blocked upload must reject synchronously, before any I/O await.
    try:
        coroutine.send(None)
        raise AssertionError('blocked upload reached an await')
    finally:
        coroutine.close()


class LegacyExportGatePaths(unittest.TestCase):
    def setUp(self):
        self.db = MagicMock()
        self.db.execute.return_value.scalar_one_or_none.return_value = SimpleNamespace(id=1, client_id=1)
        self.user = SimpleNamespace(id=1, client_id=1, is_active=True, role=SimpleNamespace(name='manager'))
        self.order = SimpleNamespace(id=1, client_id=1)
        self.declaration = SimpleNamespace(id=1, order_id=1, client_id=1)
        self.request = SimpleNamespace()

    def test_known_export_xml_cannot_hide_behind_nonexport_record_label(self):
        bodies = ['<IE513/>', '<ie:IE515 xmlns:ie="urn:synthetic"/>', '&lt;IE515&gt;&lt;/IE515&gt;',
                  '<s:SubmitMessage><s:MetaData><s:Name>IE515</s:Name></s:MetaData><s:Content>opaque</s:Content></s:SubmitMessage>']
        for body in bodies:
            with self.subTest(body=body):
                with self.assertRaises(HTTPException) as caught:
                    exporter_gate.require_agent_exporter(None, {'record_type': 'IM'}, {}, {'method':'POST', 'body':body})
                self.assertEqual(caught.exception.status_code, 409)
                self.assertIn('Eksportas blokuojamas', caught.exception.detail['message'])
                self.assertNotIn(body, str(caught.exception.detail))
        for body in ['<IE415/>', '<CC015C/>', '<GetMessage/>', '<SubmitMessage><Name>IE415</Name></SubmitMessage>']:
            self.assertIsNone(exporter_gate.require_agent_exporter(None, {'record_type':'IM'}, {}, {'method':'POST','body':body}))

    def test_legacy_order_xml_create_rebuild_submit_upload_stop_before_effects(self):
        calls = [
            lambda: orders.build_admin_order_declaration_xml_preview(1, self.request, self.db, self.user, self.order),
            lambda: orders.create_admin_order_declaration(1, SimpleNamespace(message_type='IE513'), self.request, self.db, self.user, self.order),
            lambda: orders.rebuild_admin_declaration_revision(1, self.request, None, self.db, self.user, self.declaration),
            lambda: orders.submit_admin_declaration(1, self.request, self.db, self.user, self.declaration),
            lambda: orders.generate_declaration_xml(1, self.request, self.db, self.user, self.order),
            lambda: before_first_await(orders.avilda_upload_declaration_xml(1, self.request, None, self.db, self.user, self.order)),
        ]
        with patch.object(orders, 'load_declaration') as load, patch.object(orders, 'get_provider') as provider, \
                patch.object(orders, 'build_declaration_xml_preview') as build, \
                patch.object(orders, 'upload_xml_to_avilda') as upload:
            for call in calls:
                with self.subTest(call=call):
                    assert_blocked(self, call)
            for untouched in (load, provider, build, upload, self.db.add, self.db.commit):
                untouched.assert_not_called()

    def test_legacy_submission_routes_and_file_provider_cannot_regenerate_or_deliver(self):
        from app.domain.submissions.providers import file_provider
        provider = MagicMock()
        provider.get_submission.return_value = SimpleNamespace(id=1, order_id=1)
        with patch.object(submissions, 'get_provider', return_value=provider):
            assert_blocked(self, lambda: submissions.generate_submission_xml(1, self.request, self.db, self.user))
            assert_blocked(self, lambda: submissions.export_submission_bundle(1, self.request, self.db, self.user))
        provider.generate_xml.assert_not_called(); provider.export_bundle.assert_not_called()
        with patch.object(file_provider, 'get_submission', return_value=SimpleNamespace(id=1)), \
                patch.object(file_provider, 'update_submission') as update, \
                patch.object(file_provider, 'load_declaration') as load:
            target = file_provider.FileSubmissionProvider()
            assert_blocked(self, lambda: target.generate_xml(1))
            assert_blocked(self, lambda: target.export_bundle(1))
            update.assert_not_called(); load.assert_not_called()

    def test_legacy_draft_xml_and_orchestrator_stop_without_creating_submission(self):
        from app.domain.submissions import orchestrator
        with patch.object(order_drafts, 'build_declaration_dataset') as build:
            assert_blocked(self, lambda: order_drafts.admin_get_order_draft_declaration_xml(1, self.request, self.db, self.user))
            build.assert_not_called()
        with patch.object(orchestrator.settings, 'SUBMISSION_ORCHESTRATOR_ENABLED', True), \
                patch.object(orchestrator, 'ensure_submission_for_draft') as create:
            assert_blocked(self, lambda: orchestrator.orchestrate_submission(order_id=1, draft_id=1, actor_user_id=1))
            create.assert_not_called()

    def test_already_queued_legacy_worker_is_blocked(self):
        from app.services import order_submission_orchestration as worker
        with patch.object(worker, 'get_submission_or_raise', return_value=SimpleNamespace(status='queued')), \
                patch.object(worker.repo, 'get_submission_for_update') as lock:
            assert_blocked(self, lambda: worker.submit_dry_run(self.db, submission_id=1, actor_user_id=1))
            lock.assert_not_called(); self.db.flush.assert_not_called()

    def test_incomplete_form_save_and_field_check_remain_accessible(self):
        from uuid import uuid4
        from app.api.v1.endpoints import record_templates
        from app.services.customs_forms import profile, blank
        tree = blank(profile('ex-ie515-3.10')['tree'])
        payload = record_templates.CustomsFormIn(profile_id='ex-ie515-3.10', declaration=tree, request_id=uuid4())
        with patch.object(record_templates, 'staff'), \
                patch('app.services.customs_forms.inspect', return_value={'issues': [{'path':'Declaration/security[1]','message':'incomplete draft','rules':[]}]}), \
                patch.object(record_templates, '_save_template', return_value={'draft': 'saved'}) as save, \
                patch.object(exporter_gate, 'require_exporter', side_effect=AssertionError('draft is exempt')):
            self.assertEqual(record_templates._save_customs_form(payload, self.request, self.db, self.user), {'draft': 'saved'})
            self.assertIsInstance(record_templates.check_customs_form(payload, self.user), dict)
            save.assert_called_once()

    def test_active_record_source_checks_exact_dataset_after_bridge_validation(self):
        from app.domain.bap import record_test
        from app.integrations import records_submission_bridge as bridge
        target = object.__new__(record_test.ManualIntent)
        target.db = self.db; target.cid = 1; target.uid = 1; target.bap_id = 7
        target.identity_snapshot = {'eori': 'SYNTHETIC-EORI'}
        intent = SimpleNamespace(record_id=101, dataset_id=202, dataset_version=3,
            expected_dataset_sha256='a'*64, expected_xml_sha256='b'*64,
            routing=SimpleNamespace(model_dump=lambda **kw: {}), source='upload')
        order = []
        def validated(**kw):
            order.append('source'); return {'binding': {'dataset_id': 202}}
        def rejected(*args):
            order.append('exporter')
            self.assertEqual(args, (self.db, 101, 202, 1))
            exporter_gate.reject_unbound_export()
        with patch.object(bridge, 'prepare_record_transport_binding', side_effect=validated, create=True), \
                patch.object(exporter_gate, 'require_saved_record_exporter', side_effect=rejected):
            assert_blocked(self, lambda: target.source_binding(intent, b'synthetic'))
        self.assertEqual(order, ['source', 'exporter']); self.db.commit.assert_not_called()

    def test_active_record_reservation_revalidates_before_consume_or_commit(self):
        from app.domain.bap import record_test
        state = {'binding': {'source_binding': {'record_id': 101}, 'xml_sha256': record_test.digest(b'synthetic')},
                 'submit_consumed': False, 'revision': 0}
        challenge = {'id': 'challenge', 'binding_sha256': 'binding', 'used': True, 'phase': 'CONFIRMING'}
        bap = SimpleNamespace(generation_meta_json={'test_login_challenge': challenge})
        row = SimpleNamespace(id=303, status='draft')
        target = object.__new__(record_test.ManualIntent)
        target.db = self.db; target.purpose = 'record_submit'; target.challenge_id = 'challenge'; target.purpose_hash = 'binding'
        target.locked = MagicMock(return_value=(bap, row, state)); target.require_current_head = MagicMock()
        target.revalidate_source = MagicMock(side_effect=lambda _: exporter_gate.reject_unbound_export())
        target.commit = MagicMock(); target.transition = MagicMock()
        with patch.object(record_test, 'inspect_manual_chain', return_value={'previous_submission_id': 303}):
            assert_blocked(self, lambda: target._checkpoint('reserve_before_submit', {}, b'synthetic'))
        self.assertFalse(state['submit_consumed']); self.assertEqual(state['revision'], 0)
        target.revalidate_source.assert_called_once_with(state)
        target.commit.assert_not_called(); target.transition.assert_not_called(); self.db.execute.assert_not_called()

    def test_archive_auto_xml_failure_preserves_draft_and_historical_read_exemption(self):
        from app.services import record_xml_artifacts as artifacts
        record = {'id': 101, 'client_id': 1, 'record_type': 'EX', 'lrn': 'SYNTHETIC-LRN'}
        dataset = {'id': 202, 'version_no': 1, 'dataset_sha256': 'a'*64}
        payload = {'metadata': {'customs_form_id': 'ex-ie515-3.10', 'xml_sender_role': 'declarant'}}
        before = deepcopy(payload)
        self.db.connection.return_value.dialect.name = 'postgresql'
        self.db.get_bind.return_value.dialect.name = 'postgresql'
        with patch.object(artifacts, '_source', return_value=(record, dataset, payload, 'snapshot')), \
                patch.object(artifacts, '_row', return_value=None), \
                patch.object(artifacts, 'describe', return_value={'status': 'GENERATION_FAILED'}), \
                patch.object(artifacts, 'build_ie515_export') as build, \
                patch.object(artifacts, '_publish') as publish, \
                patch.object(exporter_gate, 'require_exporter', side_effect=lambda *args: exporter_gate.reject_unbound_export()):
            self.assertEqual(artifacts.persist_for_save(self.db, 101, 1), {'status': 'GENERATION_FAILED'})
            params = self.db.execute.call_args.args[1]
            self.assertEqual(params['state'], 'GENERATION_FAILED'); self.assertIsNone(params['document'])
            self.assertIn('exporter_archive_not_ready', params['reason'])
            build.assert_not_called(); publish.assert_not_called(); self.db.commit.assert_not_called()
        self.assertEqual(before, payload)
        class HistoricalReaderReached(Exception): pass
        with patch.object(artifacts, '_source', return_value=(record, dataset, payload, 'snapshot')), \
                patch.object(artifacts, '_row', side_effect=HistoricalReaderReached), \
                patch.object(exporter_gate, 'require_record_exporter', side_effect=lambda *args: exporter_gate.reject_unbound_export()) as gate:
            with self.assertRaises(HistoricalReaderReached):
                artifacts.load_bytes(self.db, 101, 202, 1)
            gate.assert_not_called()
            assert_blocked(self, lambda: artifacts.load_bytes(self.db, 101, 202, 1, for_manual_submission=True))

    def test_readonly_xml_preview_is_available_for_incomplete_export(self):
        record = {'id': 101, 'client_id': 1, 'record_type': 'EX'}
        row = {'dataset_json': {}}
        with patch.object(records, '_require_records_access'), \
                patch.object(records, '_ensure_dataset_scope_or_404', return_value=(record, row)), \
                patch.object(records, 'generate_xml_preview', return_value='<diagnostic-preview/>'), \
                patch.object(records, 'log_event'), \
                patch.object(exporter_gate, 'require_exporter', side_effect=AssertionError('diagnostics are exempt')):
            result = records.create_record_dataset_xml_preview(101, 202, None, self.db, self.user)
            self.assertEqual(result.xml_text, '<diagnostic-preview/>')


class RecordExportGatePaths(unittest.TestCase):
    def setUp(self):
        # Reuse only the isolated schema builder, never a default SessionLocal.
        from tests.test_exporter_archive import ExporterArchiveTests, tree
        self.fx = ExporterArchiveTests(); self.fx.setUp(); self.addCleanup(self.fx.doCleanups)
        self.tree = tree()
        self.data = {'metadata': {'customs_form_id': 'ex-ie515-3.10', 'declaration_template': self.tree}}
        self.record = {'id': 101, 'client_id': 1, 'record_type': 'EX', 'lrn': 'SYNTHETIC-LRN'}
        self.row = {'id': 202, 'status': 'validated', 'dataset_json': self.data}
        self.user = SimpleNamespace(id=1, client_id=1)

    def runtime_tables(self):
        from sqlalchemy import text
        import json
        # Only this fixture's private schema; never the configured app database.
        statements = [
            'CREATE TABLE records(id INTEGER PRIMARY KEY,client_id INTEGER,record_type TEXT)',
            'CREATE TABLE record_datasets(id INTEGER PRIMARY KEY,record_id INTEGER,version_no INTEGER,dataset_json TEXT,dataset_sha256 TEXT,status TEXT,created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,created_by_user_id INTEGER)',
            'CREATE TABLE record_submissions(id SERIAL PRIMARY KEY,record_id INTEGER,dataset_id INTEGER,submit_mode TEXT,status TEXT,error_code TEXT,error_message TEXT,created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,created_by_user_id INTEGER)',
            'CREATE TABLE agent_jobs(id SERIAL PRIMARY KEY,record_id INTEGER,submission_id INTEGER,dataset_id INTEGER,client_id INTEGER,status TEXT,payload_json TEXT,payload_hash TEXT,created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,claimed_by_device_id INTEGER,claimed_at TIMESTAMP)',
            'CREATE TABLE agent_devices(id INTEGER PRIMARY KEY,client_id INTEGER,last_seen_at TIMESTAMP)',
        ]
        with self.fx.fx.engine.begin() as conn:
            for statement in statements: conn.execute(text(statement))
            conn.execute(text("INSERT INTO records VALUES(101,1,'EX')"))
            conn.execute(text("INSERT INTO record_datasets(id,record_id,version_no,dataset_json,dataset_sha256,status,created_by_user_id) VALUES(202,101,1,:data,:sha,'validated',1)"), {'data': json.dumps(self.data), 'sha': 'a'*64})
            conn.execute(text('INSERT INTO agent_devices(id,client_id) VALUES(1,1)'))

    def reject_audit_insert(self):
        from sqlalchemy import event
        def reject(conn, cursor, statement, parameters, context, executemany):
            if statement.lstrip().lower().startswith('insert into audit_log'):
                raise RuntimeError('synthetic audit INSERT failure')
        event.listen(self.fx.fx.engine, 'before_cursor_execute', reject)
        self.addCleanup(lambda: event.remove(self.fx.fx.engine, 'before_cursor_execute', reject))

    def request(self):
        from starlette.requests import Request
        return Request({'type': 'http', 'client': ('127.0.0.1', 1234), 'headers': [], 'method': 'POST', 'path': '/synthetic'})

    def test_freeze_and_arm_audit_insert_failures_roll_back_actual_pg_changes(self):
        from sqlalchemy import text
        self.runtime_tables(); self.fx.approved(); self.reject_audit_insert()
        with self.fx.fx.sessions() as db, patch.object(records, '_require_records_access'), \
                patch.object(records, '_ensure_record_scope_or_404', return_value=self.record), \
                patch.object(records, '_require_current_form_review', create=True):
            with self.assertRaisesRegex(RuntimeError, 'audit INSERT'):
                records.freeze_record_dataset(101, 202, self.request(), db, self.user)
            self.assertFalse(db.in_transaction())
        with self.fx.fx.engine.begin() as conn:
            self.assertEqual(conn.execute(text('SELECT status FROM record_datasets WHERE id=202')).scalar_one(), 'validated')
            conn.execute(text("UPDATE record_datasets SET status='frozen' WHERE id=202"))
        with self.fx.fx.sessions() as db, patch.object(records, '_require_records_access'), \
                patch.object(records, '_ensure_record_scope_or_404', return_value=self.record):
            with self.assertRaisesRegex(RuntimeError, 'audit INSERT'):
                records.arm_record_submission(101, 202, SimpleNamespace(submit_mode='mock'), self.request(), db, self.user)
            self.assertFalse(db.in_transaction())
        with self.fx.fx.sessions() as db:
            self.assertEqual(db.execute(text('SELECT count(*) FROM record_submissions')).scalar_one(), 0)

    def test_mock_submit_and_read_job_enqueue_audit_failures_roll_back_actual_pg(self):
        from sqlalchemy import text
        self.runtime_tables(); self.fx.approved(); self.reject_audit_insert()
        with self.fx.fx.engine.begin() as conn:
            conn.execute(text("INSERT INTO record_submissions(id,record_id,dataset_id,submit_mode,status) VALUES(303,101,202,'mock','armed')"))
        with self.fx.fx.sessions() as db, patch.object(records, '_require_records_access'), \
                patch.object(records, '_ensure_record_scope_or_404', return_value=self.record):
            with self.assertRaisesRegex(RuntimeError, 'audit INSERT'):
                records.submit_record_submission(101, 303, self.request(), db, self.user)
            self.assertFalse(db.in_transaction())
        payload = SimpleNamespace(method='GET', target_url='https://synthetic.invalid/status', headers={}, body=None,
            timeout_seconds=30, verify_server_tls=True, allow_redirects=False)
        with self.fx.fx.sessions() as db, patch.object(records, '_require_records_access'), \
                patch.object(records, '_is_admin_or_manager', return_value=True), \
                patch.object(records, '_ensure_record_scope_or_404', return_value=self.record):
            with self.assertRaisesRegex(RuntimeError, 'audit INSERT'):
                records.enqueue_agent_http_job(101, 303, payload, self.request(), db, self.user)
            self.assertFalse(db.in_transaction())
        with self.fx.fx.sessions() as db:
            self.assertEqual(db.execute(text('SELECT status FROM record_submissions WHERE id=303')).scalar_one(), 'armed')
            self.assertEqual(db.execute(text('SELECT count(*) FROM agent_jobs')).scalar_one(), 0)

    def test_old_generic_ex_write_job_is_blocked_before_claim_even_after_mt_confirmed(self):
        from sqlalchemy import text
        from app.api.v1.endpoints import agent
        self.runtime_tables()
        with self.fx.fx.engine.begin() as conn:
            conn.execute(text("INSERT INTO record_submissions(id,record_id,dataset_id,submit_mode,status) VALUES(303,101,202,'real','armed')"))
            conn.execute(text('INSERT INTO agent_jobs(record_id,submission_id,dataset_id,client_id,status,payload_json,payload_hash) VALUES(101,303,202,1,\'queued\',:payload,\'synthetic\')'),
                {'payload': '{"method":"POST","body":"arbitrary different exporter XML"}'})
        for confirmed in (False, True):
            if confirmed: self.fx.approved()
            with self.fx.fx.sessions() as db, patch.object(agent, '_require_agent_access'), \
                    patch.object(agent, '_ensure_device_scope_or_404', return_value={'id':1,'client_id':1}):
                self.assertIsNone(agent.claim_next_agent_job(1, self.request(), db, self.user))
            with self.fx.fx.sessions() as db:
                self.assertEqual(db.execute(text('SELECT status FROM agent_jobs')).scalar_one(), 'queued')
                self.assertIsNone(db.execute(text('SELECT last_seen_at FROM agent_devices')).scalar_one())

    def test_blocked_and_missing_source_jobs_do_not_starve_later_read_job(self):
        from sqlalchemy import text
        from app.api.v1.endpoints import agent
        self.runtime_tables()
        with self.fx.fx.engine.begin() as conn:
            conn.execute(text("INSERT INTO records VALUES(102,1,'IM')"))
            conn.execute(text("INSERT INTO record_datasets(id,record_id,version_no,dataset_json,status) VALUES(203,102,1,'{}','frozen')"))
            conn.execute(text("INSERT INTO record_submissions(id,record_id,dataset_id,submit_mode,status) VALUES(303,101,202,'real','armed'),(304,102,203,'real','armed')"))
            payloads = [(101,303,202,'{"method":"POST","body":"unbound EX"}'),
                        (999,999,999,'{"method":"GET"}'),
                        (102,304,203,'{"method":"POST","body":"<IE515/>"}'),
                        (101,303,202,'{"method":"GET","target_url":"https://synthetic.invalid/status"}')]
            for rid,sid,did,payload in payloads:
                conn.execute(text("INSERT INTO agent_jobs(record_id,submission_id,dataset_id,client_id,status,payload_json,payload_hash) VALUES(:rid,:sid,:did,1,'queued',:payload,'synthetic')"),
                    {'rid':rid,'sid':sid,'did':did,'payload':payload})
        with self.fx.fx.sessions() as db:
            before = db.execute(text('SELECT count(*) FROM audit_log')).scalar_one()
        with self.fx.fx.sessions() as db, patch.object(agent, '_require_agent_access'), \
                patch.object(agent, '_ensure_device_scope_or_404', return_value={'id':1,'client_id':1}):
            result = agent.claim_next_agent_job(1, self.request(), db, self.user)
            self.assertEqual((result.id,result.status,result.payload_json.method), (4,'claimed','GET'))
        with self.fx.fx.sessions() as db:
            self.assertEqual(list(db.execute(text('SELECT status FROM agent_jobs ORDER BY id')).scalars()), ['queued','queued','queued','claimed'])
            self.assertEqual(db.execute(text('SELECT count(*) FROM audit_log')).scalar_one(), before+1)

    def test_bodyless_agent_get_is_allowed_but_audit_failure_rolls_back_claim(self):
        from sqlalchemy import text
        from app.api.v1.endpoints import agent
        self.runtime_tables(); self.reject_audit_insert()
        with self.fx.fx.engine.begin() as conn:
            conn.execute(text("INSERT INTO record_submissions(id,record_id,dataset_id,submit_mode,status) VALUES(303,101,202,'real','armed')"))
            conn.execute(text('INSERT INTO agent_jobs(record_id,submission_id,dataset_id,client_id,status,payload_json,payload_hash) VALUES(101,303,202,1,\'queued\',:payload,\'synthetic\')'),
                {'payload': '{"method":"GET","target_url":"https://synthetic.invalid/status"}'})
        with self.fx.fx.sessions() as db, patch.object(agent, '_require_agent_access'), \
                patch.object(agent, '_ensure_device_scope_or_404', return_value={'id':1,'client_id':1}):
            with self.assertRaisesRegex(RuntimeError, 'audit INSERT'):
                agent.claim_next_agent_job(1, self.request(), db, self.user)
            self.assertFalse(db.in_transaction())
        with self.fx.fx.sessions() as db:
            self.assertEqual(db.execute(text('SELECT status FROM agent_jobs')).scalar_one(), 'queued')
            self.assertIsNone(db.execute(text('SELECT last_seen_at FROM agent_devices')).scalar_one())

    def test_record_freeze_arm_fail_closed_without_mutating_dataset(self):
        before = deepcopy(self.data)
        with self.fx.fx.sessions() as db, \
                patch.object(records, '_require_records_access'), \
                patch.object(records, '_is_admin_or_manager', return_value=True), \
                patch.object(records, '_ensure_dataset_scope_or_404', return_value=(self.record, self.row)), \
                patch.object(records, '_ensure_record_scope_or_404', return_value=self.record), \
                patch.object(records, '_ensure_dataset_for_record_or_404', return_value={**self.row, 'status': 'frozen'}), \
                patch.object(records, 'generate_xml_preview') as generate, \
                patch.object(records, 'log_event') as audit, \
                patch.object(db, 'commit') as commit:
            calls = [
                lambda: records.freeze_record_dataset(101, 202, None, db, self.user),
                lambda: records.arm_record_submission(101, 202, SimpleNamespace(submit_mode='real'), None, db, self.user),
            ]
            for call in calls:
                with self.subTest(call=call): assert_blocked(self, call)
            generate.assert_not_called(); commit.assert_not_called(); audit.assert_not_called()
        self.assertEqual(before, self.data)

    def test_confirmed_current_party_allows_xml_but_edit_invalidates_it(self):
        self.fx.approved()
        with self.fx.fx.sessions() as db:
            binding = exporter_gate.require_record_exporter(db, self.record, self.data)
            self.assertEqual(binding['party_id'], self.fx.ident)
        from sqlalchemy import text
        with self.fx.fx.engine.begin() as conn:
            conn.execute(text('UPDATE declaration_parties SET version=version+1 WHERE id=:id'), {'id': self.fx.ident})
        with self.fx.fx.sessions() as db:
            assert_blocked(self, lambda: exporter_gate.require_record_exporter(db, self.record, self.data))

    def test_other_record_types_are_exempt_but_malformed_export_is_not(self):
        self.assertIsNone(exporter_gate.require_record_exporter(None, {'record_type': 'IM'}, {}))
        with self.fx.fx.sessions() as db:
            for payload in ('invalid json', {}, {'metadata': {}}, {'tag': 'Declaration', 'children': []}):
                with self.subTest(payload=payload):
                    assert_blocked(self, lambda: exporter_gate.require_record_exporter(db, self.record, payload))

    def test_armed_submission_rechecks_exact_saved_dataset_and_accepted_history_is_readable(self):
        submission = {'status': 'armed', 'dataset_id': 202, 'submit_mode': 'mock'}
        with self.fx.fx.sessions() as db, patch.object(records, '_require_records_access'), \
                patch.object(records, '_ensure_record_scope_or_404', return_value=self.record), \
                patch.object(records, '_ensure_submission_scope_or_404', return_value=submission), \
                patch.object(exporter_gate, 'require_saved_record_exporter', side_effect=HTTPException(409, {'reason': 'exporter_archive_not_ready'})) as check, \
                patch.object(records, 'build_submission_from_record') as build:
            assert_blocked(self, lambda: records.submit_record_submission(101, 303, None, db, self.user))
            check.assert_called_once_with(db, 101, 202, 1); build.assert_not_called()
            submission['status'] = 'accepted'; check.reset_mock()
            result = records.submit_record_submission(101, 303, None, db, self.user)
            self.assertEqual(result.status, 'accepted'); check.assert_not_called()


if __name__ == '__main__':
    unittest.main()
