from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import json
import os
import unittest
from unittest.mock import patch

from sqlalchemy import text, select
from app.models import Order, OrderDraft, User
from app.models.audit_log import AuditLog
from app.services import eori_automation as a, eori_ec
from app.services.audit import log_event_system
from app.api.v1.endpoints import eori_checks as api
import test_attachment_packages as fixtures
from test_eori_ec import xml

NUMBER='LTSYNTHETIC1'


def official(numbers):
    return eori_ec.parse_response(xml(tuple(numbers),code='0',description='Valid',details='<name>SYNTHETIC CARRIER</name>'),numbers)


class CacheTests(unittest.TestCase):
    def test_new_failure_retries_after_hour_despite_older_valid_cache(self):
        now=datetime.now(timezone.utc);binding={'eori':NUMBER,'source':'active_registry','party_id':'p','party_version':1}
        failed=SimpleNamespace(event_type='eori.ec.auto.unavailable',ts_utc=now-timedelta(seconds=3601),meta_json=json.dumps({'bindings':[binding]}))
        old=SimpleNamespace(event_type='eori.ec.auto.received',ts_utc=now-timedelta(hours=2),meta_json=json.dumps({**official([NUMBER]),'bindings':[binding]}))
        self.assertEqual(a._due({NUMBER:binding},[failed,old],now),[binding])
        failed.ts_utc=now-timedelta(seconds=3599)
        self.assertEqual(a._due({NUMBER:binding},[failed,old],now),[])
        changed={**binding,'party_version':2}
        self.assertEqual(a._due({NUMBER:changed},[old],now),[changed])

    def test_tampered_official_bytes_never_pass(self):
        meta={**official([NUMBER]),'bindings':[{'eori':NUMBER}]}
        self.assertEqual(len(a._verified(meta)),1)
        meta['response_sha256']='f'*64
        self.assertEqual(a._verified(meta),[])

    def test_disabled_or_throttled_tick_does_not_touch_database(self):
        with patch.dict(os.environ,{},clear=True),patch.object(a,'run_one') as run:
            a.tick(None);run.assert_not_called()
        with patch.dict(os.environ,{'EORI_EC_LIVE_ENABLED':'true','EORI_EC_AUTO_ENABLED':'true'}),patch.object(a.time,'monotonic',return_value=1),patch.object(a,'_next_tick',2),patch.object(a,'run_one') as run:
            a.tick(None);run.assert_not_called()


class PgTests(unittest.TestCase):
    def setUp(self):
        if not os.getenv('DOCUMENT_PIPELINE_TEST_PG_DSN'):
            self.skipTest('private PG13 fixture required')
        self.fx=fixtures.AttachmentPackageTests();self.fx.setUp();self.addCleanup(self.fx.doCleanups)
        self.enterContext(patch.dict(os.environ,{'EORI_EC_LIVE_ENABLED':'true','EORI_EC_AUTO_ENABLED':'true'}))
        with self.fx.sessions() as db:
            db.execute(text('CREATE TABLE declaration_parties(id TEXT PRIMARY KEY,client_id BIGINT,version INTEGER,eori TEXT,active INTEGER)'))
            db.execute(text("INSERT INTO declaration_parties VALUES('party',1,1,:number,1)"),{'number':NUMBER})
            db.add(Order(id=1,client_id=1,order_no='SYNTHETIC',title='Test',status='draft',created_by_user_id=1));db.flush()
            db.get(OrderDraft,1).order_id=1;db.commit()
            log_event_system(db,'eori.ec.received',client_id=1,meta_dict={**official([NUMBER]),'bindings':[{'eori':NUMBER}]})

    def clear_rate(self):
        # Advance beyond the shared one-second rate window without rewriting
        # immutable audit timestamps, even in the private fixture.
        with self.fx.sessions() as db:
            db.execute(text('SELECT pg_sleep(1.05)'))

    def test_single_audited_lookup_cached_replay_no_business_writes(self):
        with self.fx.sessions() as db:before=db.get(OrderDraft,1).extracted_data
        with patch.object(a.eori_ec,'check',side_effect=official) as check:
            first=a.run_one(self.fx.sessions);self.assertTrue(first['sent'])
            self.clear_rate();second=a.run_one(self.fx.sessions)
            self.assertEqual(second['state'],'cached_or_empty');check.assert_called_once()
        with self.fx.sessions() as db:
            info=a.inspect_information(db,1);self.assertTrue(info['results'][0]['passed'])
            self.assertEqual(a.inspect_information(db,2)['results'],[])
            self.assertEqual(db.get(OrderDraft,1).extracted_data,before)
            self.assertEqual(db.scalar(text('SELECT version FROM declaration_parties')),1)

    def test_unrelated_registry_numbers_are_not_sent_or_shown_for_case(self):
        with self.fx.sessions() as db:
            db.execute(text("INSERT INTO declaration_parties VALUES('other',1,1,'LTSYNTHETIC2',1)"));db.commit()
        with patch.object(a.eori_ec,'check',side_effect=official) as check:
            a.run_one(self.fx.sessions);check.assert_called_once_with([NUMBER])
        with self.fx.sessions() as db:
            info=a.inspect_information(db,1,draft_id=1)
            self.assertEqual([row['eori'] for row in info['results']],[NUMBER])

    def test_case_source_database_failure_preserves_informational_lookup(self):
        from app.domain.document_register import shipment,carrier_preparation
        with self.fx.sessions() as db:
            draft=db.get(OrderDraft,1)
            draft.extracted_data={**draft.extracted_data,shipment.KEY:{'entries':[{'actor_id':1}]}}
            db.commit()
        def broken(db,*args,**kwargs):
            db.execute(text('SELECT synthetic_missing_column FROM order_drafts'))
        with patch.object(carrier_preparation,'current_report',side_effect=broken),patch.object(a.eori_ec,'check',side_effect=official) as check:
            self.assertTrue(a.run_one(self.fx.sessions)['sent']);check.assert_called_once_with([NUMBER])

    def test_operator_gate_does_not_prevent_lookup_or_create_receipt_refresh_loop(self):
        from app.domain.document_register import shipment,carrier_preparation
        with self.fx.sessions() as db:
            draft=db.get(OrderDraft,1);draft.extracted_data={**draft.extracted_data,shipment.KEY:{'entries':[{'actor_id':1}]}};db.commit()
        report={'state':'requires_operator_confirmation','source_report_fingerprint':'a'*64,'report_fingerprint':'b'*64,
                'registry_resolution':{'state':'matched','proposal':{'identification_number':NUMBER,'party_snapshot':{'id':'party','version':1}}}}
        with patch.object(carrier_preparation,'current_report',return_value=report),patch.object(a.eori_ec,'check',side_effect=official) as check:
            self.assertTrue(a.run_one(self.fx.sessions)['sent']);self.clear_rate()
            report['state']='operator_confirmed';report['report_fingerprint']='c'*64
            self.assertEqual(a.run_one(self.fx.sessions)['state'],'cached_or_empty');check.assert_called_once_with([NUMBER])

    def test_failure_is_not_invalid_and_old_pass_is_not_current(self):
        with self.fx.sessions() as db:
            log_event_system(db,'eori.ec.received',client_id=1,meta_dict={**official([NUMBER]),'bindings':[{'eori':NUMBER}]})
        with patch.object(a.eori_ec,'check',side_effect=eori_ec.EoriUnavailable('synthetic')):
            first=a.run_one(self.fx.sessions)
        self.assertEqual(first['state'],'unavailable');self.clear_rate()
        with patch.object(a.eori_ec,'check') as check:
            a.run_one(self.fx.sessions);check.assert_not_called()
        with self.fx.sessions() as db:
            result=a.inspect_information(db,1)['results'][0]
            self.assertFalse(result['passed']);self.assertFalse(result['tested'])
            self.assertEqual(result['latest_attempt'],'unavailable')

    def test_other_process_lock_and_stale_registry_binding(self):
        with self.fx.engine.connect() as lock:
            lock.execute(text('SELECT pg_advisory_lock(:a,:b)'),{'a':a.LOCK[0],'b':a.LOCK[1]});lock.commit()
            try:
                with patch.object(a.eori_ec,'check') as check:
                    self.assertEqual(a.run_one(self.fx.sessions)['state'],'busy');check.assert_not_called()
            finally:lock.execute(text('SELECT pg_advisory_unlock(:a,:b)'),{'a':a.LOCK[0],'b':a.LOCK[1]});lock.commit()
        with patch.object(a.eori_ec,'check',side_effect=official):a.run_one(self.fx.sessions)
        self.clear_rate()
        with self.fx.sessions() as db:db.execute(text('UPDATE declaration_parties SET version=2'));db.commit()
        with patch.object(a.eori_ec,'check',side_effect=official) as check:
            self.assertTrue(a.run_one(self.fx.sessions)['sent']);check.assert_called_once()

    def test_case_endpoint_denies_foreign_client_without_network(self):
        from fastapi import Response
        from app.domain.declarations.attachment_packager import DeclarationAttachmentAccessError
        from app.domain.declarations import attachment_packager
        from fastapi import HTTPException
        with self.fx.sessions() as db:
            user=db.get(User,1);_=user.role
            with patch.object(attachment_packager,'_context',side_effect=DeclarationAttachmentAccessError('foreign')),patch.object(a.eori_ec,'check') as check:
                with self.assertRaises(HTTPException) as caught:api.case_information(1,Response(),db,user)
                self.assertEqual(caught.exception.status_code,403);check.assert_not_called()


if __name__=='__main__':unittest.main()
