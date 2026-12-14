from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session


def _canonical_json(value: dict[str, Any]) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def build_submission_from_record(*, db: Session, record_id: int, dataset_id: int) -> dict[str, Any]:
    record_row = db.execute(
        text(
            """
            SELECT id, client_id, record_type, status, mrn, lrn, reference_no,
                   declarant_snapshot_json, consignor_snapshot_json, consignee_snapshot_json, carrier_snapshot_json,
                   customs_office_code, procedure_code, last_message_type, last_message_at, created_at, updated_at
            FROM records
            WHERE id = :record_id
            """
        ),
        {"record_id": int(record_id)},
    ).mappings().first()
    if not record_row:
        raise HTTPException(status_code=404, detail="record_not_found")

    dataset_row = db.execute(
        text(
            """
            SELECT id, record_id, version_no, dataset_json, dataset_sha256, status, created_at, created_by_user_id
            FROM record_datasets
            WHERE id = :dataset_id AND record_id = :record_id
            """
        ),
        {"dataset_id": int(dataset_id), "record_id": int(record_id)},
    ).mappings().first()
    if not dataset_row:
        raise HTTPException(status_code=404, detail="dataset_not_found")

    dataset_status = str(dataset_row.get("status") or "")
    if dataset_status != "frozen":
        raise HTTPException(status_code=409, detail="dataset_not_frozen")

    raw_dataset = dataset_row.get("dataset_json")
    if isinstance(raw_dataset, str):
        try:
            dataset_json = json.loads(raw_dataset)
        except Exception:
            dataset_json = {}
    elif isinstance(raw_dataset, dict):
        dataset_json = raw_dataset
    else:
        dataset_json = {}

    record_snapshot: dict[str, Any] = {
        "id": int(record_row["id"]),
        "client_id": int(record_row["client_id"]),
        "record_type": str(record_row["record_type"]),
        "status": str(record_row["status"]),
        "mrn": record_row.get("mrn"),
        "lrn": record_row.get("lrn"),
        "reference_no": record_row.get("reference_no"),
        "customs_office_code": record_row.get("customs_office_code"),
        "procedure_code": record_row.get("procedure_code"),
        "last_message_type": record_row.get("last_message_type"),
        "last_message_at": record_row.get("last_message_at").isoformat() if isinstance(record_row.get("last_message_at"), datetime) else None,
        "declarant_snapshot_json": record_row.get("declarant_snapshot_json"),
        "consignor_snapshot_json": record_row.get("consignor_snapshot_json"),
        "consignee_snapshot_json": record_row.get("consignee_snapshot_json"),
        "carrier_snapshot_json": record_row.get("carrier_snapshot_json"),
    }

    submission_request: dict[str, Any] = {
        "source": "records",
        "record": record_snapshot,
        "dataset": {
            "id": int(dataset_row["id"]),
            "record_id": int(dataset_row["record_id"]),
            "version_no": int(dataset_row["version_no"]),
            "status": dataset_status,
            "sha256": str(dataset_row.get("dataset_sha256") or ""),
            "payload": dataset_json,
        },
    }
    canonical = _canonical_json(submission_request)
    submission_request["payload_hash"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    submission_request["payload_size_bytes"] = len(canonical.encode("utf-8"))
    return submission_request


def prepare_record_transport_binding(
    *, db: Session, record_id: int, dataset_id: int,
    expected_dataset_version: int, expected_dataset_sha256: str,
    actor_user_id: int, actor_client_id: int,
    bap_request_id: int, bap_client_id: int, bap_environment: str,
    represented_eori: str, xml_bytes: bytes, expected_xml_sha256: str,
    routing: dict[str, Any], operator_selected_archive: bool = False,
) -> dict[str, Any]:
    """Read-only archive binding for the common transport owner; never an Order.

    BAP identity and actor come from the existing scoped start/confirm caller,
    not an HTTP payload. This function does not authorize an action, reserve
    an attempt, validate XSD/business rules, consume a ticket or call transport.
    Its binding must be revalidated and durably claimed by that caller before
    using the existing authenticated transport. It cannot replace that claim.
    """
    import re
    import xml.etree.ElementTree as ET

    def stop(code: str, status: int = 409):
        raise HTTPException(status_code=status, detail=code)

    if type(actor_user_id) is not int or actor_user_id <= 0 or type(bap_request_id) is not int or bap_request_id <= 0:
        stop('RECORD_TRANSPORT_SCOPED_IDENTITY_REQUIRED', 403)
    if actor_client_id != bap_client_id or bap_environment != 'test' or not represented_eori:
        stop('RECORD_TRANSPORT_BAP_SCOPE_MISMATCH', 403)
    lock = ' FOR UPDATE' if db.get_bind().dialect.name == 'postgresql' else ''
    rr = db.execute(text('SELECT id,client_id,record_type,lrn,is_archived FROM records WHERE id=:rid'+lock), {'rid':record_id}).mappings().first()
    ds = db.execute(text('SELECT id,record_id,version_no,dataset_json,dataset_sha256,status FROM record_datasets WHERE id=:did'+lock), {'did':dataset_id}).mappings().first()
    if rr is None or ds is None or ds['record_id'] != record_id:
        stop('RECORD_TRANSPORT_SOURCE_NOT_FOUND', 404)
    if rr['is_archived'] and not operator_selected_archive:
        stop('RECORD_TRANSPORT_ARCHIVED')
    data = json.loads(ds['dataset_json']) if isinstance(ds['dataset_json'],str) else ds['dataset_json']
    if ds['dataset_sha256'] != expected_dataset_sha256:
        stop('RECORD_TRANSPORT_DATASET_HASH_MISMATCH')
    snapshot = {'record':dict(rr), 'dataset':{**dict(ds),'payload':data},
                'payload_hash':hashlib.sha256(_canonical_json({'record':dict(rr),'dataset':{**dict(ds),'dataset_json':data}}).encode()).hexdigest()}
    record, dataset = snapshot['record'], snapshot['dataset']
    if record['client_id'] != actor_client_id:
        stop('RECORD_TRANSPORT_CLIENT_SCOPE_MISMATCH', 403)
    if record['record_type'] != 'EX' or dataset['version_no'] != expected_dataset_version:
        stop('RECORD_TRANSPORT_SOURCE_VERSION_MISMATCH')
    if not isinstance(xml_bytes, bytes) or not 0 < len(xml_bytes) <= 1_048_576 or not re.fullmatch('[0-9a-f]{64}', expected_xml_sha256 or ''):
        stop('RECORD_TRANSPORT_EXACT_XML_REQUIRED', 422)
    if hashlib.sha256(xml_bytes).hexdigest() != expected_xml_sha256:
        stop('RECORD_TRANSPORT_XML_HASH_MISMATCH')
    if b'<!' in xml_bytes or b'\x00' in xml_bytes:
        stop('RECORD_TRANSPORT_XML_UNSUPPORTED', 422)
    try:
        xml = ET.fromstring(xml_bytes)
    except ET.ParseError:
        stop('RECORD_TRANSPORT_XML_INVALID', 422)
    if xml.tag != '{http://lrmuitine.lt/mdas/IE515.xsd}IE515' or xml.attrib:
        stop('RECORD_TRANSPORT_IE515_REQUIRED', 422)
    expected_tags = {'messageSender', 'preparationDateAndTime', 'messageIdentification', 'Declaration'}
    if len(xml) != 4 or {node.tag for node in xml} != expected_tags:
        stop('RECORD_TRANSPORT_ENVELOPE_MISMATCH', 422)
    declaration = xml.find('Declaration')
    lrn = declaration.findtext('lrn')
    mid = xml.findtext('messageIdentification')
    sender_path = xml.findtext('messageSender')
    if not lrn or lrn != record['lrn'] or not mid:
        stop('RECORD_TRANSPORT_DOCUMENT_IDENTITY_MISMATCH')
    roles = {'/IE515/Declaration/Declarant/identificationNumber': 'Declarant', '/IE515/Declaration/Representative/identificationNumber': 'Representative'}
    if sender_path not in roles or (not operator_selected_archive and declaration.findtext(roles[sender_path] + '/identificationNumber') != represented_eori):
        stop('RECORD_TRANSPORT_REPRESENTED_IDENTITY_MISMATCH', 403)
    metadata = dataset['payload'].get('metadata', {})
    tree = metadata.get('declaration_template')
    if metadata.get('customs_form_id') != 'ex-ie515-3.10' or not isinstance(tree, dict) or tree.get('tag') != 'Declaration':
        stop('RECORD_TRANSPORT_SAVED_IE515_TREE_REQUIRED', 422)

    def leaves(node, path='', xml_node=False, depth=0):
        if depth > 64:
            stop('RECORD_TRANSPORT_TREE_TOO_DEEP', 422)
        children = list(node) if xml_node else node.get('children', [])
        if not children:
            return {path: (node.text or '') if xml_node else node.get('text', '')}
        out, counts = {}, {}
        for child in children:
            tag = child.tag if xml_node else child.get('tag')
            if not isinstance(tag, str) or (xml_node and (child.attrib or '{' in tag)):
                stop('RECORD_TRANSPORT_TREE_UNSUPPORTED', 422)
            counts[tag] = counts.get(tag, 0) + 1
            out.update(leaves(child, path + '/' + tag + '[' + str(counts[tag]) + ']', xml_node, depth + 1))
        return out

    saved_leaves = leaves(tree)
    actual_leaves = leaves(declaration, xml_node=True)
    if '/lrn[1]' in saved_leaves:
        stop('RECORD_TRANSPORT_SAVED_SYSTEM_LRN_UNSUPPORTED', 422)
    if actual_leaves.pop('/lrn[1]', None) != record['lrn'] or actual_leaves != saved_leaves:
        stop('RECORD_TRANSPORT_XML_SAVED_FIELDS_MISMATCH')
    expected_route_keys={'sender','recipient'} if operator_selected_archive else {'sender','recipient','agreement_ref','agreement_sha256'}
    if not isinstance(routing, dict) or set(routing) != expected_route_keys:
        stop('RECORD_TRANSPORT_ROUTING_SOURCE_REQUIRED', 422)
    if operator_selected_archive and len(json.dumps(routing, ensure_ascii=False).encode('utf8')) > 16_384:
        stop('RECORD_TRANSPORT_ROUTING_CONTEXT_TOO_LARGE', 422)
    for side in ['sender', 'recipient']:
        party = routing[side]
        if not isinstance(party, dict) or set(party) != {'identifier', 'domain'} or any(not isinstance(v, str) or not v or (not operator_selected_archive and len(v) > 35) or v != v.strip() for v in party.values()):
            stop('RECORD_TRANSPORT_ROUTING_SOURCE_REQUIRED', 422)
    if not operator_selected_archive and (not isinstance(routing['agreement_ref'], str) or not routing['agreement_ref'].strip() or routing['agreement_ref'] != routing['agreement_ref'].strip() or not re.fullmatch('[0-9a-f]{64}', routing['agreement_sha256'] or '')):
        stop('RECORD_TRANSPORT_ROUTING_SOURCE_REQUIRED', 422)
    binding = dict(source='records', record_id=record_id, dataset_id=dataset_id,
        dataset_version=expected_dataset_version, dataset_snapshot_sha256=snapshot['payload_hash'],
        dataset_sha256=expected_dataset_sha256, actor_user_id=actor_user_id,
        client_id=actor_client_id, bap_request_id=bap_request_id, environment='test',
        endpoint='https://s2s-tst.lrmuitine.lt/ws/egtwSSO:EgtwS2SWS_v1r0',
        represented_eori=represented_eori, xml_sha256=expected_xml_sha256,
        xml_size_bytes=len(xml_bytes), lrn=lrn, message_id=mid, routing=json.loads(_canonical_json(routing)))
    return {'binding': binding, 'binding_sha256': hashlib.sha256(_canonical_json(binding).encode('utf8')).hexdigest(),
            'preserved_leaf_count': len(saved_leaves), 'ready_for_submission': False,
            'xsd_checked': False, 'business_rules_checked': False, 'durable_claim_performed': False}
