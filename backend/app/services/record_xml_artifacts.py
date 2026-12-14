"""Immutable, version-bound EX XML documents. No signing or network actions."""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import uuid

from fastapi import HTTPException
from sqlalchemy import event, text

from app.domain.submissions import order_submission_messages_repo as blobs
from app.services.ie515_export import build_ie515_export, check_ie515_document

VALID = 'STORED_XSD_VALID'
STORED = {VALID, 'STORED_XSD_INVALID', 'STORED_XSD_UNAVAILABLE'}


def canonical(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()


def xml_filename(lrn):
    # Preserve the actual LRN verbatim; never repair a path/header injection.
    if not isinstance(lrn, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,34}', lrn):
        raise HTTPException(422, 'ARCHIVE_XML_LRN_FILENAME_INVALID')
    return lrn + '.xml'


def _root():
    return blobs._backend_root() / 'storage' / 'runtime' / 'archive-xml'


def _discard(items):
    root = _root().resolve()
    for item in items:
        p = item.path
        try:
            info = p.lstat()
        except FileNotFoundError:
            continue
        blobs._safe_directory(p.parent)
        if (p.is_symlink() or not p.resolve().is_relative_to(root) or
                (info.st_dev, info.st_ino) != (item.device, item.inode) or
                sha256(p.read_bytes()).hexdigest() != item.sha256):
            raise ValueError('ARCHIVE_XML_OWNERSHIP_CHANGED')
        p.unlink()
        blobs._sync_directory(p.parent)


def _track(db, owned):
    # A failed/uncertain outer commit must retain published files: deleting
    # them could destroy an artifact whose database commit actually succeeded.
    key = '_archive_xml_publication'
    if key not in db.info:
        db.info[key] = {'owned': [], 'commit_attempted': False}
        def before_commit(session):
            if not session.in_nested_transaction():
                session.info[key]['commit_attempted'] = True
        def after_commit(session):
            if not session.in_nested_transaction():
                session.info[key] = {'owned': [], 'commit_attempted': False}
        def after_rollback(session):
            state = session.info.get(key, {})
            if not session.in_nested_transaction() and not state.get('commit_attempted'):
                _discard(state.get('owned', []))
                session.info[key] = {'owned': [], 'commit_attempted': False}
        def after_end(session, transaction):
            state = session.info.get(key, {})
            if transaction.parent is None and not state.get('commit_attempted') and state.get('owned'):
                _discard(state['owned'])
                session.info[key] = {'owned': [], 'commit_attempted': False}
        event.listen(db, 'before_commit', before_commit)
        event.listen(db, 'after_commit', after_commit)
        event.listen(db, 'after_rollback', after_rollback)
        event.listen(db, 'after_transaction_end', after_end)
    db.info[key]['owned'].extend(owned)


def _publish(record_id, dataset_id, data, owned):
    root = _root().absolute()
    blobs._safe_directory(root)
    root.mkdir(parents=True, exist_ok=True)
    blobs._safe_directory(root)
    directory = root / str(record_id) / str(dataset_id)
    directory.mkdir(parents=True, exist_ok=True)
    blobs._safe_directory(directory)
    for parent in [root.parent, root, directory.parent, directory]:
        blobs._sync_directory(parent)
    final = directory / (uuid.uuid4().hex + '.xml')
    part = final.with_suffix('.part')
    fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    info = os.fstat(fd)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data); stream.flush(); os.fsync(stream.fileno())
        os.link(part, final, follow_symlinks=False)
        published = final.lstat()
        owned.append(blobs.OwnedPayload(final, sha256(data).hexdigest(), published.st_dev, published.st_ino))
        part.unlink()
        blobs._sync_directory(directory)
    finally:
        try:
            current = part.lstat()
        except FileNotFoundError:
            current = None
        if current and (current.st_dev, current.st_ino) == (info.st_dev, info.st_ino):
            part.unlink()
    return final.relative_to(blobs._backend_root().absolute()).as_posix()


def _source(db, record_id, dataset_id=None, lock=False):
    suffix = ' FOR UPDATE' if lock and db.get_bind().dialect.name == 'postgresql' else ''
    record = db.execute(text('SELECT id,client_id,record_type,lrn,status,mrn,is_archived FROM records WHERE id=:rid' + suffix), {'rid': record_id}).mappings().first()
    if record is None:
        raise HTTPException(404, 'record_not_found')
    query = 'SELECT id,record_id,version_no,dataset_json,dataset_sha256,status FROM record_datasets WHERE record_id=:rid'
    params = {'rid': record_id}
    if dataset_id is not None:
        query += ' AND id=:did'; params['did'] = dataset_id
    row = db.execute(text(query + ' ORDER BY version_no DESC LIMIT 1' + suffix), params).mappings().first()
    if row is None:
        raise HTTPException(404, 'dataset_not_found')
    payload = json.loads(row['dataset_json']) if isinstance(row['dataset_json'], str) else row['dataset_json']
    binding = dict(record_id=record['id'], client_id=record['client_id'], record_type=record['record_type'],
                   lrn=record['lrn'], dataset_id=row['id'], dataset_version=row['version_no'],
                   dataset_sha256=row['dataset_sha256'], payload=payload)
    return dict(record), dict(row), payload, canonical(binding)


def _row(db, dataset_id):
    return db.execute(text('SELECT * FROM record_dataset_xml_artifacts WHERE dataset_id=:did'), {'did': dataset_id}).mappings().first()


def describe(db, dataset_id):
    row = _row(db, dataset_id)
    if row is None:
        return {'status': 'NOT_CREATED', 'ready_for_test_transport': False,
                'reason': 'Šiai versijai XML dar nesukurtas. Išsaugokite formą arba aiškiai parenkite šios versijos XML.'}
    validation = row['xsd_json']
    if isinstance(validation, str): validation = json.loads(validation)
    transport_ready = row['status'] == VALID and 0 < (row['xml_size_bytes'] or 0) <= 1_048_576
    reason = row['reason']
    if row['status'] == VALID and not transport_ready:
        reason = 'XML išsaugotas, bet viršija šio TEST siuntimo dydžio ribą.'
    return dict(artifact_id=row['dataset_id'], record_id=row['record_id'], dataset_id=row['dataset_id'],
                dataset_version=row['dataset_version'], dataset_sha256=row['dataset_sha256'],
                source_snapshot_sha256=row['source_snapshot_sha256'], xml_sha256=row['xml_sha256'],
                xml_size_bytes=row['xml_size_bytes'], download_filename=row['download_filename'],
                sender_role=row['sender_role'], status=row['status'], reason=reason,
                xsd_validation=validation, ready_for_test_transport=transport_ready,
                manual_send_available=row['status'] in STORED and 0 < (row['xml_size_bytes'] or 0) <= 1_048_576,
                business_rules_checked=False, customs_accepted=False)


def persist_for_save(db, record_id, user_id, *, dataset_id=None, sender_role=None, expected_dataset_sha256=None, require_current=False):
    """Called before the existing save audit/commit; never commits itself.

    Unsupported/incomplete forms remain saved. A failed artifact cannot be
    reported as ready, and an already published version is never overwritten.
    """
    connection = db.connection()
    if connection.dialect.name == 'sqlite' and not connection.connection.driver_connection.in_transaction:
        connection.exec_driver_sql('BEGIN')
    record, dataset, payload, snapshot = _source(db, record_id, dataset_id, lock=True)
    if require_current:
        latest = db.execute(text('SELECT id FROM record_datasets WHERE record_id=:rid ORDER BY version_no DESC LIMIT 1'), {'rid':record_id}).scalar_one()
        if latest != dataset['id'] or record['is_archived'] or record['mrn'] or record['status'] != 'draft':
            raise HTTPException(409, 'ARCHIVE_XML_CURRENT_VERSION_CHANGED')
    if expected_dataset_sha256 is not None and dataset['dataset_sha256'] != expected_dataset_sha256:
        raise HTTPException(409, 'ARCHIVE_XML_SOURCE_CHANGED')
    meta = payload.get('metadata', {}) if isinstance(payload, dict) else {}
    if record['record_type'] != 'EX' or meta.get('customs_form_id') != 'ex-ie515-3.10':
        return dict(status='UNSUPPORTED_FORM', ready_for_test_transport=False,
                    reason='Šiam blankui pilno XML generatorius dar neprijungtas.')
    existing = _row(db, dataset['id'])
    role = sender_role if sender_role is not None else meta.get('xml_sender_role')
    if existing:
        if existing['source_snapshot_sha256'] != snapshot or existing['dataset_sha256'] != dataset['dataset_sha256']:
            raise HTTPException(409, 'ARCHIVE_XML_SOURCE_CHANGED')
        if existing['status'] in STORED:
            if role is not None and role != existing['sender_role']:
                raise HTTPException(409, 'ARCHIVE_XML_IMMUTABLE_SENDER_CHANGED')
            return describe(db, dataset['id'])
    if role is None:
        # Only an unambiguous saved party can select itself. Two populated
        # parties require the operator's explicit saved choice.
        tree = meta.get('declaration_template', {})
        available = []
        for candidate, tag in [('declarant', 'Declarant'), ('representative', 'Representative')]:
            parties = [n for n in tree.get('children', []) if n.get('tag') == tag]
            ids = [n.get('text', '') for p in parties for n in p.get('children', []) if n.get('tag') == 'identificationNumber']
            if len(parties) == 1 and len(ids) == 1 and ids[0].strip(): available.append(candidate)
        if len(available) == 1: role = available[0]
    params = dict(did=dataset['id'], rid=record_id, version=dataset['version_no'], ds=dataset['dataset_sha256'],
                  snapshot=snapshot, role=role, filename=None, state='GENERATION_FAILED', reason=None,
                  document=None, sha=None, size=None, envelope='{}', xsd='{}', uid=user_id,
                  at=datetime.now(timezone.utc))
    if role not in ('declarant', 'representative'):
        params.update(state='SENDER_ROLE_REQUIRED', reason='Juodraštis išsaugotas. Pasirinkite XML siuntėją: deklarantą arba atstovą.')
    else:
        owned = []
        try:
            from app.services.exporter_gate import require_record_exporter
            require_record_exporter(db, record, payload)
            params['filename'] = xml_filename(record['lrn'])
            built = build_ie515_export(record['record_type'], payload, record['lrn'], role)
            data = built['xml_text'].encode('utf-8')
            check = check_ie515_document(built['xml_text'])
            params.update(sha=sha256(data).hexdigest(), size=len(data), envelope=json.dumps(built['envelope']), xsd=json.dumps(check))
            # Real savepoint: storage/document failure must not discard the
            # already accepted form/version changes in the outer transaction.
            with db.begin_nested():
                key = _publish(record_id, dataset['id'], data, owned)
                params['document'] = db.execute(text('''INSERT INTO documents(client_id,filename_original,mime,size_bytes,sha256,storage_key,source,uploaded_by_user_id,uploaded_at)
                    VALUES(:cid,:name,'application/xml',:size,:sha,:key,'generated_archive_xml',:uid,:at) RETURNING id'''),
                    dict(cid=record['client_id'], name=params['filename'], size=len(data), sha=params['sha'], key=key, uid=user_id, at=params['at'])).scalar_one()
                db.execute(text("INSERT INTO record_documents(record_id,document_id,link_type) VALUES(:rid,:doc,'version_xml')"), dict(rid=record_id, doc=params['document']))
            _track(db, owned)
            params['state'] = VALID if check.get('checked') is True and check.get('valid') is True and check.get('scope') == 'IE515_FULL_DOCUMENT' else ('STORED_XSD_INVALID' if check.get('checked') is True else 'STORED_XSD_UNAVAILABLE')
            params['reason'] = None if params['state'] == VALID else 'Juodraštis ir XML išsaugoti. XSD tinkamumas nepatvirtintas; siųsti negalima.'
        except HTTPException as exc:
            params.update(state='GENERATION_FAILED', reason=str(exc.detail)[:500], document=None, sha=None, size=None)
        except Exception:
            # No raw exception, XML contents or filesystem path in public error.
            params.update(state='STORAGE_OR_GENERATION_FAILED', reason='Juodraštis išsaugotas, bet XML paruošti ar patvariai išsaugoti nepavyko. Ši versija siuntimui neparuošta.', document=None, sha=None, size=None)
        if params['document'] is None and owned:
            try: _discard(owned)
            except Exception: pass  # Never delete a foreign/changed file; no READY row points to it.
    json_value = (lambda name: f'CAST(:{name} AS JSONB)') if db.get_bind().dialect.name == 'postgresql' else (lambda name: ':'+name)
    db.execute(text(f'''INSERT INTO record_dataset_xml_artifacts(dataset_id,record_id,dataset_version,dataset_sha256,source_snapshot_sha256,sender_role,status,reason,document_id,xml_sha256,xml_size_bytes,download_filename,envelope_json,xsd_json,created_by_user_id,created_at)
        VALUES(:did,:rid,:version,:ds,:snapshot,:role,:state,:reason,:document,:sha,:size,:filename,{json_value('envelope')},{json_value('xsd')},:uid,:at)
        ON CONFLICT(dataset_id) DO UPDATE SET sender_role=excluded.sender_role,status=excluded.status,reason=excluded.reason,document_id=excluded.document_id,xml_sha256=excluded.xml_sha256,xml_size_bytes=excluded.xml_size_bytes,download_filename=excluded.download_filename,envelope_json=excluded.envelope_json,xsd_json=excluded.xsd_json
        WHERE record_dataset_xml_artifacts.document_id IS NULL'''), params)
    return describe(db, dataset['id'])


def load_bytes(db, record_id, dataset_id, actor_client_id, *, require_current=False, for_manual_submission=False,
               expected_dataset_sha256=None, expected_xml_sha256=None, allow_staff_scope=False):
    record, dataset, payload, snapshot = _source(db, record_id, dataset_id, lock=require_current or for_manual_submission)
    if record['client_id'] != actor_client_id and not allow_staff_scope:
        raise HTTPException(404, 'ARCHIVE_XML_NOT_FOUND')
    if require_current or for_manual_submission:
        from app.services.exporter_gate import require_record_exporter
        require_record_exporter(db, record, payload)
    if require_current:
        latest = db.execute(text('SELECT id FROM record_datasets WHERE record_id=:rid ORDER BY version_no DESC LIMIT 1'), {'rid':record_id}).scalar_one()
        if latest != dataset_id or record['is_archived'] or record['mrn'] or record['status'] != 'draft':
            raise HTTPException(409, 'ARCHIVE_XML_CURRENT_VERSION_CHANGED')
    artifact = _row(db, dataset_id)
    if artifact is None or artifact['record_id'] != record_id or artifact['status'] not in STORED:
        raise HTTPException(409, 'ARCHIVE_XML_NOT_STORED')
    if require_current and artifact['status'] != VALID:
        raise HTTPException(409, 'ARCHIVE_XML_XSD_NOT_VALID')
    if (artifact['dataset_sha256'] != dataset['dataset_sha256'] or artifact['dataset_version'] != dataset['version_no'] or
            artifact['source_snapshot_sha256'] != snapshot or
            (expected_dataset_sha256 is not None and expected_dataset_sha256 != dataset['dataset_sha256']) or
            (expected_xml_sha256 is not None and expected_xml_sha256 != artifact['xml_sha256'])):
        raise HTTPException(409, 'ARCHIVE_XML_BINDING_CHANGED')
    document = db.execute(text('SELECT * FROM documents WHERE id=:id'), {'id':artifact['document_id']}).mappings().first()
    if document is None or document['client_id'] != record['client_id'] or document['sha256'] != artifact['xml_sha256']:
        raise HTTPException(409, 'ARCHIVE_XML_DOCUMENT_CHANGED')
    linked = db.execute(text("SELECT 1 FROM record_documents WHERE record_id=:rid AND document_id=:doc AND link_type='version_xml'"), dict(rid=record_id, doc=document['id'])).first()
    if not linked: raise HTTPException(409, 'ARCHIVE_XML_DOCUMENT_CHANGED')
    path = blobs._backend_root() / document['storage_key']
    blobs._safe_directory(path.parent)
    if path.is_symlink() or not path.resolve().is_relative_to(_root().resolve()):
        raise HTTPException(409, 'ARCHIVE_XML_PATH_INVALID')
    try:
        limit = 1_048_576 if (require_current or for_manual_submission) else 4_000_000
        fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
        with os.fdopen(fd, 'rb') as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise HTTPException(409, 'ARCHIVE_XML_PATH_INVALID')
            data = stream.read(limit + 1)
    except OSError:
        raise HTTPException(409, 'ARCHIVE_XML_FILE_UNAVAILABLE') from None
    if (not 0 < len(data) <= limit or len(data) != artifact['xml_size_bytes'] or
            len(data) != document['size_bytes'] or sha256(data).hexdigest() != artifact['xml_sha256']):
        raise HTTPException(409, 'ARCHIVE_XML_CONTENT_CHANGED')
    if artifact['download_filename'] != xml_filename(record['lrn']) or document['filename_original'] != artifact['download_filename']:
        raise HTTPException(409, 'ARCHIVE_XML_FILENAME_CHANGED')
    return data, describe(db, dataset_id), dict(artifact)
