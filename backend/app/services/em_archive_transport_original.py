"""Archive an explicitly selected, verified stored TEST transport response.

This is a byte-preserving copy, not a new customs response, send, poll, retry,
status decision, or assertion about production/legal acceptance. No discovery by
LRN, hash, directory scan or message type is performed. Only the existing strict
Records TEST binding and a correlated inbound NACK are supported.
"""
import hashlib
import json
from pathlib import Path
import re
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.domain.submissions.order_submission_messages_repo import _backend_root, _messages_base_dir
from app.integrations.customs.em_vartai_response_parser import parse_one_xml_diagnostic
from app.services.em_archive_ingest import SOURCE, _canonical, _registry_ready, register_archive_original
from app.services.em_archive_scanner import configured_scanner
from app.services import em_message_originals as reader

SCOPE = "record_ie515_test_v1"
SHA = re.compile(r"[0-9a-f]{64}\Z")


def _ids(*values):
    if any(not isinstance(value, int) or isinstance(value, bool) or value <= 0 for value in values):
        raise HTTPException(422, "archive_transport_identity_invalid")


def _object(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (ValueError, TypeError):
            return {}
    return value if isinstance(value, dict) else {}


def _database_identity(db):
    if db.get_bind().dialect.name != "postgresql":
        raise HTTPException(503, "archive_transport_database_identity_unavailable")
    row = db.execute(text("""SELECT (pg_catalog.pg_control_system()).system_identifier::text AS system_identifier,
        d.oid::bigint AS database_oid,n.oid::bigint AS schema_oid,current_database() AS database,
        current_schema() AS schema FROM pg_catalog.pg_database d,pg_catalog.pg_namespace n
        WHERE d.datname=current_database() AND n.nspname=current_schema()""")).mappings().one()
    return dict(row)


def _staff_client(db, actor_id):
    row = db.execute(text("SELECT u.client_id,u.is_active,r.name FROM users u JOIN roles r ON r.id=u.role_id WHERE u.id=:uid"), {"uid": actor_id}).mappings().first()
    if not row or not row["is_active"] or row["name"] not in {"admin", "manager"}:
        raise HTTPException(403, "staff_session_required")
    return row["client_id"]


def _source(db, *, actor_id, record_id, submission_id, source_message_id, lock=False):
    _ids(actor_id, record_id, submission_id, source_message_id)
    cid = _staff_client(db, actor_id)
    suffix = " FOR UPDATE OF r,rs,d,t,m" if lock and db.get_bind().dialect.name == "postgresql" else ""
    row = db.execute(text("""SELECT r.id AS record_id,r.client_id,
        rs.id AS record_submission_id,rs.dataset_id,t.id AS submission_id,t.record_submission_id AS transport_record_submission_id,
        t.order_id,t.transport,t.status,t.sha256 AS outgoing_sha256,t.last_result_json,
        m.id AS source_message_id,m.direction,m.system,m.message_type,m.remote_message_id,
        m.payload_content_type,m.payload_sha256,m.payload_size_bytes,m.payload_path,
        m.summary_json AS message_summary,m.created_at AS original_created_at
        FROM records r JOIN record_submissions rs ON rs.record_id=r.id
        JOIN record_datasets d ON d.id=rs.dataset_id AND d.record_id=r.id
        JOIN order_submissions t ON t.record_submission_id=rs.id
        JOIN order_submission_messages m ON m.order_submission_id=t.id
        WHERE r.id=:rid AND r.client_id=:cid AND r.record_type='EX'
        AND t.id=:sid AND m.id=:mid""" + suffix), {"rid": record_id,"cid": cid,"sid": submission_id,"mid": source_message_id}).mappings().first()
    if not row:
        raise HTTPException(404, "archive_transport_message_not_found")
    row = dict(row)
    if row["order_id"] is not None or row["transport"] != "direct_emvartai" or row["direction"] != "inbound" or row["system"] != "em_vartai":
        raise HTTPException(409, "archive_transport_source_unsupported")
    state = _object(_object(row["last_result_json"]).get(SCOPE))
    summary = _object(row["message_summary"])
    if summary.get("scope") != SCOPE or summary.get("binding_sha256") != state.get("binding_sha256"):
        raise HTTPException(409, "archive_transport_binding_unverified")
    # The existing read-only projection verifies the precise Records/dataset/
    # actor/TEST/XML binding. Importing this module does not start a runtime job.
    from app.api.admin.em_journal import state_view
    projected = state_view(SimpleNamespace(id=submission_id, record_submission_id=row["record_submission_id"],
                          last_result_json=_object(row["last_result_json"]),sha256=row["outgoing_sha256"],status=row["status"]),
                           {}, {"id": record_id,"client_id": cid}, row["dataset_id"])
    if projected.get("binding") != "coherent":
        raise HTTPException(409, "archive_transport_binding_unverified")
    size, sha = row["payload_size_bytes"], row["payload_sha256"]
    if not isinstance(size, int) or isinstance(size, bool) or not 0 < size <= reader.MAX_XML_BYTES or not isinstance(sha, str) or not SHA.fullmatch(sha):
        raise HTTPException(409, "archive_transport_payload_unverified")
    if row["payload_content_type"] not in {"application/xml", "text/xml"}:
        raise HTTPException(415, "archive_transport_type_unsupported")
    path = row["payload_path"]
    if not isinstance(path, str) or not path or "\\" in path or ".." in Path(path).parts:
        raise HTTPException(409, "archive_transport_location_invalid")
    root = _messages_base_dir().resolve()
    absolute = Path(path) if Path(path).is_absolute() else _backend_root() / path
    try:
        parts = absolute.relative_to(root).parts
    except ValueError:
        raise HTTPException(409, "archive_transport_location_invalid") from None
    if len(parts) != 2 or parts[0] != str(submission_id) or not re.fullmatch(str(source_message_id) + r"(?:\.[0-9a-f]{32})?\.xml", parts[1]):
        raise HTTPException(409, "archive_transport_location_invalid")
    data = reader._read_bounded(root, list(parts), size)
    if hashlib.sha256(data).hexdigest() != sha:
        raise HTTPException(409, "archive_transport_payload_changed")
    if reader._media_type(data) != "application/xml":
        raise HTTPException(415, "archive_transport_type_unsupported")
    try:
        diagnostic = parse_one_xml_diagnostic(data, _object(state.get("binding")).get("message_identification"))
    except (ValueError, TypeError):
        raise HTTPException(409, "archive_transport_correlation_unverified") from None
    if not diagnostic.get("matched") or diagnostic.get("kind") != "NACK" or row["message_type"] != "NACK":
        raise HTTPException(409, "archive_transport_correlation_unverified")
    identity = _database_identity(db)
    received = row["original_created_at"]
    received = received.isoformat() if hasattr(received, "isoformat") else received
    if not isinstance(received, str) or not received or len(received) > 80:
        raise HTTPException(409, "archive_transport_metadata_unverified")
    remote_id = row["remote_message_id"]
    if not isinstance(remote_id, str) or not remote_id or len(remote_id) > 1024:
        raise HTTPException(409, "archive_transport_metadata_unverified")
    proof = {"version": 1,"source_kind": "transport_copy","environment": "TEST", "client_id": cid,
             "database_identity": identity,"record_id": record_id,"record_submission_id": row["record_submission_id"],
             "dataset_id": row["dataset_id"],"submission_id": submission_id,"source_message_id": source_message_id,
             "binding_sha256": state["binding_sha256"],"source_scope": SCOPE,"original_direction": row["direction"],
             "original_message_type": row["message_type"],"original_created_at": received,"remote_message_id": remote_id,
             "original_media_type": row["payload_content_type"],"sha256": sha,"size_bytes": size,
             "source_path_sha256": hashlib.sha256(path.encode()).hexdigest()}
    return proof, data


def _identity(proof):
    db = proof["database_identity"]
    return (f"pg:{db['system_identifier']}:{db['database_oid']}:{db['schema_oid']}:"
            f"record:{proof['record_id']}:rs:{proof['record_submission_id']}:"
            f"transport:{proof['submission_id']}:message:{proof['source_message_id']}")


def _dto(proof, result, replayed):
    return {"record_id": proof["record_id"],"submission_id": proof["submission_id"],
            "source_message_id": proof["source_message_id"],"archive_message_id": result["message_id"],
            "sha256": proof["sha256"],"replayed": replayed,"environment": "TEST",
            "provenance": "server_bound_transport_copy"}


def archive_transport_original(db, *, actor_id, record_id, submission_id, source_message_id,
                               root, request=None, scanner=None):
    """Explicit POST operation. Owns/commits one dedicated clean writer Session."""
    if db.in_transaction() or db.new or db.dirty or db.deleted:
        raise HTTPException(409, "archive_clean_session_required")
    with Session(bind=db.get_bind()) as pre_read:
        proof, data = _source(pre_read, actor_id=actor_id,record_id=record_id,
                              submission_id=submission_id,source_message_id=source_message_id)
    def verified(writer, cid, rid):
        current, current_bytes = _source(writer,actor_id=actor_id,record_id=rid,
                          submission_id=submission_id,source_message_id=source_message_id,lock=True)
        if current["client_id"] != cid or current != proof or current_bytes != data:
            raise HTTPException(409, "archive_transport_source_changed")
        return current
    result = register_archive_original(db,actor_id=actor_id,record_id=record_id,direction="incoming",
                 message_type=proof["original_message_type"],source_identity=_identity(proof),
                 filename=f"transport-{submission_id}-message-{source_message_id}.xml",data=data,root=root,
                 request=request,scanner=scanner or configured_scanner(),
                 _verified_source_receipt=proof,_verified_source_callback=verified)
    return _dto(proof,result,result["replayed"])


def lookup_transport_original(db, *, actor_id, record_id, submission_id, source_message_id):
    """Read-only exact lookup. Never registers/scans/audits or alters reading marks."""
    proof, data = _source(db,actor_id=actor_id,record_id=record_id,
                         submission_id=submission_id,source_message_id=source_message_id)
    _registry_ready(db)
    identity_sha = hashlib.sha256(_identity(proof).encode()).hexdigest()
    token = hashlib.sha256(_canonical([SOURCE,proof["client_id"],identity_sha]).encode()).hexdigest()[:32]
    row = db.execute(text("SELECT source,client_id,upload_options,extraction FROM document_ingests WHERE token=:token"), {"token": token}).mappings().first()
    if row is None:
        return None
    options, result = _object(row["upload_options"]), _object(row["extraction"])
    receipt = _object(options.get("archive_registration"))
    if (row["source"] != SOURCE or row["client_id"] != proof["client_id"] or receipt.get("verified_source") != proof
        or receipt.get("source_identity_sha256") != identity_sha or receipt.get("sha256") != proof["sha256"]
        or receipt.get("provenance") != "verified_stored_transport_copy_TEST"
        or options.get("request_sha256") != hashlib.sha256(_canonical(receipt).encode()).hexdigest()
        or result.get("token") != token or result.get("record_id") != record_id):
        raise HTTPException(409, "archive_transport_receipt_unverified")
    mid = result.get("message_id")
    if not isinstance(mid,int) or isinstance(mid,bool) or mid <= 0:
        raise HTTPException(409, "archive_transport_receipt_unverified")
    original = reader.read_original(db,proof["client_id"],actor_id,record_id,mid)
    import base64
    if original["sha256"] != proof["sha256"] or base64.b64decode(original["content_base64"]) != data:
        raise HTTPException(409, "archive_transport_copy_changed")
    return _dto(proof,result,True)
