"""Runtime export boundaries; incomplete drafts and historical reads stay usable."""
import json
import re
from html import unescape

from fastapi import HTTPException
from sqlalchemy import text

from app.services.exporter_archive import require_exporter


def reject_unbound_export():
    """Legacy IE513/file/upload flows have no verified archive-to-XML mapping.

    Never infer that mapping from an Order's client, broker contract, seller,
    or an arbitrary uploaded XML. A reviewed canonical EX form is required.
    """
    raise HTTPException(409, {"reason": "exporter_archive_not_ready",
                              "blockers": ["exporter_archive_binding_required"],
                              "message": "Eksportas blokuojamas: šis veiksmas nesusietas su patvirtintu eksportuotojo archyvu. Naudokite išsaugotos EX deklaracijos pateikimo veiksmą."})


def require_record_exporter(db, record, dataset):
    if str(record.get("record_type") or "").upper() != "EX":
        return None
    if isinstance(dataset, str):
        try:
            dataset = json.loads(dataset)
        except (TypeError, ValueError):
            dataset = None
    return require_exporter(db, int(record["client_id"]), dataset)


def require_saved_record_exporter(db, record_id, dataset_id, client_id):
    """Use the exact immutable dataset of a pending transport, never latest."""
    row = db.execute(text("SELECT r.client_id,r.record_type,d.dataset_json "
                          "FROM records r JOIN record_datasets d ON d.record_id=r.id "
                          "WHERE r.id=:rid AND d.id=:did AND r.client_id=:cid"),
                     {"rid": record_id, "did": dataset_id, "cid": client_id}).mappings().first()
    if row is None:
        raise HTTPException(404, "record_dataset_not_found")
    return require_record_exporter(db, row, row["dataset_json"])


def identified_export_xml(body):
    """Recognize explicit IE513/IE515 XML and named SOAP SubmitMessage only.

    No network/XML parser, entity expansion, decoding opaque attachments, or
    inference about other customs message types. Escaped XML is recognized too.
    """
    if not isinstance(body, str):
        return False
    value = unescape(body)
    prefix = r'(?:[\w.-]+:)?'
    if re.search(r'<' + prefix + r'IE51[35](?=[\s/>])', value, re.IGNORECASE):
        return True
    return bool(re.search(r'<' + prefix + r'SubmitMessage(?=[\s/>])', value, re.IGNORECASE)
        and re.search(r'<' + prefix + r'(?:Name|MessageType)(?:\s[^>]*)?>\s*IE51[35]\s*</', value, re.IGNORECASE))


def require_agent_exporter(db, record, dataset, payload):
    """Generic HTTP bodies are not bound to the selected EX XML artifact.

    A bodyless GET remains an inspection action. For writes, even a confirmed
    exporter cannot authorize arbitrary XML/body bytes: use the existing bound
    Records transport instead. No existing job is rewritten or auto-cancelled.
    """
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except (TypeError, ValueError):
            payload = None
    payload = payload if isinstance(payload, dict) else {}
    method = str(payload.get('method') or payload.get('request_method') or 'POST').strip().upper()
    body = payload.get('body') if payload.get('body') is not None else payload.get('request_body')
    if identified_export_xml(body):
        reject_unbound_export()
    if str(record.get('record_type') or '').upper() != 'EX':
        return
    if method == 'GET' and body in (None, ''):
        return
    # There is no artifact binding here, regardless of the current MT state.
    # Reject before party locks so skipped queue entries accumulate no locks.
    reject_unbound_export()


def require_agent_job_exporter(db, job):
    row = db.execute(text('SELECT r.client_id,r.record_type,d.dataset_json '
        'FROM records r JOIN record_submissions s ON s.record_id=r.id '
        'JOIN record_datasets d ON d.record_id=r.id AND d.id=s.dataset_id '
        'WHERE r.id=:rid AND s.id=:sid AND d.id=:did AND r.client_id=:cid'),
        {'rid': job['record_id'], 'sid': job['submission_id'],
         'did': job['dataset_id'], 'cid': job['client_id']}).mappings().first()
    if row is None:
        raise HTTPException(409, 'agent_job_source_changed')
    require_agent_exporter(db, row, row['dataset_json'], job.get('payload_json'))
