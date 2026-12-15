"""Conservative PG reservations committed BEFORE filesystem writes.

Reservations never auto-refund: a crash or business rollback may leave a file.
Reclaim requires a separate verified archive-before-delete operation. A missing
baseline on a nonempty root fails closed; deployment must reconcile old bytes.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
from uuid import uuid4

from sqlalchemy import text
from app.core.config import settings
from app.db.session import engine


class StorageBudgetExceeded(ValueError):
    pass


def _event(conn, reservation, kind):
    conn.execute(text('INSERT INTO storage_quota_events(reservation_id,event_type) VALUES (:id,:kind)'),
                 {'id': reservation, 'kind': kind})


def _hash(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def _root(root):
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise RuntimeError('storage_quota_root_unavailable')
    root = root.resolve()
    info = root.stat()
    return root, _hash(f'{root}|{info.st_dev}|{info.st_ino}')


def _limits(context):
    context = context or {}
    scopes = [('global', 'all'), ('client', str(context.get('client_id') or 'unassigned'))]
    for kind in ('mailbox', 'sender'):
        if context.get(kind):
            scopes.append((kind, _hash(str(context[kind]))))
    result = []
    for kind, key in sorted(scopes):
        byte_limit = getattr(settings, f'STORAGE_QUOTA_{kind.upper()}_BYTES')
        job_limit = getattr(settings, f'STORAGE_QUOTA_{kind.upper()}_JOBS')
        if type(byte_limit) is not int or byte_limit <= 0 or type(job_limit) is not int or job_limit <= 0:
            raise RuntimeError('storage_quota_configuration_invalid')
        result.append((kind, key, byte_limit, job_limit))
    return result


def reserve(root, target, size, *, jobs=0, context=None, publication_bytes=0):
    """One unique new physical target per debit; never reuse an old reservation."""
    if engine.dialect.name != 'postgresql':
        raise RuntimeError('storage_quota_requires_postgresql')
    if type(size) is not int or size <= 0 or type(jobs) is not int or jobs < 0:
        raise ValueError('storage_quota_amount_invalid')
    root, root_id = _root(root)
    relative = Path(target).relative_to(root)
    if '..' in relative.parts or not relative.parts or len(str(relative)) > 1024:
        raise ValueError('storage_quota_target_invalid')
    scopes = _limits(context)
    file_bytes = size
    if type(publication_bytes) is not int or publication_bytes < 0:
        raise ValueError('storage_quota_amount_invalid')
    size += publication_bytes
    reservation = uuid4().hex
    # Independent engine transaction intentionally survives the caller's
    # rollback. All scope checks/debits and reservation insertion are atomic.
    with engine.begin() as conn:
        lock = int.from_bytes(hashlib.sha256(root_id.encode()).digest()[:8], 'big', signed=True)
        conn.execute(text('SELECT pg_advisory_xact_lock(:key)'), {'key': lock})
        baseline = conn.execute(text('SELECT root_path FROM storage_quota_roots WHERE root_id=:r'), {'r': root_id}).first()
        if baseline is None:
            with os.scandir(root) as entries:
                if next(entries, None) is not None:
                    raise RuntimeError('storage_quota_baseline_requires_operator_review')
            if shutil.disk_usage(root).free < settings.STORAGE_QUOTA_GLOBAL_BYTES + settings.STORAGE_QUOTA_MIN_FREE_BYTES:
                raise StorageBudgetExceeded('storage_quota_free_space_reserve')
            conn.execute(text('INSERT INTO storage_quota_roots(root_id,root_path) VALUES (:r,:p)'), {'r': root_id, 'p': root.as_posix()})
        elif baseline[0] != root.as_posix():
            raise RuntimeError('storage_quota_root_identity_changed')
        if shutil.disk_usage(root).free < size + settings.STORAGE_QUOTA_MIN_FREE_BYTES:
            raise StorageBudgetExceeded('storage_quota_free_space_reserve')
        for kind, key, byte_limit, job_limit in scopes:
            params = {'r': root_id, 's': kind, 'k': key, 'b': size, 'j': jobs}
            conn.execute(text('INSERT INTO storage_quota_usage(root_id,scope,scope_key) VALUES (:r,:s,:k) ON CONFLICT DO NOTHING'), params)
            used = conn.execute(text('SELECT reserved_bytes,reserved_jobs FROM storage_quota_usage WHERE root_id=:r AND scope=:s AND scope_key=:k FOR UPDATE'), params).one()
            if used[0] + size > byte_limit or used[1] + jobs > job_limit:
                raise StorageBudgetExceeded('storage_quota_exceeded:' + kind)
        for kind, key, _, _ in scopes:
            conn.execute(text('UPDATE storage_quota_usage SET reserved_bytes=reserved_bytes+:b,reserved_jobs=reserved_jobs+:j WHERE root_id=:r AND scope=:s AND scope_key=:k'),
                         {'r': root_id, 's': kind, 'k': key, 'b': size, 'j': jobs})
        conn.execute(text('INSERT INTO storage_quota_reservations(id,root_id,relative_path,file_bytes,reserved_bytes,reserved_jobs,publication_bytes,scope_context,state) VALUES (:id,:r,:p,:f,:b,:j,:pub,CAST(:ctx AS jsonb),\'RESERVED\')'),
                     {'id': reservation, 'r': root_id, 'p': relative.as_posix(), 'f': file_bytes,
                      'b': size, 'j': jobs, 'pub': publication_bytes,
                      'ctx': json.dumps({k: context[k] for k in ('mailbox', 'sender', 'client_id') if context and k in context})})
        _event(conn, reservation, 'RESERVED')
    return reservation


def written(reservation):
    with engine.begin() as conn:
        if conn.execute(text("UPDATE storage_quota_reservations SET state='WRITTEN' WHERE id=:id AND state='RESERVED'"), {'id': reservation}).rowcount != 1:
            raise RuntimeError('storage_quota_reservation_changed')
        _event(conn, reservation, 'WRITTEN')


def require_job_allocation(path, size):
    root = Path(path).resolve()
    with engine.begin() as conn:
        found = conn.execute(text("SELECT q.id,q.job_claimed FROM storage_quota_reservations q JOIN storage_quota_roots r USING(root_id) WHERE q.state='WRITTEN' AND q.reserved_jobs>0 AND q.file_bytes=:b AND r.root_path || '/' || q.relative_path=:p FOR UPDATE OF q"),
                             {'b': size, 'p': root.as_posix()}).first()
        if found is None or found.job_claimed:
            raise RuntimeError('storage_quota_job_allocation_required')
        conn.execute(text('UPDATE storage_quota_reservations SET job_claimed=TRUE WHERE id=:id'), {'id':found.id})
        _event(conn, found.id, 'JOB_CLAIMED')


def claim_publication(source, target, size):
    """Consume the already charged second copy for this one fixed target.

    A missing target after a prior claim is UNKNOWN, not permission to write a
    new UUID or to refund the first debit. Reprocessing into a different stage
    needs a new, independently committed debit.
    """
    with engine.begin() as conn:
        row = conn.execute(text("SELECT q.id,q.root_id,q.publication_bytes,q.publication_path,q.scope_context,r.root_path FROM storage_quota_reservations q JOIN storage_quota_roots r USING(root_id) WHERE q.state='WRITTEN' AND q.file_bytes=:b AND (r.root_path || '/' || q.relative_path=:p OR q.publication_path=:p) FOR UPDATE OF q"),
                           {'b': size, 'p': Path(source).resolve().as_posix()}).first()
        if row is None:
            raise RuntimeError('storage_quota_job_allocation_required')
        if row.publication_path == Path(target).resolve().as_posix():
            raise RuntimeError('storage_quota_publication_outcome_unknown')
        if row.publication_path is None and row.publication_bytes >= size:
            conn.execute(text('UPDATE storage_quota_reservations SET publication_path=:p WHERE id=:id'),
                         {'p': Path(target).resolve().as_posix(), 'id': row.id})
            _event(conn, row.id, 'PUBLICATION_CLAIMED')
            return None
        root, context = row.root_path, row.scope_context
    return reserve(Path(root), target, size, context=context)


def reserve_artifact(source, target, maximum, *, client_id=None):
    """Retain mailbox/sender attribution for an additional bounded worker file."""
    with engine.connect() as conn:
        row = conn.execute(text("SELECT r.root_path,q.scope_context FROM storage_quota_reservations q JOIN storage_quota_roots r USING(root_id) WHERE q.state='WRITTEN' AND (r.root_path || '/' || q.relative_path=:p OR q.publication_path=:p)"),
                           {'p':Path(source).resolve().as_posix()}).one_or_none()
        if row is None:
            raise RuntimeError('storage_quota_artifact_source_required')
        context = dict(row.scope_context)
    if client_id is not None:
        if type(client_id) is not int or client_id <= 0:
            raise RuntimeError('storage_quota_artifact_client_invalid')
        context['client_id'] = client_id
    return reserve(Path(row.root_path), target, maximum, context=context)
