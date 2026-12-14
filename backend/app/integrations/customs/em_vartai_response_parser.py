from __future__ import annotations

from dataclasses import dataclass
import re
from xml.etree import ElementTree as ET


_SOAP_FAULT_LOCAL_NAMES = {"Fault", "fault"}
_MSG_TYPE_RE = re.compile(r"\bIE\d{3}\b", re.IGNORECASE)
_REMOTE_ID_KEYS = {
    "MessageId",
    "messageId",
    "remoteMessageId",
    "RemoteMessageId",
    "CorrelationID",
    "correlationId",
}


@dataclass(frozen=True)
class ParsedResponse:
    is_fault: bool
    fault_code: str | None
    fault_string: str | None
    message_type: str | None
    remote_message_id: str | None


def _local_name(tag: str) -> str:
    raw = str(tag or "")
    if "}" in raw:
        return raw.split("}", 1)[1]
    return raw


def parse_response(xml: str | None) -> ParsedResponse:
    text = str(xml or "")
    if not text.strip():
        return ParsedResponse(
            is_fault=False,
            fault_code=None,
            fault_string=None,
            message_type=None,
            remote_message_id=None,
        )

    fault_code: str | None = None
    fault_string: str | None = None
    message_type: str | None = None
    remote_message_id: str | None = None
    is_fault = False

    try:
        root = ET.fromstring(text)
        for elem in root.iter():
            name = _local_name(elem.tag)
            value = (elem.text or "").strip()
            if name in _SOAP_FAULT_LOCAL_NAMES:
                is_fault = True
            if not value:
                continue
            if message_type is None:
                match = _MSG_TYPE_RE.search(value)
                if match:
                    message_type = match.group(0).upper()
            if remote_message_id is None and name in _REMOTE_ID_KEYS:
                remote_message_id = value[:256]
            lname = name.lower()
            if fault_code is None and lname in {"faultcode", "code"}:
                fault_code = value[:256]
            if fault_string is None and lname in {"faultstring", "reason", "text"}:
                fault_string = value[:512]
    except ET.ParseError:
        match = _MSG_TYPE_RE.search(text)
        if match:
            message_type = match.group(0).upper()

    if message_type is None:
        match = _MSG_TYPE_RE.search(text)
        if match:
            message_type = match.group(0).upper()

    return ParsedResponse(
        is_fault=is_fault,
        fault_code=fault_code,
        fault_string=fault_string,
        message_type=message_type,
        remote_message_id=remote_message_id,
    )



# REVIEW PROPOSAL ONLY: no caller, API or storage activation is included.
_ONE_XML_LIMIT = 1024 * 1024  # Existing BAP response budget, not a customs limit.
_BAP_NS = 'urn:esb-gateway:s2s'


def _one_xml_tree(data):
    if not isinstance(data, bytes) or not data or len(data) > _ONE_XML_LIMIT:
        raise ValueError('XML_SIZE_OR_TYPE')
    if b'<!DOCTYPE' in data.upper() or b'<!ENTITY' in data.upper() or b'\x00' in data:
        raise ValueError('XML_UNSAFE')
    return ET.fromstring(data)


def _one_xml_text(parent, name, required=False):
    if parent is None:
        if required:
            raise ValueError('XML_PARENT_MISSING')
        return None
    nodes = parent.findall(name)
    if len(nodes) > 1 or (nodes and len(nodes[0])) or (required and (not nodes or not (nodes[0].text or '').strip())):
        raise ValueError('XML_MISSING_OR_DUPLICATE_FIELD')
    return nodes[0].text if nodes else None


def one_xml_metadata_refs(metadata):
    q = lambda name: '{%s}%s' % (_BAP_NS, name)
    refs = {}
    for item in metadata.findall(q('OtherMetadata')):
        name = _one_xml_text(item, q('Name'), True)
        value = _one_xml_text(item, q('Value'), True)
        if name in refs:
            raise ValueError('DUPLICATE_OTHER_METADATA_NAME')
        refs[name] = value
    return refs


def decode_one_xml_content(text):
    import base64
    if text is None or len(text) > 2 * _ONE_XML_LIMIT:
        raise ValueError('BASE64_SIZE_OR_ABSENCE')
    data = base64.b64decode(''.join(text.split()), validate=True)
    _one_xml_tree(data)
    return data


def parse_one_xml_soap(root, operation):
    q = lambda name: '{%s}%s' % (_BAP_NS, name)
    soap = '{http://schemas.xmlsoap.org/soap/envelope/}'
    if root.tag != soap + 'Envelope':
        raise ValueError('SOAP_ENVELOPE_QNAME')
    children = list(root)
    bodies = root.findall(soap + 'Body')
    headers = root.findall(soap + 'Header')
    if (len(bodies) != 1 or len(headers) > 1 or
            any(n.tag not in {soap + 'Header', soap + 'Body'} for n in children) or
            (headers and children.index(headers[0]) > children.index(bodies[0]))):
        raise ValueError('SOAP_ENVELOPE_CHILD_SHAPE')
    body = bodies[0]
    if len(body) != 1:
        raise ValueError('SOAP_BODY_SHAPE')
    response = body[0]
    if response.tag == '{http://schemas.xmlsoap.org/soap/envelope/}Fault':
        return {'kind': 'SOAP_FAULT', 'fault_code': _one_xml_text(response, 'faultcode')}
    if response.tag != q(operation + 'Response'):
        raise ValueError('SOAP_OPERATION_MISMATCH')
    allowed = {
        'SubmitMessage': {q('Result'), q('MetaData'), q('technicalResponse')},
        'GetMessageList': {q('Result'), q('MetaData')},
        'GetMessage': {q('Result'), q('Message')},
    }
    if (operation not in allowed or not len(response) or response[0].tag != q('Result') or
            any(n.tag not in allowed[operation] for n in response)):
        raise ValueError('SOAP_RESPONSE_CHILD_SHAPE')
    results = response.findall(q('Result'))
    if len(results) != 1:
        raise ValueError('RESULT_MISSING_OR_DUPLICATE')
    result = results[0]
    code = _one_xml_text(result, q('resultCode'), True)
    info = []
    for node in result.findall(q('ResponseInformation')):
        row = {}
        for key in ('Level', 'Description', 'Source'):
            value = _one_xml_text(node, q(key), key != 'Source')
            if value is not None:
                row[key] = value
        info.append(row)
    metadata = response.findall(q('MetaData'))
    if operation != 'GetMessageList' and len(metadata) > 1:
        raise ValueError('SUBMIT_METADATA_DUPLICATE')
    docid = _one_xml_text(metadata[0], q('DocID')) if metadata and operation != 'GetMessageList' else None
    return {'kind': 'RESULT', 'result_code': code, 'information': info,
            'doc_id': docid, 'technical': _one_xml_text(response, q('technicalResponse')),
            'response_element': response}


def parse_one_xml_diagnostic(data, expected_message_identification):
    root = _one_xml_tree(data)
    kinds = {'{http://lrmuitine.lt/mdas/NACK.xsd}NACK': 'NACK',
             '{http://lrmuitine.lt/mdas/IE556.xsd}IE556': 'IE556'}
    if root.tag not in kinds:
        return {'kind': 'OTHER_MESSAGE', 'matched': False}
    kind = kinds[root.tag]
    correlation = _one_xml_text(root, 'correlationIdentifier')
    if not correlation or correlation != expected_message_identification:
        raise ValueError('CORRELATION_MISMATCH')
    errors = []
    for node in root.findall('Error'):
        fields = {}
        required = {'sequenceNumber', 'code', 'pointer' if kind == 'IE556' else 'source'}
        for name in ('sequenceNumber', 'pointer', 'code', 'reason', 'originalAttribute', 'description', 'source'):
            value = _one_xml_text(node, name, name in required)
            if value is not None:
                fields[name] = value  # Absence is not invented as false or empty.
        errors.append(fields)
    if len(errors) > 999 or (kind == 'NACK' and not errors):
        raise ValueError('ERROR_CARDINALITY')
    rejection = None
    if kind == 'IE556':
        nodes = root.findall('Declaration/Rejection')
        if len(nodes) != 1:
            raise ValueError('REJECTION_MISSING_OR_DUPLICATE')
        rejection = {}
        for name in ('businessRejectionType', 'rejectionDateAndTime', 'rejectionCode', 'rejectionReason'):
            value = _one_xml_text(nodes[0], name, name != 'rejectionReason')
            if value is not None:
                rejection[name] = value
    return {'kind': kind, 'matched': True, 'correlation_identifier': correlation,
            'errors': errors, 'rejection': rejection}
