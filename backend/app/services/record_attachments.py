"""Declaration file storage; never submits files or changes a declaration dataset.

A complete, uniquely named file is installed before its database reference commits.
A failed/uncertain commit may leave an unreferenced file for reconciliation; it must
never delete a file that a committed row might reference. Detach retains all bytes.
"""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import text

from app.core.client_resource_access import can_access_client


MAX_ATTACHMENTS = 9
MAX_BYTES = 3_000_000
ALLOWED_TYPES = {'.pdf': 'application/pdf', '.bmp': 'image/bmp', '.gif': 'image/gif',
                 '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg'}
STORAGE_PREFIX = 'uploads/record-attachments'
TENANT_ATTACHMENT_EXISTS = '''EXISTS (
    SELECT 1 FROM records r JOIN documents d ON d.id=:did
    WHERE r.id=:rid AND r.client_id=:cid AND d.client_id=:cid
)'''


def _now():
    return datetime.now(timezone.utc)


def _postgres(db):
    return db.get_bind().dialect.name == 'postgresql'


def attachment_scope(db, user, record_id, *, mutate=False):
    role = str(getattr(getattr(user, 'role', None), 'name', '') or '')
    if role not in {'admin', 'manager', 'client'}:
        raise HTTPException(403, 'Neturite teisės peržiūrėti deklaracijos failų.')
    if mutate and role not in {'admin', 'manager'}:
        raise HTTPException(403, 'Failus tvarko deklaracijos darbuotojas.')
    record_sql = 'SELECT id,client_id,record_type,status,is_archived,mrn FROM records WHERE id=:rid'
    record = db.execute(text(record_sql),
                        {'rid': record_id}).mappings().first()
    if not record or not can_access_client(user, record['client_id'], db=db):
        raise HTTPException(404, 'Deklaracija nerasta.')
    suffix = ' FOR UPDATE' if mutate and _postgres(db) else ''
    if suffix:
        record = db.execute(text(record_sql + ' AND client_id=:cid' + suffix),
                            {'rid': record_id, 'cid': record['client_id']}).mappings().first()
        if not record:
            raise HTTPException(404, 'Deklaracija nerasta.')
    if record['record_type'] != 'EX':
        raise HTTPException(422, 'Šis failų langas skirtas EX deklaracijai.')
    # Validation changes dataset.status independently of records. Lock both rows
    # so validation cannot finish halfway through an authorized file mutation.
    latest = db.execute(text('SELECT status,dataset_json FROM record_datasets WHERE record_id=:rid ORDER BY version_no DESC LIMIT 1' + suffix),
                        {'rid': record_id}).mappings().first()
    data = latest['dataset_json'] if latest else {}
    if isinstance(data, str):
        data = json.loads(data)
    metadata = data.get('metadata', {}) if isinstance(data, dict) else {}
    can_edit = bool(role in {'admin', 'manager'} and record['status'] == 'draft' and not record['is_archived']
                    and not record['mrn'] and latest and latest['status'] == 'draft'
                    and metadata.get('customs_form_id') == 'ex-ie515-3.10'
                    and isinstance(metadata.get('declaration_template'), dict))
    if mutate and not can_edit:
        raise HTTPException(409, 'Galima keisti tik aktyvaus EX juodraščio failus; deklaracija turi būti išsaugota be MRN.')
    if mutate and not _postgres(db):
        # SQLite has no row lock. Acquire its write lock before checking the limit.
        result = db.execute(text('UPDATE records SET id=id WHERE id=:rid AND client_id=:cid'),
                            {'rid': record_id, 'cid': record['client_id']})
        if result.rowcount != 1:
            raise HTTPException(404, 'Deklaracija nerasta.')
    return dict(record), can_edit


def metadata_values(document_type_code='', description=''):
    code, description = str(document_type_code or '').strip(), str(description or '').strip()
    if len(code) > 20 or not re.fullmatch(r'[A-Za-z0-9._-]*', code):
        raise HTTPException(422, 'Neteisingas dokumento tipo kodas.')
    if len(description) > 2000 or any(ord(c) < 32 and c not in '\n\r\t' for c in description):
        raise HTTPException(422, 'Aprašymas turi būti iki 2000 ženklų, be valdymo simbolių.')
    return code, description


def _rows(db, record, *, include_detached=True):
    rows = db.execute(text('''SELECT a.document_id,a.document_type_code,a.description,a.is_detached,a.version,
        a.updated_at,d.filename_original,d.mime,d.size_bytes,d.sha256,d.uploaded_at
        FROM record_file_attachments a JOIN documents d ON d.id=a.document_id
        WHERE a.record_id=:rid AND d.client_id=:cid ORDER BY a.document_id'''),
        {'rid': record['id'], 'cid': record['client_id']}).mappings().all()
    return [dict(r) for r in rows if include_detached or not r['is_detached']]


def list_attachments(db, user, record_id, *, include_detached=False):
    record, can_edit = attachment_scope(db, user, record_id)
    return {'record_id': record_id, 'items': _rows(db, record, include_detached=include_detached),
            'can_edit': can_edit, 'max_attachments': MAX_ATTACHMENTS, 'max_bytes': MAX_BYTES,
            'accepted_extensions': list(ALLOWED_TYPES)}


def _attachment(db, record, document_id):
    row = db.execute(text('''SELECT a.*,d.client_id,d.filename_original,d.mime,d.size_bytes,d.sha256,d.storage_key
        FROM record_file_attachments a JOIN documents d ON d.id=a.document_id
        WHERE a.record_id=:rid AND a.document_id=:did AND d.client_id=:cid'''),
        {'rid': record['id'], 'did': document_id, 'cid': record['client_id']}).mappings().first()
    if not row:
        raise HTTPException(404, 'Failas nerastas.')
    return dict(row)


def _check_version(row, version):
    if row['version'] != version:
        raise HTTPException(409, 'Failo duomenis jau pakeitė kitas naudotojas. Atnaujinkite sąrašą.')


def _check_capacity(db, record):
    if len(_rows(db, record, include_detached=False)) >= MAX_ATTACHMENTS:
        raise HTTPException(409, 'Deklaracijoje gali būti iki 9 aktyvių failų. Pirmiausia atsekite nereikalingą failą.')


def _filename(raw):
    raw = str(raw or '')
    if not raw or raw in {'.', '..'} or len(raw) > 255 or '/' in raw or '\\' in raw or ':' in raw or any(ord(c) < 32 for c in raw):
        raise HTTPException(422, 'Neteisingas failo pavadinimas.')
    ext = Path(raw).suffix.lower()
    if ext not in ALLOWED_TYPES:
        raise HTTPException(422, 'Galima įkelti PDF, BMP, GIF, PNG arba JPG failą.')
    return raw, ext


def _matches_type(head, ext):
    return ((ext == '.pdf' and head.startswith(b'%PDF-'))
            or (ext == '.png' and head.startswith(b'\x89PNG\r\n\x1a\n'))
            or (ext in {'.jpg', '.jpeg'} and head.startswith(b'\xff\xd8\xff'))
            or (ext == '.gif' and head[:6] in {b'GIF87a', b'GIF89a'})
            or (ext == '.bmp' and head.startswith(b'BM')))


def _storage_path(root, record, key):
    root = Path(root).resolve()
    expected = f"{STORAGE_PREFIX}/{record['client_id']}/{record['id']}/"
    if not isinstance(key, str) or not key.startswith(expected):
        raise HTTPException(409, 'Netinkamas failo saugyklos įrašas.')
    tail = key[len(expected):]
    if not re.fullmatch(r'[0-9a-f]{32}\.(pdf|bmp|gif|png|jpg|jpeg)', tail):
        raise HTTPException(409, 'Netinkamas failo saugyklos įrašas.')
    target = (root / key).resolve()
    if not target.is_relative_to(root):
        raise HTTPException(409, 'Netinkamas failo saugyklos kelias.')
    return target


def _finish(db, audit, event, record, document_id, extra=None):
    if audit:
        audit(event, record['client_id'], {'record_id': record['id'], 'document_id': document_id, **(extra or {})})
    else:
        db.commit()


async def upload_attachment(db, user, record_id, upload, root, *, document_type_code='', description='', audit=None):
    record, _ = attachment_scope(db, user, record_id, mutate=True)
    _check_capacity(db, record)
    code, description = metadata_values(document_type_code, description)
    name, ext = _filename(upload.filename)
    if getattr(upload, 'size', None) is not None and upload.size > MAX_BYTES:
        raise HTTPException(413, 'Failas viršija 3 000 000 baitų ribą.')
    key = f"{STORAGE_PREFIX}/{record['client_id']}/{record['id']}/{uuid4().hex}{ext}"
    path = _storage_path(root, record, key)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.pending')
    digest, total, head = hashlib.sha256(), 0, b''
    try:
        with temporary.open('xb') as stream:
            os.chmod(temporary, 0o600)
            while True:
                chunk = await upload.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_BYTES:
                    raise HTTPException(413, 'Failas viršija 3 000 000 baitų ribą.')
                head = (head + chunk)[:16]
                digest.update(chunk)
                stream.write(chunk)
            stream.flush()
            os.fsync(stream.fileno())
        if total == 0 or not _matches_type(head, ext):
            raise HTTPException(422, 'Failo turinys neatitinka jo formato arba failas tuščias.')
        # UUID paths never overwrite another attachment, including identical names.
        os.link(temporary, path)  # atomic install, fails if a destination already exists
        temporary.unlink()
    except BaseException:
        temporary.unlink(missing_ok=True)
        db.rollback()
        raise
    now = _now()
    try:
        returning = ' RETURNING id' if _postgres(db) else ''
        result = db.execute(text('''INSERT INTO documents(client_id,filename_original,mime,size_bytes,sha256,storage_key,source,uploaded_by_user_id,uploaded_at)
            VALUES(:cid,:name,:mime,:size,:sha,:key,'ex-form',:uid,:now)''' + returning),
            {'cid': record['client_id'], 'name': name, 'mime': ALLOWED_TYPES[ext], 'size': total,
             'sha': digest.hexdigest(), 'key': key, 'uid': user.id, 'now': now})
        did = result.scalar_one() if returning else db.execute(text('SELECT last_insert_rowid()')).scalar_one()
        params = {'rid': record_id, 'did': did, 'cid': record['client_id'], 'code': code,
                  'description': description, 'uid': user.id, 'now': now}
        result = db.execute(text(f'''INSERT INTO record_file_attachments(record_id,document_id,document_type_code,description,is_detached,version,created_by_user_id,updated_by_user_id,created_at,updated_at)
            SELECT :rid,:did,:code,:description,false,1,:uid,:uid,:now,:now
            WHERE {TENANT_ATTACHMENT_EXISTS}'''), params)
        if result.rowcount != 1:
            raise HTTPException(404, 'Deklaracija nerasta.')
        result = db.execute(text(f'''INSERT INTO record_documents(record_id,document_id,link_type,linked_at)
            SELECT :rid,:did,'ex-form-attachment',:now WHERE {TENANT_ATTACHMENT_EXISTS}'''), params)
        if result.rowcount != 1:
            raise HTTPException(404, 'Deklaracija nerasta.')
        _finish(db, audit, 'record.attachment_uploaded', record, did, {'size_bytes': total, 'sha256': digest.hexdigest()})
    except BaseException:
        db.rollback()
        # Keep the unique file: a connection failure can hide a successful commit.
        raise
    return next(r for r in _rows(db, record) if r['document_id'] == did)


def update_attachment(db, user, record_id, document_id, *, version, document_type_code='', description='', audit=None):
    record, _ = attachment_scope(db, user, record_id, mutate=True)
    row = _attachment(db, record, document_id)
    _check_version(row, version)
    if row['is_detached']:
        raise HTTPException(409, 'Pirmiausia atkurkite atsietą failą.')
    code, description = metadata_values(document_type_code, description)
    result = db.execute(text(f'''UPDATE record_file_attachments SET document_type_code=:code,description=:description,
        version=version+1,updated_at=:now,updated_by_user_id=:uid
        WHERE record_id=:rid AND document_id=:did AND {TENANT_ATTACHMENT_EXISTS}'''),
        {'code': code, 'description': description, 'now': _now(), 'uid': user.id,
         'rid': record_id, 'did': document_id, 'cid': record['client_id']})
    if result.rowcount != 1:
        raise HTTPException(404, 'Failas nerastas.')
    _finish(db, audit, 'record.attachment_metadata_changed', record, document_id,
            {'before': {'document_type_code': row['document_type_code'], 'description': row['description']},
             'after': {'document_type_code': code, 'description': description}})
    return next(r for r in _rows(db, record) if r['document_id'] == document_id)


def detach_attachment(db, user, record_id, document_id, *, version, restore=False, audit=None):
    record, _ = attachment_scope(db, user, record_id, mutate=True)
    row = _attachment(db, record, document_id)
    _check_version(row, version)
    if bool(row['is_detached']) == (not restore):
        return next(r for r in _rows(db, record) if r['document_id'] == document_id)
    params = {'rid': record_id, 'did': document_id, 'cid': record['client_id'], 'now': _now(),
              'uid': user.id, 'detached': not restore}
    if restore:
        _check_capacity(db, record)
        result = db.execute(text(f'''INSERT INTO record_documents(record_id,document_id,link_type,linked_at)
            SELECT :rid,:did,'ex-form-attachment',:now WHERE {TENANT_ATTACHMENT_EXISTS}
            ON CONFLICT(record_id,document_id) DO UPDATE SET link_type='ex-form-attachment',linked_at=excluded.linked_at'''), params)
        if result.rowcount != 1:
            raise HTTPException(404, 'Failas nerastas.')
    else:
        # The metadata row establishes this module's ownership. Remove even a
        # stale generic link for this same record/document, preserving the file.
        db.execute(text(f'''DELETE FROM record_documents WHERE record_id=:rid AND document_id=:did
            AND {TENANT_ATTACHMENT_EXISTS}'''), params)
    result = db.execute(text(f'''UPDATE record_file_attachments SET is_detached=:detached,version=version+1,
        updated_at=:now,updated_by_user_id=:uid
        WHERE record_id=:rid AND document_id=:did AND {TENANT_ATTACHMENT_EXISTS}'''), params)
    if result.rowcount != 1:
        raise HTTPException(404, 'Failas nerastas.')
    _finish(db, audit, 'record.attachment_restored' if restore else 'record.attachment_detached', record, document_id)
    return next(r for r in _rows(db, record) if r['document_id'] == document_id)


def attachment_content(db, user, record_id, document_id, root):
    record, _ = attachment_scope(db, user, record_id)
    row = _attachment(db, record, document_id)
    path = _storage_path(root, record, row['storage_key'])
    if not path.is_file():
        raise HTTPException(404, 'Failas saugykloje nerastas.')
    if path.stat().st_size != row['size_bytes'] or path.stat().st_size > MAX_BYTES:
        raise HTTPException(409, 'Failo dydis neatitinka išsaugoto įrašo.')
    with path.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    if digest != row['sha256']:
        raise HTTPException(409, 'Failo vientisumo patikra nepavyko.')
    return path, row
