"""Bounded local OCR geometry for a current, CLEAN original; no DB writes.

Existing originals/review and staff decisions are not reprocessed or replaced.
The existing isolated document worker supplies an optional, exact-text sidecar.
Only two small sidecars are cached per process; every request reauthorises.
"""
from collections import OrderedDict
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
from threading import BoundedSemaphore, Lock
from typing import Annotated

from pydantic import StrictInt, StrictStr, Field
from app.domain.declarations import attachment_packager as packages
from app.domain.document_register import preview, reviews
from app.domain.document_register.contracts import StrictContract
from app.services.document_pipeline import verified_bytes
from app.domain.drafts.text_extract import extract_clean_document, validate_ocr_options, OCR_OPTION_KEYS

_SLOT = BoundedSemaphore(1)
_LOCK = Lock()
_CACHE = OrderedDict()
_OCR_CONFIG_PATH = Path('/srv/assessor/preparation-runtime/worker.json')
_OCR_CONFIG_MAX_BYTES = 100_000


def select_layout(review, source_sha, *candidates):
    """A valid supplemental receipt outranks an older primary-only sidecar."""
    from app.domain.document_register.layout_tables import validate_layout
    valid = []
    for candidate in candidates:
        if candidate is None:
            continue
        try:
            validate_layout(review, candidate, source_sha256=source_sha)
        except (ValueError, TypeError, KeyError):
            continue
        valid.append(candidate)
    return max(valid, key=lambda v: (any(c.get('kind') == 'cmr_header' for c in v.get('crop_checks', [])),
                                    'crop_checks' in v)) if valid else None


def needs_cmr_header_crops(review, layout, segments):
    if layout is None or any(c.get('kind') == 'cmr_header' for c in layout.get('crop_checks', [])):
        return False
    from app.domain.document_register.document_layout_facts import extract_document_layout_facts
    for row in segments:
        if not row.get('confirmed') or row.get('document_kind') != 'cmr':
            continue
        core = {k: row[k] for k in ('document_id','document_kind','page_start','page_end')}
        core.update(logical_document_id=row['logical_id'], source_sha256=layout['source_sha256'])
        result = extract_document_layout_facts(review, core, layout)
        if any(w['code'] == 'cmr_statistics_header_unavailable' for w in result['warnings']):
            return True
    return False


def needs_packing_crops(review, layout, segments):
    if layout is None or 'crop_checks' in layout:
        return False
    from app.domain.document_register.packing_analysis import analyze_packing
    for segment in segments:
        if segment.get('confirmed') and segment.get('document_kind') == 'packing_list':
            core = {k: segment[k] for k in ('document_id', 'document_kind', 'page_start', 'page_end')}
            core.update(logical_document_id=segment['logical_id'], source_sha256=layout['source_sha256'])
            result = analyze_packing(review, core, layout)
            if result['rows'] and any(v['code'] in {'packing_summary_missing_or_ambiguous', 'packing_summary_low_confidence',
                                 'packing_mass_unit_requires_review'} for v in result['issues']):
                return True
    return False


def unallocated_crop_segments(draft, client, source_sha, segments):
    """Do not invalidate previously accepted manual packing decisions."""
    from app.domain.document_register import goods
    ledger = goods._ledger(draft, client)
    lines = ledger['entries'][-1]['request']['lines'] if ledger['entries'] else []
    protected = {line['packing_allocation']['packing_logical_id'] for line in lines
                 if line.get('packing_allocation') and line['packing_allocation']['source_sha256'] == source_sha}
    return [s for s in segments if s.get('logical_id') not in protected]


def _config_invalid():
    # Do not disclose configuration paths, contents or native error strings.
    raise packages.DeclarationAttachmentConflictError('document_register_ocr_config_invalid') from None


def _read_root_ocr_config(path=_OCR_CONFIG_PATH, *, trusted_uid=0):
    """Read only two public settings from one existing protected local file.

    `path` and `trusted_uid` are private test seams, never caller DTO values.
    The runtime caller below always supplies the fixed path and root identity.
    """
    if not hasattr(os, 'O_NOFOLLOW'):
        # This fallback is Linux-only; normal laptop environment configuration
        # retains its existing behavior without pretending Windows UID checks.
        return None
    fd, directories = None, []
    try:
        path = Path(path)
        if not path.is_absolute() or '..' in path.parts or not 2 <= len(path.parts) <= 64:
            _config_invalid()
        directory_flags = (os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
                           | getattr(os, 'O_CLOEXEC', 0))
        def check_directory(directory_fd):
            value = os.fstat(directory_fd)
            # The existing application parent is owned by the API's effective
            # principal, which already owns its source. Trust that principal
            # and root for directories, never a group/other writer. The config
            # file itself still requires exact root ownership in production.
            if (not stat.S_ISDIR(value.st_mode) or value.st_uid not in {0, os.geteuid()}
                    or value.st_mode & (stat.S_IWGRP | stat.S_IWOTH)):
                _config_invalid()
        try:
            parent = os.open(path.anchor, directory_flags)
            directories.append(parent); check_directory(parent)
            for component in path.parts[1:-1]:
                parent = os.open(component, directory_flags, dir_fd=parent)
                directories.append(parent); check_directory(parent)
            # Pinned directory descriptors prevent ancestor symlink or rename
            # substitution from redirecting the final lookup after validation.
            fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, 'O_CLOEXEC', 0)
                         | getattr(os, 'O_NONBLOCK', 0), dir_fd=parent)
        except FileNotFoundError:
            return None
        before = os.fstat(fd)
        if (not stat.S_ISREG(before.st_mode) or before.st_uid != trusted_uid
                or before.st_mode & (stat.S_IWGRP | stat.S_IWOTH)
                or not 0 < before.st_size <= _OCR_CONFIG_MAX_BYTES):
            _config_invalid()
        chunks, length = [], 0
        while length <= _OCR_CONFIG_MAX_BYTES:
            chunk = os.read(fd, min(8192, _OCR_CONFIG_MAX_BYTES + 1 - length))
            if not chunk:
                break
            chunks.append(chunk); length += len(chunk)
        after = os.fstat(fd)
        fields = ('st_dev', 'st_ino', 'st_uid', 'st_mode', 'st_size', 'st_mtime_ns', 'st_ctime_ns')
        if length != before.st_size or length > _OCR_CONFIG_MAX_BYTES or any(
                getattr(before, field) != getattr(after, field) for field in fields):
            _config_invalid()
        for directory in directories:
            check_directory(directory)
        def unique_pairs(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError('duplicate_config_key')
                result[key] = value
            return result
        config = json.loads(b''.join(chunks).decode('utf-8'), object_pairs_hook=unique_pairs)
        if type(config) is not dict:
            _config_invalid()
        options = {key: config[key] for key in OCR_OPTION_KEYS if key in config}
        if not options:
            return None
        return validate_ocr_options(options)
    except packages.DeclarationAttachmentConflictError:
        raise
    except (OSError, ValueError, UnicodeError, TypeError, OverflowError):
        _config_invalid()
    finally:
        if fd is not None:
            os.close(fd)
        for directory in reversed(directories):
            os.close(directory)


def _fallback_ocr_options():
    # Explicit existing process configuration takes precedence, including an
    # explicitly empty value. Never mix partially configured environment/file
    # values or mutate the API process's shared environment.
    if any(key in os.environ for key in OCR_OPTION_KEYS):
        return None
    return _read_root_ocr_config(_OCR_CONFIG_PATH)


def cached_layout(source_sha256, review_text):
    with _LOCK:
        return deepcopy(_CACHE.get((source_sha256, sha256(review_text.encode('utf-8')).hexdigest())))


class LayoutIn(StrictContract):
    document_id: Annotated[StrictInt, Field(gt=0)]
    expected_registry_revision: Annotated[StrictInt, Field(ge=1)]
    expected_source_fingerprint: Annotated[StrictStr, Field(pattern=r'^[0-9a-f]{64}$')]


def compute_layout(draft_id, actor_id, payload):
    from app.domain.document_register.reconciliation import inspect_reconciliation
    request = LayoutIn.model_validate(payload)
    with packages.SessionLocal() as db:
        draft, docs, client_id = packages._context(db, draft_id, actor_id)
        source = preview.inspect_register_in_session(db, draft_id=draft_id, actor_user_id=actor_id)
        registry = reviews._response(draft, reviews._ledger(draft, client_id), source)
        if (not registry['source_current'] or registry['revision'] != request.expected_registry_revision
                or source['source_fingerprint'] != request.expected_source_fingerprint):
            raise packages.DeclarationAttachmentConflictError('document_register_reconciliation_changed')
        segments = [row for row in registry['documents'] if row['document_id'] == request.document_id
                    and row['confirmed'] and row['document_kind'] in {'invoice', 'packing_list'}]
        if not segments:
            raise packages.DeclarationAttachmentValidationError(['document_layout_scope_invalid'])
        doc = next((doc for doc in docs if doc.id == request.document_id), None)
        if doc is None or not (doc.filename or '').lower().endswith('.pdf'):
            raise packages.DeclarationAttachmentValidationError(['document_layout_pdf_required'])
        review, job = preview._source(db, draft, doc, client_id)
        crop_segments = unallocated_crop_segments(draft, client_id, doc.sha256, segments)
        from app.domain.document_register import goods
        expected_goods_revision = goods._ledger(draft, client_id)['revision']
        data = verified_bytes(job)
        seed_layout = deepcopy((job.extraction or {}).get('layout_v1'))
        key = (doc.sha256, sha256(review['text'].encode('utf-8')).hexdigest())
        source_fingerprint = source['source_fingerprint']
        registry_revision = registry['revision']
    if not _SLOT.acquire(blocking=False):
        raise packages.DeclarationAttachmentConflictError('document_register_layout_busy')
    try:
        with _LOCK:
            layout = deepcopy(_CACHE.get(key))
        layout = select_layout(review, key[0], layout, seed_layout)
        if layout is None:
            # Fixed extension; filenames/paths supplied by a caller are never
            # passed as commands. Existing worker memory/page/time limits apply.
            options = _fallback_ocr_options()
            result = (extract_clean_document(data, 'source.pdf', 'application/pdf', ocr_options=options)
                      if options is not None else extract_clean_document(data, 'source.pdf', 'application/pdf'))
            layout = result.get('layout_v1')
            # Low-confidence OCR intentionally leaves trusted extraction text
            # empty. Its separately validated review remains display-only;
            # geometry can corroborate that exact review without promoting it.
            fresh_review = result.get('review')
            if (type(fresh_review) is not dict or fresh_review.get('text') != review['text'] or type(layout) is not dict
                    or layout.get('source_sha256') != key[0] or layout.get('text_sha256') != key[1]):
                raise packages.DeclarationAttachmentConflictError('document_register_layout_unavailable')
            from app.domain.document_register.layout_tables import validate_layout
            validate_layout(review, layout, source_sha256=key[0])
        if needs_packing_crops(review, layout, crop_segments) or needs_cmr_header_crops(review, layout, segments):
            from app.domain.drafts.text_extract import recheck_clean_layout
            layout = recheck_clean_layout(data, review, layout, ocr_options=_fallback_ocr_options())
        with packages.SessionLocal() as db:
            latest_draft, _, latest_client = packages._context(db, draft_id, actor_id)
            if goods._ledger(latest_draft, latest_client)['revision'] != expected_goods_revision:
                raise packages.DeclarationAttachmentConflictError('document_register_reconciliation_changed')
        with _LOCK:
            _CACHE[key] = deepcopy(layout)
            _CACHE.move_to_end(key)
            while len(_CACHE) > 2:
                _CACHE.popitem(last=False)
        response = inspect_reconciliation(draft_id, actor_id, layouts={request.document_id: layout})
        if (response['source_fingerprint'] != source_fingerprint
                or response['registry_revision'] != registry_revision):
            raise packages.DeclarationAttachmentConflictError('document_register_reconciliation_changed')
        response['layout_computed_document_id'] = request.document_id
        return response
    finally:
        _SLOT.release()
