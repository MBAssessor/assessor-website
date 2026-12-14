import base64
import hashlib
import io
import os
import time
import unittest
import xml.etree.ElementTree as ET
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException, UploadFile
from starlette.requests import Request
from app.api.v1.endpoints import bap_test_login as api
from app.domain.bap import test_login as service

class TestLogin(unittest.TestCase):
    def setUp(self):
        self.der = b'public certificate fixture'
        self.challenge = {'ticket_hash': hashlib.sha256(b'test-ticket').hexdigest(),
                          'thumbprint': hashlib.sha1(self.der).hexdigest().upper(),
                          'user_id': 7, 'expires_at': time.time()+60}
        self.xml = ('<TicketEnvelope xmlns="urn:esb-gateway:s2s"><ticket>test-ticket</ticket>'
                    '<Signature xmlns="http://www.w3.org/2000/09/xmldsig#"><KeyInfo><X509Data>'
                    '<X509Certificate>'+base64.b64encode(self.der).decode()+
                    '</X509Certificate></X509Data></KeyInfo></Signature></TicketEnvelope>').encode()

    def test_rejects_dtd_duplicate_ticket_wrong_cert_and_wrong_challenge(self):
        service.validate_signed(self.xml, self.challenge)
        cases = [b'<!DOCTYPE x>'+self.xml,
                 self.xml.replace(b'<ticket>', b'<ticket>extra</ticket><ticket>', 1),
                 self.xml.replace(b'test-ticket', b'wrong-ticket')]
        for data in cases:
            with self.assertRaises(service.LoginError): service.validate_signed(data, self.challenge)
        with self.assertRaises(service.LoginError):
            service.validate_signed(self.xml, {**self.challenge, 'thumbprint':'0'*40})

    def test_customs_failure_never_marks_success(self):
        with patch.object(service, 'call', side_effect=service.LoginError('rejected')):
            with self.assertRaises(service.LoginError): service.confirm(self.xml, 'R1', 'LT1')

    def test_requires_matching_identity_company_and_session(self):
        login=ET.fromstring('<ConfirmLoginResponse xmlns="urn:esb-gateway:s2s"><ticket>T</ticket>'
            '<Representative rin="R1"><DelegateOf name="Company"><TraderIdentifier tin="LT1" typeOfIdentifier="EORI"/>'
            '<DelegatedBP name="iMDAS_AIS"/></DelegateOf></Representative></ConfirmLoginResponse>')
        context=ET.fromstring('<Response xmlns="urn:esb-gateway:s2s"><SessionInfo tin="LT1" typeOfIdentifier="EORI"/></Response>')
        with patch.object(service, 'call', side_effect=[login,ET.Element('ok'),context]):
            result=service.confirm(self.xml,'R1','LT1')
            self.assertEqual(result['imdas_profiles'],['iMDAS_AIS'])
            self.assertEqual(result['ntks_profiles'],[])
            self.assertNotIn('ticket',result)
        for rin,eori in [('R2','LT1'),('R1','LT2')]:
            with patch.object(service,'call',return_value=login),self.assertRaises(service.LoginError):
                service.confirm(self.xml,rin,eori)

    def test_feature_gate_and_cross_origin(self):
        def req(origin):return Request({'type':'http','headers':[(b'host',b'edge.assessor.lt'),(b'origin',origin),(b'x-bap-action',b'test-login')]})
        with patch.dict(os.environ,{'BAP_TEST_LOGIN_ENABLED':'0'}),self.assertRaises(HTTPException):api.guard(req(b'https://edge.assessor.lt'))
        with patch.dict(os.environ,{'BAP_TEST_LOGIN_ENABLED':'1'}):
            api.guard(req(b'https://edge.assessor.lt'))
            with self.assertRaises(HTTPException):api.guard(req(b'https://other.example'))

    def test_replay_expired_and_other_operator_rejected_before_network(self):
        user=SimpleNamespace(id=7,client_id=1)
        req=Request({'type':'http','headers':[(b'x-bap-action',b'test-login')]})
        for delta in [{'used':True},{'expires_at':0},{'user_id':8}]:
            row=SimpleNamespace(generation_meta_json={'environment':'test','rin':'R1','represented_eori':'LT1','test_login_challenge':{**self.challenge,**delta}},crt_parse_meta_json={'thumbprint_sha1':self.challenge['thumbprint']})
            with patch.dict(os.environ,{'BAP_TEST_LOGIN_ENABLED':'1'}),patch.object(api,'scoped',return_value=row),patch.object(service,'confirm') as remote:
                with self.assertRaises(HTTPException):api.confirm(3,req,UploadFile(io.BytesIO(self.xml)),None,user)
                remote.assert_not_called()

    def test_tenant_scope_applied(self):
        class DB:
            def execute(self,q):
                self.query=str(q)
                return SimpleNamespace(scalar_one_or_none=lambda:None)
        db=DB()
        with self.assertRaises(HTTPException):api.scoped(db,SimpleNamespace(client_id=42),3)
        self.assertIn('client_id =',db.query)

    def test_http_requires_session_and_admin_role(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from app.core.deps import get_current_user, get_db
        app=FastAPI(); app.include_router(api.router,prefix='/api')
        app.dependency_overrides[get_db]=lambda:None
        with TestClient(app) as client:
            self.assertEqual(client.get('/api/admin/bap-cert-requests/3/test-login').status_code,401)
            app.dependency_overrides[get_current_user]=lambda:SimpleNamespace(role=SimpleNamespace(name='client'))
            self.assertEqual(client.get('/api/admin/bap-cert-requests/3/test-login').status_code,403)

    def test_package_contains_no_private_key_export(self):
        import zipfile
        with zipfile.ZipFile(io.BytesIO(service.package('T','A'*40,3,'abc'))) as z:
            self.assertIn('Pasirasyti.ps1',z.namelist())
            script=z.read('Pasirasyti.ps1').decode('utf-8-sig')
            self.assertNotIn('Export',script)
            self.assertIn('CurrentUser',script)

if __name__=='__main__': unittest.main()


class MessageRefresh(unittest.TestCase):
    def test_refresh_uses_selected_company_and_returns_no_ticket(self):
        login=ET.fromstring('<R xmlns="urn:esb-gateway:s2s"><ticket>SECRET</ticket><Representative rin="R1"><DelegateOf name="Co"><TraderIdentifier tin="LT1" typeOfIdentifier="EORI"/></DelegateOf></Representative></R>')
        context=ET.fromstring('<R xmlns="urn:esb-gateway:s2s"><SessionInfo tin="LT1" typeOfIdentifier="EORI"/></R>')
        messages=ET.fromstring('<R xmlns="urn:esb-gateway:s2s"><MetaData/><MetaData/></R>')
        with patch.object(service,'call',side_effect=[login,ET.Element('ok'),context,messages]) as call:
            result=service.confirm(b'x','R1','LT1',refresh_messages=True)
        self.assertEqual(result['message_list_result']['message_count'],2)
        self.assertNotIn('SECRET',str(result))
        self.assertEqual(call.call_args.args[0],'GetMessageList')
        request=call.call_args.args[1]
        self.assertEqual(request.findtext('.//{%s}tin' % service.NS),'LT1')
        self.assertEqual(request.find('{%s}SearchCriteria' % service.NS).get('includeRelated'),'false')
        with patch.object(service,'call',side_effect=[login,ET.Element('ok'),context,service.LoginError('failed')]):
            result=service.confirm(b'x','R1','LT1',refresh_messages=True)
        self.assertEqual(result['company'],'Co')
        self.assertEqual(result['message_list_error'],'failed')
        self.assertNotIn('message_list_result',result)
