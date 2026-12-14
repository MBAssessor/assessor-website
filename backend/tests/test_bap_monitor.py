import json
import unittest
from datetime import datetime
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch
from app.domain.bap.monitor import snapshot, worker_state

class MonitorTests(unittest.TestCase):
    def test_server_switch_overrides_database_checkbox(self):
        module=NS(enabled=True,sync_enabled=True,network_enabled=True)
        result=worker_state(module,False,True)
        self.assertEqual(result['mode'],'disabled')
        self.assertFalse(result['enabled'])
        self.assertIn('Serverio',result['reasons'][0])
        self.assertEqual(worker_state(module,True,False)['mode'],'dry_run')
        module.sync_enabled=False
        self.assertFalse(worker_state(module,True,True)['enabled'])

    def test_snapshot_scopes_both_queries_and_omits_secrets(self):
        row=NS(id=3,full_name='User',email='test@example.lt',status='crt_uploaded',
            generation_meta_json={'environment':'test','test_login_challenge':{'ticket_hash':'SECRET'},
                'test_login_result':{'ticket':'SECRET','company':'Example','imdas_profiles':['iMDAS_AIS']},
                'test_message_list_result':{'message_count':0,'ticket':'SECRET'}},
            crt_parse_meta_json={'private_key':'SECRET','thumbprint_sha1':'ABC'})
        event=NS(id=1,ts_utc=datetime(2026,9,24),meta_json=json.dumps({'ticket':'SECRET','request_id':3}),
                 event_type='bap_user_cert.test_login_confirmed',user_id=1)
        db=MagicMock();db.get_bind.return_value.dialect.name="postgresql";db.execute.side_effect=[MagicMock(),MagicMock()]
        db.execute.side_effect=None
        results=[MagicMock(),MagicMock()]
        results[0].scalars.return_value.all.return_value=[row]
        results[1].scalars.return_value.all.return_value=[event]
        db.execute.side_effect=results
        with patch('app.domain.bap.monitor.get_module',return_value=None):
            data=snapshot(db,NS(client_id=42))
        self.assertNotIn('SECRET',json.dumps(data,default=str))
        self.assertEqual(data['identities'][0]['messages']['message_count'],0)
        self.assertEqual(data['history'][0]['at'].utcoffset().total_seconds(),0)
        for call in db.execute.call_args_list:
            query=call.args[0].compile()
            self.assertIn('client_id',str(query))
            self.assertIn(42,query.params.values())

if __name__=='__main__': unittest.main()
