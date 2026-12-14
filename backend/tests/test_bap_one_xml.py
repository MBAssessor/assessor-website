"""Prepared synthetic EX1 checks; not executed during the preparation stage.

No application/configuration import, server, database or real transport. This
file is opt-in even under unittest discovery. Database/API/durability criteria
are explicitly skipped until their separate isolated adapter is prepared.
"""
from __future__ import annotations

import base64
from contextlib import ExitStack
import hashlib
import importlib.util
import os
from pathlib import Path
import socket
import ssl
import sys
import types
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

S = 'http://schemas.xmlsoap.org/soap/envelope/'
N = 'urn:esb-gateway:s2s'
MID = 'SYNTHETIC-MID-305'
XML = (f'<IE515 xmlns="http://lrmuitine.lt/mdas/IE515.xsd"><messageIdentification xmlns="">{MID}</messageIdentification>'
       '<Declaration xmlns=""><lrn>SYNTHETIC-LRN-305</lrn></Declaration></IE515>').encode()


def soap(action='SubmitMessage', content=None):
    if content is None:
        content = '<g:Result><g:resultCode>1</g:resultCode></g:Result><g:MetaData><g:DocID>SYNTH-DOC-1</g:DocID></g:MetaData>'
    return (f'<s:Envelope xmlns:s="{S}" xmlns:g="{N}"><s:Body><g:{action}Response>{content}</g:{action}Response></s:Body></s:Envelope>').encode()


def nack(pointer=False):
    return (f'<NACK xmlns="http://lrmuitine.lt/mdas/NACK.xsd"><correlationIdentifier xmlns="">{MID}</correlationIdentifier>'
            '<Error xmlns=""><sequenceNumber>1</sequenceNumber><code>SYNTH</code><source>synthetic</source>'
            + ('<pointer>Declaration</pointer>' if pointer else '') + '</Error></NACK>').encode()


def ie556(errors=True):
    return (f'<IE556 xmlns="http://lrmuitine.lt/mdas/IE556.xsd"><correlationIdentifier xmlns="">{MID}</correlationIdentifier>'
            '<Declaration xmlns=""><Rejection><businessRejectionType>synthetic</businessRejectionType>'
            '<rejectionDateAndTime>2026-10-17T00:00:00Z</rejectionDateAndTime><rejectionCode>SYNTH</rejectionCode></Rejection></Declaration>'
            + ('<Error xmlns=""><sequenceNumber>1</sequenceNumber><pointer>Declaration</pointer><code>SYNTH</code></Error>' if errors else '')
            + '</IE556>').encode()


def metadata(doc='SYNTH-RESPONSE-1'):
    return (f'<g:MetaData><g:DocID>{doc}</g:DocID><g:OtherMetadata><g:Name>responseTo</g:Name>'
            '<g:Value>SYNTH-DOC-1</g:Value></g:OtherMetadata></g:MetaData>')


@unittest.skipUnless(os.getenv('EX1_SYNTHETIC_PREPARED_RUN') == 'YES_LOCAL_SYNTHETIC',
                     'NOT_RUN: preparation only; explicit future local synthetic execution required')
class PreparedOneXML(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.resources = ExitStack()
        cls.addClassCleanup(cls.resources.close)
        def denied(*args, **kwargs):
            raise AssertionError('REAL_NETWORK_OR_CERTIFICATE_ACCESS_FORBIDDEN')
        for name in ('connect', 'connect_ex', 'bind', 'sendto', 'sendall'):
            cls.resources.enter_context(patch.object(socket.socket, name, denied))
        for name in ('getaddrinfo', 'create_connection'):
            cls.resources.enter_context(patch.object(socket, name, denied))
        cls.resources.enter_context(patch.object(ssl.SSLContext, 'load_cert_chain', denied))
        # Inject only the pure parser package chain; app.main/core.config and
        # existing DB/session/configuration files are never imported.
        modules = {}
        for name in ('app', 'app.integrations', 'app.integrations.customs'):
            module = types.ModuleType(name)
            module.__path__ = []
            modules[name] = module
        cls.resources.enter_context(patch.dict(sys.modules, modules))
        root = Path(__file__).resolve().parents[1]
        def load(name, relative):
            spec = importlib.util.spec_from_file_location(name, root / relative)
            module = importlib.util.module_from_spec(spec)
            cls.resources.enter_context(patch.dict(sys.modules, {name: module}))
            spec.loader.exec_module(module)
            return module
        cls.parser = load('app.integrations.customs.em_vartai_response_parser', 'app/integrations/customs/em_vartai_response_parser.py')
        cls.login = load('_ex1_prepared_login', 'app/domain/bap/test_login.py')

    def setUp(self):
        self.calls, self.checkpoints = [], []
        self.baseline_sha = hashlib.sha256(XML).hexdigest()
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.dict(os.environ, {'BAP_ONE_XML_TEST_ENABLED': '1'}))

    def tearDown(self):
        # Each variation uses fresh bytes/doubles; the shared baseline must
        # remain exactly unchanged. This is not a product rollback proof.
        self.assertEqual(hashlib.sha256(XML).hexdigest(), self.baseline_sha)

    def parsed(self, data=None, operation='SubmitMessage'):
        self.response_fixture_sha256 = hashlib.sha256(soap() if data is None else data).hexdigest()
        return self.parser.parse_one_xml_soap(ET.fromstring(soap() if data is None else data), operation)

    def run_exchange(self, *, xml=XML, responses=None, failed_checkpoint=None, routing=None):
        scope = dict(attempt_ref='00000000-0000-4000-8000-000000000305', approval_ref='SYNTHETIC-ONLY',
                     submission_id=305, xml_sha256=self.baseline_sha, tin='SYNTHETIC-EORI',
                     message_identification=MID, lrn='SYNTHETIC-LRN-305')
        route = dict(sender_identifier='SYNTHETIC-SENDER', sender_domain='SYNTHETIC',
                     recipient_identifier='SYNTHETIC-RECIPIENT', recipient_domain='SYNTHETIC', source_ref='SYNTHETIC-NOT-AGREED')
        if routing is not None:
            route = routing
        fixtures = responses or {}
        self.variant_xml_sha256 = hashlib.sha256(xml).hexdigest()
        self.response_fixture_hashes = {k: hashlib.sha256(v).hexdigest() if isinstance(v, bytes)
                                       else type(v).__name__ for k, v in fixtures.items()}
        def fake(action, body, **kwargs):
            self.calls.append(action)
            answer = fixtures.get(action, soap(action, '<g:Result><g:resultCode>1</g:resultCode></g:Result>')
                                  if action == 'GetMessageList' else soap(action))
            if isinstance(answer, Exception):
                raise answer
            return 200, ET.fromstring(answer)
        def checkpoint(kind, facts, payload=None):
            self.checkpoints.append(kind)
            if kind == failed_checkpoint:
                raise RuntimeError('SYNTHETIC_PERSISTENCE_FAILURE')
        with patch.object(self.login, '_soap_exchange', fake):
            result = self.login.one_xml_exchange('SYNTHETIC-SESSION-TICKET', 'SYNTHETIC-EORI', scope, xml, route, checkpoint)
        self.assertLessEqual(self.calls.count('SubmitMessage'), 1)
        self.assertLessEqual(self.calls.count('GetMessageList'), 1)
        self.assertLessEqual(self.calls.count('GetMessage'), 1)
        self.assertNotIn('SYNTHETIC-SESSION-TICKET', str(result))
        self.observed_result = result
        return result

    def rejection_responses(self, *, duplicate=False, fetched_id='SYNTH-RESPONSE-1'):
        content = '<g:Result><g:resultCode>1</g:resultCode></g:Result>' + metadata()
        if duplicate:
            content += metadata('SYNTH-RESPONSE-2')
        fetched = ('<g:Result><g:resultCode>1</g:resultCode></g:Result><g:Message><g:MetaData>'
                   f'<g:DocID>{fetched_id}</g:DocID></g:MetaData><g:Content>{base64.b64encode(ie556()).decode()}</g:Content></g:Message>')
        return {'GetMessageList': soap('GetMessageList', content), 'GetMessage': soap('GetMessage', fetched)}

    def test_01_result(self):
        self.assertEqual(self.parsed()['doc_id'], 'SYNTH-DOC-1')

    def test_02_fault(self):
        data = f'<s:Envelope xmlns:s="{S}"><s:Body><s:Fault><faultcode>Client</faultcode></s:Fault></s:Body></s:Envelope>'.encode()
        self.assertEqual(self.parsed(data)['kind'], 'SOAP_FAULT')

    def test_03_information_elements(self):
        x = soap(content='<g:Result><g:resultCode>0</g:resultCode><g:ResponseInformation><g:Level>ERROR</g:Level><g:Description>synthetic</g:Description><g:Source>fixture</g:Source></g:ResponseInformation></g:Result>')
        self.assertEqual(self.parsed(x)['information'][0]['Source'], 'fixture')

    def test_04_list_multiple(self):
        x = soap('GetMessageList', '<g:Result><g:resultCode>1</g:resultCode></g:Result>' + metadata() + metadata('SYNTH-2'))
        self.assertEqual(len(self.parsed(x, 'GetMessageList')['response_element'].findall(f'{{{N}}}MetaData')), 2)

    def test_05_ie556_error(self):
        self.assertEqual(len(self.parser.parse_one_xml_diagnostic(ie556(), MID)['errors']), 1)

    def test_06_ie556_zero_error(self):
        self.assertEqual(self.parser.parse_one_xml_diagnostic(ie556(False), MID)['errors'], [])

    def test_07_optional_absent(self):
        self.assertNotIn('description', self.parser.parse_one_xml_diagnostic(ie556(), MID)['errors'][0])

    def test_08_pointer_required(self):
        with self.assertRaises(ValueError):
            self.parser.parse_one_xml_diagnostic(ie556().replace(b'<pointer>Declaration</pointer>', b''), MID)

    def test_09_nack_optional_pointer(self):
        self.assertNotIn('pointer', self.parser.parse_one_xml_diagnostic(nack(), MID)['errors'][0])

    def test_10_nack_error_required(self):
        root = ET.fromstring(nack()); root.remove(root.find('Error'))
        with self.assertRaises(ValueError):
            self.parser.parse_one_xml_diagnostic(ET.tostring(root), MID)

    def test_11_correlation(self):
        with self.assertRaises(ValueError):
            self.parser.parse_one_xml_diagnostic(ie556(), 'OTHER-SYNTHETIC-MID')

    def test_12_namespace(self):
        self.assertFalse(self.parser.parse_one_xml_diagnostic(ie556().replace(b'IE556.xsd', b'OTHER.xsd'), MID)['matched'])

    def test_13_dtd(self):
        with self.assertRaises(ValueError):
            self.parser._one_xml_tree(b'<!DOCTYPE x [<!ENTITY y "x">]><x/>')

    def test_14_base64(self):
        with self.assertRaises(ValueError):
            self.parser.decode_one_xml_content('!!not-base64!!')

    def test_15_sha(self):
        with self.assertRaises(self.login.LoginError):
            self.run_exchange(xml=XML + b' ')
        self.assertEqual(self.calls, [])

    def test_16_routing(self):
        with self.assertRaises(self.login.LoginError):
            self.run_exchange(routing={})
        self.assertEqual(self.calls, [])

    def test_17_reserve_failure(self):
        with self.assertRaises(RuntimeError):
            self.run_exchange(failed_checkpoint='reserve_before_submit')
        self.assertEqual(self.calls, [])

    def test_18_timeout(self):
        self.assertEqual(self.run_exchange(responses={'SubmitMessage': TimeoutError('synthetic')})['state'], 'UNKNOWN_DELIVERY')
        self.assertEqual(self.calls, ['SubmitMessage'])

    def test_19_post_ack_failure(self):
        result = self.run_exchange(failed_checkpoint='submit_result')
        self.assertEqual((result['state'], result['doc_id']), ('POST_SEND_AUDIT_FAILURE', 'SYNTH-DOC-1'))
        self.assertEqual(self.calls, ['SubmitMessage'])

    def test_20_empty_list(self):
        self.assertEqual(self.run_exchange()['state'], 'AWAITING_RESPONSE')

    def test_21_other_metadata_elements(self):
        self.assertEqual(self.run_exchange(responses=self.rejection_responses())['state'], 'DOCUMENT_REJECTED')

    def test_22_ambiguous(self):
        self.assertEqual(self.run_exchange(responses=self.rejection_responses(duplicate=True))['state'], 'AMBIGUOUS_RESPONSE_NO_GUESS')
        self.assertNotIn('GetMessage', self.calls)

    def test_23_docid(self):
        self.assertEqual(self.run_exchange(responses=self.rejection_responses(fetched_id='SYNTH-WRONG'))['state'], 'RESPONSE_DOCID_MISMATCH')

    def test_24_read_timeout(self):
        self.assertEqual(self.run_exchange(responses={'GetMessageList': self.login.LoginError('synthetic')})['state'], 'RESPONSE_READ_FAILED_NO_RESEND')

    def test_25_attachment(self):
        with self.assertRaises(self.login.LoginError):
            self.run_exchange(xml=XML.replace(b'</IE515>', b'<Attachment/></IE515>'))
        self.assertEqual(self.calls, [])

    def test_26_diagnostic_persistence_failure(self):
        self.assertEqual(self.run_exchange(responses=self.rejection_responses(), failed_checkpoint='document_diagnostic')['state'], 'POST_SEND_AUDIT_FAILURE')

    @unittest.skip('NOT_RUN: real ORM/CAS/worker concurrency adapter and isolated PostgreSQL required')
    def test_27_crossworker(self):
        pass

    @unittest.skip('NOT_RUN: isolated ASGI/session-cookie/roles/client-scope API adapter not yet prepared')
    def test_28_api_and_legacy_separation(self):
        pass

    @unittest.skip('NOT_RUN: durable read adapter, fresh challenge and synthetic authentication fixtures required')
    def test_29_fresh_read_only(self):
        pass

    @unittest.skip('NOT_RUN: real owned-file/DB failure adapter and POSIX directory durability target required')
    def test_30_file_commit_split(self):
        pass

    def malformed(self, data):
        with self.assertRaises(ValueError):
            self.parsed(data)

    def test_31_envelope_qname(self):
        self.malformed(soap().replace(S.encode(), b'urn:synthetic-wrong'))

    def test_32_two_body(self):
        self.malformed(soap().replace(b'</s:Envelope>', b'<s:Body/></s:Envelope>'))

    def test_33_nested_body(self):
        self.malformed(soap().replace(b'<s:Body>', b'<wrapper><s:Body>').replace(b'</s:Body>', b'</s:Body></wrapper>'))

    def test_34_two_headers(self):
        self.malformed(soap().replace(b'<s:Body>', b'<s:Header/><s:Header/><s:Body>'))

    def test_35_header_after_body(self):
        self.malformed(soap().replace(b'</s:Envelope>', b'<s:Header/></s:Envelope>'))

    def test_36_two_payloads(self):
        self.malformed(soap().replace(b'</s:Body>', b'<g:SubmitMessageResponse/></s:Body>'))

    def test_37_nested_metadata(self):
        self.malformed(soap().replace(b'<g:MetaData>', b'<wrapper><g:MetaData>').replace(b'</g:MetaData>', b'</g:MetaData></wrapper>'))

    def test_38_duplicate_result(self):
        self.malformed(soap().replace(b'</g:SubmitMessageResponse>', b'<g:Result><g:resultCode>1</g:resultCode></g:Result></g:SubmitMessageResponse>'))


if __name__ == '__main__':
    unittest.main()
