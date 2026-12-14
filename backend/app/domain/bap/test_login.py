"""Test-only EM-VARTAI login; user keys remain in Windows CurrentUser."""
from datetime import datetime, timedelta, timezone
import base64
import hashlib
import io
import json
import os
import ssl
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

NS = 'urn:esb-gateway:s2s'
DS = 'http://www.w3.org/2000/09/xmldsig#'
ENDPOINT = 'https://s2s-tst.lrmuitine.lt/ws/egtwSSO:EgtwS2SWS_v1r0'

class LoginError(Exception):
    pass

def ie515_transport_context(xml_bytes):
    """Official iMDAS 3.10 I:16,18 and III:124,426; immutable XML only.

    Business-message metadata is distinct from authenticated BAP identity.
    No XML is changed and XML-provided XPath is never evaluated.
    """
    from app.integrations.customs.em_vartai_response_parser import _one_xml_tree, _one_xml_text
    root = _one_xml_tree(xml_bytes)
    if root.tag != '{http://lrmuitine.lt/mdas/IE515.xsd}IE515':
        raise LoginError('IMDAS_CONTEXT_EXPECTS_IE515')
    paths = {'/IE515/Declaration/Declarant/identificationNumber': 'Declaration/Declarant/identificationNumber',
             '/IE515/Declaration/Representative/identificationNumber': 'Declaration/Representative/identificationNumber'}
    selector = _one_xml_text(root, 'messageSender', True)
    if selector not in paths:
        raise LoginError('IMDAS_MESSAGE_SENDER_SELECTOR_INVALID')
    sender = _one_xml_text(root, paths[selector], True)
    declarant = _one_xml_text(root, 'Declaration/Declarant/identificationNumber', True)
    header_tin = (_one_xml_text(root, 'Declaration/Representative/identificationNumber', True)
                  if declarant == 'LT999999999999999' else declarant)
    if not sender or sender != sender.strip() or not header_tin or header_tin != header_tin.strip():
        raise LoginError('IMDAS_MESSAGE_PARTY_REQUIRED')
    return {'rule': 'iMDAS-CLIENT-IS-EN-3.10-I-1.5-2.1-III-3.7-R585LT-R586LT',
            'routing': {'sender': {'identifier': sender, 'domain': 'TRAD'},
                        'recipient': {'identifier': 'NECA.LT', 'domain': 'iMDAS'}},
            'header_tin': header_tin, 'header_type': 'EORI', 'format': 'text/xml'}


def parse_xml(data):
    if len(data) > 1024 * 1024 or b'<!' in data or b'\x00' in data:
        raise LoginError('Netinkamas XML failas.')
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise LoginError('Nepavyko perskaityti XML.') from exc

class ResponseFormatError(LoginError):
    pass


def _soap_exchange(action, body, *, include_http_error_body=False, _http_observer=None):
    ctx = ssl.create_default_context()
    try:
        ctx.load_cert_chain(os.getenv('BAP_TEST_APP_CERT', '/srv/assessor/certs/em_vartai/s2s-tst/app_client.crt'),
                            os.getenv('BAP_TEST_APP_KEY', '/srv/assessor/certs/em_vartai/s2s-tst/app_client.key'))
        env = ET.Element('{http://schemas.xmlsoap.org/soap/envelope/}Envelope')
        ET.SubElement(env, '{http://schemas.xmlsoap.org/soap/envelope/}Body').append(body)
        req = urllib.request.Request(ENDPOINT, data=ET.tostring(env, encoding='utf-8'),
                                     headers={'Content-Type': 'text/xml; charset=utf-8', 'SOAPAction': action})
        # Fixed destination, with redirects disabled to keep client credentials at customs.
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None
        opener = urllib.request.build_opener(NoRedirect, urllib.request.HTTPSHandler(context=ctx))
        with opener.open(req, timeout=30) as res:
            data = res.read(1024 * 1024 + 1)
            status = res.status
    except urllib.error.HTTPError as exc:
        if not include_http_error_body:
            raise LoginError('Nepavyko susisiekti su muitinės testine sistema.') from exc
        status = exc.code
        data = exc.read(1024 * 1024 + 1)
    except (OSError, urllib.error.URLError) as exc:
        raise LoginError('Nepavyko susisiekti su muitinės testine sistema.') from exc
    if _http_observer is not None:
        _http_observer(status)
    try:
        return status, parse_xml(data)
    except LoginError as exc:
        raise ResponseFormatError('RESPONSE_XML_INVALID') from exc


def call(action, body):
    if action not in {'InitiateLogin', 'ConfirmLogin', 'GetTrader', 'GetSessionContext', 'GetAuthorisationData', 'GetMessageList'}:
        raise LoginError('Neleistina operacija.')
    _, root = _soap_exchange(action, body)
    codes = root.findall('.//{%s}resultCode' % NS)
    if not codes or any(n.text != '1' for n in codes):
        # Never return raw SOAP or session tickets in error messages.
        raise LoginError('Muitinė nepatvirtino veiksmo ' + action + '. Pradėkite patikrą iš naujo.')
    return root

def element(name, values=None):
    node = ET.Element('{%s}%s' % (NS, name))
    for k, v in (values or {}).items():
        ET.SubElement(node, '{%s}%s' % (NS, k)).text = v
    return node

def initiate():
    response = call('InitiateLogin', element('InitiateLogin'))
    ticket = response.findtext('.//{%s}ticket' % NS)
    if not ticket or len(ticket) > 512:
        raise LoginError('Muitinė negrąžino prisijungimo bilieto.')
    return ticket

def validate_signed(data, challenge):
    if len(data) > 65536:
        raise LoginError('Pasirašymo failas per didelis.')
    root = parse_xml(data)
    if root.tag != '{%s}TicketEnvelope' % NS:
        raise LoginError('Tikimasi pasirašyto prisijungimo bilieto.')
    tickets = root.findall('.//{%s}ticket' % NS)
    signatures = root.findall('.//{%s}Signature' % DS)
    certs = root.findall('.//{%s}X509Certificate' % DS)
    if len(tickets) != 1 or len(signatures) != 1 or len(certs) != 1 or tickets[0] not in list(root):
        raise LoginError('Netinkama parašo struktūra.')
    if hashlib.sha256((tickets[0].text or '').encode()).hexdigest() != challenge['ticket_hash']:
        raise LoginError('Failas priklauso kitai patikrai. Pradėkite iš naujo.')
    try:
        der = base64.b64decode(''.join((certs[0].text or '').split()), validate=True)
    except ValueError as exc:
        raise LoginError('Netinkamas sertifikatas.') from exc
    if hashlib.sha1(der).hexdigest().upper() != challenge['thumbprint']:
        raise LoginError('Pasirašyta kitu sertifikatu.')
    # Cryptographic signature and trust are verified by customs ConfirmLogin.

def confirm(data, rin, eori, refresh_messages=False, *, _one_xml_consumer=None, _before_auth_step=None):
    if _before_auth_step is not None:
        _before_auth_step('ConfirmLogin')
    response = call('ConfirmLogin', element('ConfirmLogin', {'SignedTicket': base64.b64encode(data).decode()}))
    representative = response.find('.//{%s}Representative' % NS)
    ticket = response.findtext('.//{%s}ticket' % NS)
    if representative is None or representative.get('rin') != rin or not ticket:
        raise LoginError('Muitinė patvirtino kitą naudotoją.')
    company = next((n for n in representative.findall('{%s}DelegateOf' % NS)
                    if any(i.get('tin') == eori and i.get('typeOfIdentifier') == 'EORI'
                           for i in n.findall('{%s}TraderIdentifier' % NS))), None)
    if company is None:
        raise LoginError('Naudotojas neturi nurodytos įmonės atstovavimo teisių.')
    request = element('GetTrader')
    request.append(element('Header', {'ticket': ticket, 'tin': eori, 'typeOfIdentifier': 'EORI'}))
    if _before_auth_step is not None:
        _before_auth_step('GetTrader')
    call('GetTrader', request)
    context_request = element('GetSessionContext')
    context_request.set('ticket', ticket)
    if _before_auth_step is not None:
        _before_auth_step('GetSessionContext')
    context = call('GetSessionContext', context_request).find('.//{%s}SessionInfo' % NS)
    if context is None or context.get('tin') != eori or context.get('typeOfIdentifier') != 'EORI':
        raise LoginError('Nepatvirtintas įmonės sesijos kontekstas.')
    profiles = sorted({n.get('name') for n in company.findall('{%s}DelegatedBP' % NS) if n.get('name')})
    result = {'rin': rin, 'eori': eori, 'company': company.get('name'), 'business_profiles': profiles,
            'imdas_profiles': [p for p in profiles if p.upper().startswith('IMDAS_')],
            'ntks_profiles': [p for p in profiles if p.upper().startswith(('NTKS', 'NCTS'))],
            'environment': 'test', 'business_messages_tested': False}
    # The opt-in manual API installs its server-owned, audited adapter only.
    # Ordinary login and the automatic signer helper never supply a consumer.
    if _one_xml_consumer is not None:
        if refresh_messages:
            raise LoginError('ONE_XML_CONSUMER_AND_GENERIC_LIST_ARE_EXCLUSIVE')
        result['one_xml_result'] = _one_xml_consumer(ticket, eori)
    if refresh_messages:
        now = datetime.now(timezone.utc)
        start = (now - timedelta(days=7)).strftime('%Y-%m-%dT%H:%M:%SZ')
        end = now.strftime('%Y-%m-%dT%H:%M:%SZ')
        request = element('GetMessageList')
        request.append(element('Header', {'ticket': ticket, 'tin': eori, 'typeOfIdentifier': 'EORI'}))
        criteria = element('SearchCriteria')
        criteria.attrib.update(dateFrom=start, dateTo=end, includeRelated='false')
        request.append(criteria)
        try:
            messages = call('GetMessageList', request)
            result['message_list_result'] = {'environment':'test', 'operation':'GetMessageList',
                'http_status':200, 'result_code':'1', 'eori':eori, 'date_from_utc':start, 'date_to_utc':end,
                'message_count':len(messages.findall('.//{%s}MetaData' % NS)),
                'checked_at_utc':datetime.now(timezone.utc).isoformat(),
                'content_retrieval_tested':False, 'submission_tested':False}
        except LoginError as exc:
            result['message_list_error'] = str(exc)
    return result


def package(ticket, thumbprint, request_id, challenge_id):
    config = base64.b64encode(json.dumps({'ticket': ticket, 'thumbprint': thumbprint,
        'request_id': request_id, 'challenge_id': challenge_id}).encode()).decode()
    script = Path(__file__).with_name('test_login_sign.ps1').read_text(encoding='utf-8-sig').replace('__CONFIG_BASE64__', config)
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('Pasirasyti.ps1', b'\xef\xbb\xbf' + script.encode())
        z.writestr('1_PASIRASYTI.cmd', '@echo off\r\nif not exist "%~dp0Pasirasyti.ps1" (\r\necho Pirmiausia pasirinkite Extract All - Isskleisti viska.\r\npause\r\nexit /b 1\r\n)\r\npowershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Pasirasyti.ps1"\r\npause\r\n')
        z.writestr('SKAITYTI.txt', 'Isskleiskite visa ZIP. Paleiskite 1_PASIRASYTI.cmd tame paciame Windows naudotojuje, kuriame yra sertifikatas.\r\nGauta pasirasyta XML faila ikelkite i ta pati Web Assessor vedli per 10 minuciu.\r\nPrivatus raktas neeksportuojamas. Nereikia administratoriaus teisiu.\r\n')
    return out.getvalue()


def one_xml_exchange(ticket, tin, scope, xml_bytes, routing, checkpoint):
    """Single manual TEST purpose, with durable reservation before transport.

    No session persistence. No general provider/worker activation. At most one
    SubmitMessage, one related list and one GetMessage. Never retry a send.
    """
    from app.integrations.customs.em_vartai_response_parser import (
        _one_xml_tree, parse_one_xml_soap, decode_one_xml_content,
        parse_one_xml_diagnostic, _one_xml_text, one_xml_metadata_refs)
    if checkpoint is None or not callable(checkpoint):
        raise LoginError('ONE_XML_DURABLE_BINDING_NOT_REVIEWED')
    root = _one_xml_tree(xml_bytes)
    if root.tag != '{http://lrmuitine.lt/mdas/IE515.xsd}IE515':
        raise LoginError('ONE_XML_EXPECTS_IE515')
    if any(x.tag.rsplit('}', 1)[-1] == 'Attachment' for x in root.iter()):
        raise LoginError('ONE_XML_ATTACHMENTS_OUT_OF_SCOPE')
    digest = hashlib.sha256(xml_bytes).hexdigest()
    mid = _one_xml_text(root, 'messageIdentification', True)
    lrn = _one_xml_text(root, 'Declaration/lrn', True)
    if (scope['xml_sha256'] != digest or scope['tin'] != tin or
            scope['message_identification'] != mid or scope['lrn'] != lrn):
        raise LoginError('ONE_XML_BINDING_MISMATCH')
    imdas = scope.get('imdas_context')
    if imdas is not None:
        if imdas != ie515_transport_context(xml_bytes):
            raise LoginError('IMDAS_TRANSPORT_CONTEXT_CHANGED')
        expected = {f'{side}_{field}': imdas['routing'][side][field]
                    for side in ('sender', 'recipient') for field in ('identifier', 'domain')}
        if any(routing.get(k) != v for k, v in expected.items()):
            raise LoginError('IMDAS_TRANSPORT_CONTEXT_CHANGED')
    wire_tin = imdas['header_tin'] if imdas is not None else tin
    required = ('sender_identifier', 'sender_domain', 'recipient_identifier', 'recipient_domain', 'source_ref')
    if not all(isinstance(routing.get(k), str) and routing[k].strip() for k in required):
        raise LoginError('ONE_XML_AGREED_ROUTING_REQUIRED')
    receipt = {'attempt_ref': scope['attempt_ref'], 'approval_ref': scope['approval_ref'],
               'submission_id': scope['submission_id'], 'xml_sha256': digest,
               'message_identification': mid, 'lrn': lrn, 'route_ref': routing['source_ref']}
    if not isinstance(receipt['submission_id'], int) or receipt['submission_id'] <= 0:
        raise LoginError('ONE_XML_EXISTING_SUBMISSION_BINDING_REQUIRED')
    q = lambda name: '{%s}%s' % (NS, name)
    def request(action):
        node = element(action)
        node.append(element('Header', {'ticket': ticket, 'tin': wire_tin, 'typeOfIdentifier': 'EORI'}))
        return node
    def safe(value):
        if isinstance(value, str):
            if ticket:
                value = value.replace(ticket, '[SESSION_REDACTED]')
                value = value.replace(base64.b64encode(ticket.encode()).decode(), '[SESSION_REDACTED]')
            return '[REMOTE_XML_OMITTED]' if '<' in value and 'Envelope' in value else value
        if isinstance(value, dict):
            return {k: safe(v) for k, v in value.items()}
        if isinstance(value, list):
            return [safe(v) for v in value]
        return value
    def record(kind, facts, payload=None):
        # Payload is decoded business XML only, NEVER SOAP/Header/ticket.
        checkpoint(kind, safe(dict(receipt, **facts)), payload)
    def finish(state, **facts):
        return safe(dict(receipt, state=state, retryable=False, **facts))
    submit = request('SubmitMessage')
    metadata = ET.SubElement(submit, q('MetaData'))
    for key, value in [('Time', datetime.now(timezone.utc).isoformat()), ('Name', 'IE515'), ('Format', imdas['format'] if imdas is not None else 'application/xml')]:
        ET.SubElement(metadata, q(key)).text = value
    for name in ('Sender', 'Recipient'):
        stem = name.lower()
        ET.SubElement(metadata, q(name), {'identifier': routing[stem + '_identifier'], 'domain': routing[stem + '_domain']})
    for key, value in [('messageReference', mid), ('localReference', lrn)]:
        pair = ET.SubElement(metadata, q('OtherMetadata'))
        ET.SubElement(pair, q('Name')).text = key
        ET.SubElement(pair, q('Value')).text = value
    ET.SubElement(submit, q('Content')).text = base64.b64encode(xml_bytes).decode('ascii')
    # Required durable CAS/idempotency + audit commit. A callable alone is not
    # authorization: the API installs the scoped ManualIntent adapter.
    record('reserve_before_submit', {'state': 'RESERVED_NO_SEND_YET'}, xml_bytes)
    try:
        status, envelope = _one_xml_call('SubmitMessage', submit)
    except Exception:
        try:
            record('submit_unknown', {'state': 'UNKNOWN_DELIVERY'})
        except Exception:
            return finish('UNKNOWN_DELIVERY', recording_state='FAILED')
        return finish('UNKNOWN_DELIVERY')
    try:
        result = parse_one_xml_soap(envelope, 'SubmitMessage')
    except (ValueError, ET.ParseError):
        try:
            record('submit_unreadable', {'state': 'UNKNOWN_DELIVERY'})
        except Exception:
            return finish('UNKNOWN_DELIVERY', recording_state='FAILED')
        return finish('UNKNOWN_DELIVERY')
    docid = result.get('doc_id')
    facts = {'http_status': status, 'kind': result['kind'], 'result_code': result.get('result_code'),
             'doc_id': docid, 'fault_code': result.get('fault_code'), 'information': result.get('information', [])}
    # Audit meta must be a whitelist; descriptions/source go to protected
    # diagnostic storage via the reviewed checkpoint adapter, not audit JSON.
    try:
        record('submit_result', facts)
    except Exception:
        return finish('POST_SEND_AUDIT_FAILURE', doc_id=docid,
                      delivery_state='REPOSITORY_ACKNOWLEDGED' if docid and result.get('result_code') == '1' else 'UNKNOWN')
    if status < 200 or status >= 300 or result['kind'] != 'RESULT' or result.get('result_code') != '1':
        return finish('TRANSPORT_OR_GATEWAY_REJECTED', **facts)
    def consume(encoded, response_docid=None):
        data = decode_one_xml_content(encoded)
        diagnostic = parse_one_xml_diagnostic(data, mid)
        if not diagnostic['matched']:
            return finish('OTHER_CORRELATED_CONTENT_NOT_CLASSIFIED', doc_id=docid)
        record('document_diagnostic', {'doc_id': docid, 'response_doc_id': response_docid,
               'kind': diagnostic['kind'], 'error_count': len(diagnostic['errors'])}, data)
        return finish('DOCUMENT_REJECTED', doc_id=docid, response_doc_id=response_docid,
                      diagnostic=diagnostic)
    if result.get('technical') is not None:
        try:
            data = decode_one_xml_content(result['technical'])
            diagnostic = parse_one_xml_diagnostic(data, mid)
            if diagnostic['matched']:
                return consume(result['technical'])
            record('other_technical_content', {'doc_id': docid, 'state': 'TECHNICAL_CONTENT_NOT_BUSINESS_ACCEPTANCE'}, data)
        except (ValueError, ET.ParseError):
            return finish('TECHNICAL_CONTENT_UNLINKED_OR_INVALID', doc_id=docid)
        except Exception:
            return finish('POST_SEND_AUDIT_FAILURE', doc_id=docid)
    if not docid:
        return finish('REPOSITORY_ID_MISSING_NO_RESEND')
    listing = request('GetMessageList')
    ET.SubElement(listing, q('SearchCriteria'), {'docID': docid, 'includeRelated': 'true'})
    try:
        record('before_response_list', {'doc_id': docid})
        status, env = _one_xml_call('GetMessageList', listing)
        listed = parse_one_xml_soap(env, 'GetMessageList')
        record('response_list_result', {'doc_id': docid, 'http_status': status, 'result_code': listed.get('result_code')})
        if status != 200 or listed.get('result_code') != '1':
            return finish('RESPONSE_LIST_FAILED_NO_RESEND', doc_id=docid, http_status=status,
                          result_code=listed.get('result_code'), fault_code=listed.get('fault_code'),
                          information=listed.get('information', []))
        matches = []
        for meta in listed['response_element'].findall(q('MetaData')):
            related = one_xml_metadata_refs(meta).get('responseTo') == docid
            rid = _one_xml_text(meta, q('DocID'))
            if related and rid and rid != docid:
                matches.append(rid)
        if len(matches) != 1:
            return finish('AWAITING_RESPONSE' if not matches else 'AMBIGUOUS_RESPONSE_NO_GUESS', doc_id=docid)
        incoming = request('GetMessage')
        ET.SubElement(incoming, q('Message'), {'docID': matches[0]})
        record('before_response_get', {'doc_id': docid, 'response_doc_id': matches[0]})
        status, env = _one_xml_call('GetMessage', incoming)
        fetched = parse_one_xml_soap(env, 'GetMessage')
        record('response_get_result', {'doc_id': docid, 'response_doc_id': matches[0], 'http_status': status, 'result_code': fetched.get('result_code')})
        if status != 200 or fetched.get('result_code') != '1':
            return finish('RESPONSE_GET_FAILED_NO_RESEND', doc_id=docid, http_status=status,
                          result_code=fetched.get('result_code'), fault_code=fetched.get('fault_code'),
                          information=fetched.get('information', []))
        messages = fetched['response_element'].findall(q('Message'))
        metas = messages[0].findall(q('MetaData')) if len(messages) == 1 else []
        if len(metas) != 1 or _one_xml_text(metas[0], q('DocID'), True) != matches[0]:
            return finish('RESPONSE_DOCID_MISMATCH', doc_id=docid)
        return consume(_one_xml_text(messages[0], q('Content'), True), matches[0])
    except (ValueError, ET.ParseError):
        return finish('RESPONSE_CONTENT_UNLINKED_OR_INVALID', doc_id=docid)
    except LoginError:
        return finish('RESPONSE_READ_FAILED_NO_RESEND', doc_id=docid)
    except Exception:
        return finish('POST_SEND_AUDIT_FAILURE', doc_id=docid)


def _one_xml_call(action, body, *, _http_observer=None):
    if os.getenv('BAP_RECORD_TEST_ENABLED', '0') != '1':
        raise LoginError('ONE_XML_TEST_DISABLED')
    if action not in {'SubmitMessage', 'GetMessageList', 'GetMessage'}:
        raise LoginError('ONE_XML_OPERATION_OUT_OF_SCOPE')
    if _http_observer is None:
        return _soap_exchange(action, body, include_http_error_body=True)
    return _soap_exchange(action, body, include_http_error_body=True, _http_observer=_http_observer)
