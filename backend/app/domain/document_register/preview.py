"""Read-only, bounded document candidates. Never promote OCR to trusted facts."""
from copy import deepcopy
from app.domain.drafts.working_text_evidence import WorkingTextEvidenceConflict
from contextlib import contextmanager
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path, PureWindowsPath
import re

from sqlalchemy import select, or_, inspect as sqlalchemy_inspect

from app.domain.declarations import attachment_packager as packages
from app.domain.drafts.text_extract import validate_ocr_review
from app.models.document_ingest import DocumentIngest
from app.models.inbound_message_attachment import InboundMessageAttachment
from app.models.draft_document import DraftDocument
from app.services.document_pipeline import verified_bytes
from app.domain.document_register import candidates, issuer_candidates
from app.domain.document_register.rule_context import binding as rules_binding


MAX_TOTAL_SOURCE_BYTES = 35 * 1024 * 1024
MAX_TOTAL_REVIEW_CHARS = 500_000
_SHA = re.compile(r'[0-9a-f]{64}\Z')


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                             ensure_ascii=True, allow_nan=False).encode('utf-8')).hexdigest()


def _merge_issuers(candidate, proposed):
    """Explicit issuer wins; trim only overlapping, evidenced logo noise."""
    fields=candidate['field_candidates']
    existing=[f for f in fields if f['field_name']=='issuer']
    if any('letterhead_issuer_requires_review' not in f.get('uncertainties',[]) for f in existing):
        return
    if existing:
        if candidate['document_kind']!='origin_certificate': return
        for old in existing:
            for new in proposed:
                old_value=old.get('normalized_value') or ''
                value=new['normalized_value']
                tail=old_value[len(value):] if old_value.casefold().startswith(value.casefold()) else ''
                if (old['page']==new['page'] and max(old['start'],new['start'])<min(old['end'],new['end'])
                        and tail and re.fullmatch(r'\s*[\(\[][\d\W]*',tail)):
                    fields[fields.index(old)]=new
                    break
        return
    seen=set()
    for new in proposed:
        key=' '.join(new['normalized_value'].split()).casefold()
        if key not in seen:
            fields.append(new);seen.add(key)


def _source(db, draft, doc, client_id, *, lock=False):
    """Authorize the complete job relationship before reading any original bytes."""
    from app.domain.drafts.working_sources import source_pair
    pair = source_pair(db, draft, doc, client_id)
    if pair is not None:
        base_review,base_job=_source(db,pair[0],pair[1],client_id,lock=lock)
        from app.domain.drafts.working_text_evidence import effective_source
        return effective_source(draft,doc,base_review,base_job)
    key = doc.storage_key
    if (type(key) is not str or not key or '\\' in key or Path(key).is_absolute()
            or PureWindowsPath(key).drive or PureWindowsPath(key).anchor
            or any(part in {'', '.', '..'} for part in key.split('/'))
            or not _SHA.fullmatch(doc.sha256 or '') or doc.status in {'pending', 'blocked'}):
        raise ValueError('document_source_unavailable')
    root = packages.get_imap_storage_dir().resolve()
    path = root / key
    path.relative_to(root)
    # Ancestor symlinks/junctions must not make an arbitrary file a clean source.
    current = path
    while current != root:
        if current.is_symlink() or getattr(current, 'is_junction', lambda: False)():
            raise ValueError('document_source_unavailable')
        parent = current.parent
        if parent == current:
            raise ValueError('document_source_unavailable')
        current = parent
    path.resolve().relative_to(root)
    query = select(DocumentIngest).where(DocumentIngest.storage_path == str(path.resolve()))
    if lock:
        query = query.with_for_update(nowait=True).execution_options(populate_existing=True)
    job = db.scalar(query)
    if (job is None or job.client_id != client_id or job.sha256 != doc.sha256
            or job.size_bytes != doc.size_bytes or job.scan_status != 'CLEAN'
            or job.work_status != 'COMPLETE'):
        raise ValueError('document_source_unavailable')
    if doc.inbound_message_attachment_id is not None:
        attachment = db.get(InboundMessageAttachment, doc.inbound_message_attachment_id)
        if (attachment is None or draft.inbound_message_id is None
                or attachment.inbound_message_id != draft.inbound_message_id
                or job.inbound_attachment_id != doc.inbound_message_attachment_id):
            raise ValueError('document_source_unavailable')
    elif job.draft_document_id != doc.id:
        raise ValueError('document_source_unavailable')
    if job.draft_document_id is not None and job.draft_document_id != doc.id:
        raise ValueError('document_source_unavailable')
    if job.order_id is not None and job.order_id != draft.order_id:
        raise ValueError('document_source_unavailable')
    fields = doc.extracted_fields
    source = fields.get('_source') if type(fields) is dict else None
    artifact = job.extraction
    if (type(source) is not dict or source.get('ingest_id') != job.id
            or source.get('sha256') != doc.sha256 or type(artifact) is not dict
            or type(artifact.get('text')) is not str
            or type(source.get('review')) is not dict
            or source['review'] != artifact.get('review')):
        raise ValueError('document_review_unavailable')
    review = validate_ocr_review(source['review'], source_sha256=doc.sha256,
                                 trusted_text=artifact['text'])
    # Uses the established canonical pipeline location, byte count and SHA checks.
    verified_bytes(job)
    observed = db.info.get('_document_register_read_sources')
    if isinstance(observed, dict):
        # Only receipts actually used after the caller's relationship checks
        # need a final byte recheck. Metadata-only readers never open originals.
        observed[job.id] = job.sha256
    return review, job


def inspect_register_in_session(db, *, draft_id, actor_user_id, lock_sources=False, lock_context=True):
    analyzer_version = candidates.ANALYZER_VERSION
    draft, docs, client_id = packages._context(db, draft_id, actor_user_id, lock=lock_context)
    if lock_sources:
        docs = list(db.scalars(select(DraftDocument).where(DraftDocument.draft_id == draft_id)
                    .order_by(DraftDocument.id).with_for_update(nowait=True)
                    .execution_options(populate_existing=True)))
    if sum(max(0, doc.size_bytes or 0) for doc in docs) > MAX_TOTAL_SOURCE_BYTES:
        raise packages.DeclarationAttachmentValidationError(['document_register_source_budget'])
    files, binding, characters = [], [], 0
    for doc in docs:
        file = {'document_id': doc.id, 'filename': doc.filename, 'sha256': doc.sha256,
                'state': 'unavailable', 'issues': []}
        proof = {'document_id': doc.id, 'sha256': doc.sha256, 'status': doc.status,
                 'metadata_sha256': _digest(doc.extracted_fields)}
        try:
            review, job = _source(db, draft, doc, client_id, lock=lock_sources)
            ingest_id = job.id
            origin=getattr(job,'evidence_origin',None)
            if origin is not None:
                proof['working_text_evidence']=deepcopy(origin)
                file['working_text_evidence']=deepcopy(origin)
            parsed_layout = None
            layout = job.extraction.get('layout_v1')
            if layout is not None:
                from app.domain.document_register.layout_tables import validate_layout
                try:
                    parsed_layout = validate_layout(review, layout, source_sha256=doc.sha256)
                    proof['layout_sha256'] = _digest(layout)
                except (ValueError, TypeError, KeyError):
                    file['issues'].append('document_layout_unavailable')
                    proof['layout_sha256'] = None
            characters += len(review['text'])
            if characters > MAX_TOTAL_REVIEW_CHARS:
                raise packages.DeclarationAttachmentValidationError(['document_register_review_budget'])
            analysis = deepcopy(candidates.analyze_review(review['text'], review['pages'], validated_layout=parsed_layout))
            analysis['issuer_analyzer_version']=issuer_candidates.VERSION
            for candidate in analysis['documents']:
                if parsed_layout is not None:
                    proposed=issuer_candidates.issuer_fields(review,layout,source_sha256=doc.sha256,
                        document_kind=candidate['document_kind'],page_start=candidate['page_start'],page_end=candidate['page_end'])
                    _merge_issuers(candidate,proposed)
                candidate['candidate_id'] = _digest({'document_id': doc.id, 'sha256': doc.sha256,
                                                    'candidate': candidate['candidate_id'],
                                                    'issuer_analyzer_version':issuer_candidates.VERSION})
                candidate['source'] = {'document_id': doc.id, 'sha256': doc.sha256,
                                       'ingest_id': ingest_id}
                for field in candidate['field_candidates']:
                    field['source'] = dict(candidate['source'])
            file.update(state='available', analysis=analysis)
            proof.update(ingest_id=ingest_id, review_sha256=_digest(review),
                         job_token=job.token,
                         job_updated_at=job.updated_at.isoformat() if job.updated_at else None,
                         document_updated_at=doc.updated_at.isoformat() if doc.updated_at else None)
        except WorkingTextEvidenceConflict:
            raise
        except (ValueError, OSError):
            # No original path or raw exception details cross the API boundary.
            file['issues'] = ['document_source_or_review_unavailable']
        files.append(file)
        proof['state'] = file['state']
        binding.append(proof)
    return {'contract_version': 1, 'scope': 'document_register_preview',
            'rules_context': rules_binding('document_assessment'),
            'analyzer_version': analyzer_version,
            'issuer_analyzer_version': issuer_candidates.VERSION,
            'draft_id': draft.id, 'files': files,
            'source_fingerprint': _digest({'analyzer_version': analyzer_version,
                'rules_context': rules_binding('document_assessment'),
                'issuer_analyzer_version':issuer_candidates.VERSION,
                'draft_id': draft.id, 'client_id': client_id,
                'order_id': draft.order_id, 'inbound_message_id': draft.inbound_message_id,
                'files': binding}),
            'requires_review': True, 'can_apply': False,
            'ready_for_submission': False, 'handoff_available': False}


def inspect_register(draft_id, actor_user_id):
    with readonly_session(draft_id, actor_user_id) as db:
        return inspect_register_in_session(db, draft_id=draft_id, actor_user_id=actor_user_id, lock_context=False)


def _readonly_snapshot(db, draft_id, actor_id):
    """No row locks: a preview is an observed version, never Apply authority."""
    from app.models.user import User
    from app.models.role import Role
    from app.models.inbound_message import InboundMessage
    from app.models.order import Order
    draft, docs, client_id = packages._context(db, draft_id, actor_id, lock=False)
    user = db.get(User, actor_id)
    role = db.get(Role, user.role_id)

    def values(row, keys=None):
        if row is None:
            return None
        result = {}
        for key in keys or [a.key for a in sqlalchemy_inspect(type(row)).column_attrs]:
            value = getattr(row, key)
            result[key] = value.isoformat() if isinstance(value, datetime) else deepcopy(value)
        return result

    attachment_ids = [d.inbound_message_attachment_id for d in docs if d.inbound_message_attachment_id is not None]
    attachments = list(db.scalars(select(InboundMessageAttachment)
        .where(InboundMessageAttachment.id.in_(attachment_ids)).order_by(InboundMessageAttachment.id)))
    root = packages.get_imap_storage_dir().resolve()
    paths = []
    for doc in docs:
        key = doc.storage_key
        if (isinstance(key, str) and key and '\\' not in key and not Path(key).is_absolute()
                and not PureWindowsPath(key).drive and not PureWindowsPath(key).anchor
                and all(p not in {'', '.', '..'} for p in key.split('/'))):
            paths.append(str(root / key))
    receipts = list(db.scalars(select(DocumentIngest).where(or_(
        DocumentIngest.draft_document_id.in_([d.id for d in docs]),
        DocumentIngest.inbound_attachment_id.in_(attachment_ids), DocumentIngest.storage_path.in_(paths)))
        .order_by(DocumentIngest.id)))
    data = draft.extracted_data or {}
    # Technical queue progress is independent of the reviewed source version.
    # Preserve business data plus human registry/goods/link/shipment bindings,
    # while each job GET retains its own observed event/version comparison.
    retained = {'_document_register_ledger_v1', '_document_register_goods_v1',
        '_document_register_links_v1', '_document_register_shipment_v1',
        '_preparation_form_saves', '_attachment_plan', '_attachment_package'}
    business = {k: deepcopy(v) for k, v in data.items()
                if k not in packages.CONTROL_KEYS or k in retained}
    from app.domain.drafts.working_sources import lineage_snapshot
    snapshot = {'working_lineage': lineage_snapshot(db, draft, client_id),
        'draft': values(draft, ['id', 'status', 'order_id', 'inbound_message_id']),
        'business': business, 'documents': [values(d) for d in docs],
        'attachments': [values(a) for a in attachments], 'receipts': [values(r) for r in receipts],
        'actor': values(user, ['id', 'client_id', 'role_id', 'is_active']), 'role': values(role, ['id', 'name']),
        'message': values(db.get(InboundMessage, draft.inbound_message_id), ['id', 'client_id']) if draft.inbound_message_id else None,
        'order': values(db.get(Order, draft.order_id), ['id', 'client_id']) if draft.order_id else None,
        'config': [candidates.ANALYZER_VERSION, issuer_candidates.VERSION, str(root)]}
    return _digest(snapshot), draft, docs, client_id


@contextmanager
def readonly_session(draft_id, actor_id):
    """Unlocked GET scope with fresh authorization and exact evidence recheck.

    No writes, approvals or audits here. Shared mutation helpers keep their
    default locks; GET callers must explicitly select lock_context=False.
    """
    with packages.SessionLocal() as db:
        snapshot, draft, docs, client_id = _readonly_snapshot(db, draft_id, actor_id)
        if sum(max(0, d.size_bytes or 0) for d in docs) > MAX_TOTAL_SOURCE_BYTES:
            raise packages.DeclarationAttachmentValidationError(['document_register_source_budget'])
        # Do not open originals before a caller has authorized its record/link.
        # _source records successful reads in this explicit GET-only scope.
        verified = {}
        db.info['_document_register_read_sources'] = verified
        yield db
        db.expire_all()
        final, _, _, _ = _readonly_snapshot(db, draft_id, actor_id)
        if final != snapshot:
            raise packages.DeclarationAttachmentConflictError('document_register_source_changed')
        for identity, digest in verified.items():
            try:
                data = verified_bytes(db.get(DocumentIngest, identity))
                if sha256(data).hexdigest() != digest:
                    raise ValueError('source_changed')
            except (ValueError, OSError) as exc:
                raise packages.DeclarationAttachmentConflictError('document_register_source_changed') from exc
