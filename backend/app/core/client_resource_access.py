"""Related document workflow policy: global admin, otherwise own client only.

The authenticated actor remains unchanged. Resource ownership is never inferred
from global authority, audit actor identity, or a customer contact/login.
"""
from app.core.global_mb_policy import is_designated_global_mb_admin


class ResourceOwnershipError(ValueError):
    pass


def valid_client_id(value):
    return type(value) is int and value > 0


def can_access_client(actor, client_id, *, staff_only=False, db):
    from app.models.client import Client
    if (not actor or actor.is_active is not True or not valid_client_id(client_id)
            or not valid_client_id(actor.client_id) or not valid_client_id(actor.id)
            or db.get(Client, client_id) is None):
        return False
    role = getattr(getattr(actor, 'role', None), 'name', None)
    if role == 'admin':
        return is_designated_global_mb_admin(actor) or actor.client_id == client_id
    allowed = {'manager'} if staff_only else {'manager', 'client'}
    return role in allowed and actor.client_id == client_id


def require_draft_resource(db, draft, actor, docs=None):
    from sqlalchemy import select
    from app.models.client import Client
    from app.models.draft_document import DraftDocument
    from app.models.inbound_message import InboundMessage
    from app.models.inbound_message_attachment import InboundMessageAttachment
    from app.models.order import Order
    from app.models.order_document import OrderDocument

    data = draft.extracted_data if draft is not None else None
    client_id = data.get('client_id') if isinstance(data, dict) else None
    if (not can_access_client(actor, client_id, staff_only=True, db=db)
            or db.get(Client, client_id) is None):
        raise ResourceOwnershipError('draft_resource_access_denied')
    for model, identity in ((InboundMessage, draft.inbound_message_id), (Order, draft.order_id)):
        if identity is not None:
            owner = db.get(model, identity) if valid_client_id(identity) else None
            if owner is None or not valid_client_id(owner.client_id) or owner.client_id != client_id:
                raise ResourceOwnershipError('draft_resource_owner_mismatch')
    if docs is None:
        docs = list(db.scalars(select(DraftDocument).where(DraftDocument.draft_id == draft.id).limit(31)))
    if len(docs) > 30:
        raise ResourceOwnershipError('draft_document_count_limit')
    for doc in docs:
        if doc.draft_id != draft.id:
            raise ResourceOwnershipError('draft_document_owner_mismatch')
        if doc.inbound_message_attachment_id is not None:
            attachment = db.get(InboundMessageAttachment, doc.inbound_message_attachment_id)
            if (attachment is None or draft.inbound_message_id is None
                    or attachment.inbound_message_id != draft.inbound_message_id):
                raise ResourceOwnershipError('draft_attachment_owner_mismatch')
        if doc.order_document_id is not None:
            linked = db.get(OrderDocument, doc.order_document_id)
            order = db.get(Order, linked.order_id) if linked is not None else None
            if (linked is None or linked.client_id != client_id or order is None
                    or order.client_id != client_id or draft.order_id != linked.order_id):
                raise ResourceOwnershipError('draft_order_document_owner_mismatch')
    return client_id


def require_inbound_resource(db, message, actor):
    from app.models.order import Order
    if message is None or not can_access_client(actor, message.client_id, staff_only=True, db=db):
        raise ResourceOwnershipError('inbound_resource_access_denied')
    if message.order_id is not None:
        order = db.get(Order, message.order_id) if valid_client_id(message.order_id) else None
        if order is None or not valid_client_id(order.client_id) or order.client_id != message.client_id:
            raise ResourceOwnershipError('inbound_order_owner_mismatch')
    return message.client_id


def can_administer_client_accounts(db, actor, client_id):
    return (getattr(getattr(actor, 'role', None), 'name', None) == 'admin'
            and can_access_client(actor, client_id, staff_only=True, db=db))


def validated_draft_document_job(db, doc, client_id, path):
    """Metadata only. Must precede every related original-byte read.

    Uses existing DocumentIngest source/FK fields, not a path/SHA-only lookup.
    No config/env or file-system operation is performed here.
    """
    from pathlib import Path
    from sqlalchemy import select
    from app.models.order_draft import OrderDraft
    from app.models.document_ingest import DocumentIngest
    from app.models.inbound_message_attachment import InboundMessageAttachment
    from app.models.inbound_message import InboundMessage

    draft = db.get(OrderDraft, doc.draft_id)
    from app.domain.drafts.working_sources import source_pair
    pair = source_pair(db, draft, doc, client_id) if draft is not None else None
    if pair is not None:
        return validated_draft_document_job(db, pair[1], client_id, path)
    data = draft.extracted_data if draft is not None else None
    if (not valid_client_id(client_id) or not isinstance(data, dict)
            or type(data.get('client_id')) is not int or data['client_id'] != client_id):
        raise ResourceOwnershipError('draft_source_owner_mismatch')
    if doc.inbound_message_attachment_id is not None:
        attachment = db.get(InboundMessageAttachment, doc.inbound_message_attachment_id)
        message = db.get(InboundMessage, draft.inbound_message_id) if draft.inbound_message_id is not None else None
        if (attachment is None or message is None or message.client_id != client_id
                or attachment.inbound_message_id != draft.inbound_message_id):
            raise ResourceOwnershipError('draft_source_attachment_mismatch')
        query = select(DocumentIngest).where(DocumentIngest.inbound_attachment_id == attachment.id)
        expected_source = 'inbound_attachment'
    else:
        query = select(DocumentIngest).where(DocumentIngest.draft_document_id == doc.id)
        expected_source = 'draft_upload'
    jobs = list(db.scalars(query.limit(2)))
    if len(jobs) != 1:
        raise ResourceOwnershipError('draft_source_job_ambiguous')
    job = jobs[0]
    if (type(job.client_id) is not int or job.client_id != client_id
            or job.source != expected_source or job.scan_status != 'CLEAN' or job.work_status != 'COMPLETE'
            or not isinstance(job.storage_path, str) or not job.storage_path
            or not isinstance(job.sha256, str) or len(job.sha256) != 64
            or any(c not in '0123456789abcdef' for c in job.sha256)
            or type(job.size_bytes) is not int or job.size_bytes <= 0
            or job.sha256 != doc.sha256 or job.size_bytes != doc.size_bytes
            or Path(job.storage_path) != Path(path)
            or job.draft_document_id not in (None, doc.id)
            or (expected_source == 'draft_upload' and job.inbound_attachment_id is not None)
            or (job.order_id is not None and job.order_id != draft.order_id)
            or (job.order_document_id is not None and job.order_document_id != doc.order_document_id)):
        raise ResourceOwnershipError('draft_source_job_owner_or_binding_mismatch')
    return job


def validated_order_document_job(db, doc, order, path):
    """Order original metadata/source binding before any private byte read."""
    from pathlib import Path
    from sqlalchemy import select
    from app.models.client import Client
    from app.models.document_ingest import DocumentIngest
    from app.models.inbound_message import InboundMessage
    from app.models.inbound_message_attachment import InboundMessageAttachment
    from app.models.draft_document import DraftDocument
    from app.models.order_draft import OrderDraft

    if (order is None or not valid_client_id(order.client_id) or not valid_client_id(doc.client_id)
            or not valid_client_id(doc.id) or not valid_client_id(order.id) or doc.client_id != order.client_id
            or doc.order_id != order.id or db.get(Client, order.client_id) is None):
        raise ResourceOwnershipError('order_document_owner_mismatch')
    jobs = list(db.scalars(select(DocumentIngest).where(DocumentIngest.storage_path == str(path)).limit(2)))
    if len(jobs) != 1:
        raise ResourceOwnershipError('order_document_job_ambiguous')
    job = jobs[0]
    if (type(job.client_id) is not int or job.client_id != order.client_id
            or job.scan_status != 'CLEAN' or job.work_status != 'COMPLETE'
            or not isinstance(job.storage_path, str) or Path(job.storage_path) != Path(path)
            or not isinstance(job.sha256, str) or len(job.sha256) != 64
            or any(c not in '0123456789abcdef' for c in job.sha256)
            or job.sha256 != doc.sha256 or type(job.size_bytes) is not int
            or job.size_bytes <= 0 or job.size_bytes != doc.size
            or (job.order_id is not None and job.order_id != order.id)
            or (job.order_document_id is not None and job.order_document_id != doc.id)):
        raise ResourceOwnershipError('order_document_job_owner_or_metadata_mismatch')
    if job.source == 'inbound_attachment':
        attachment = db.get(InboundMessageAttachment, job.inbound_attachment_id) if job.inbound_attachment_id is not None else None
        message = db.get(InboundMessage, attachment.inbound_message_id) if attachment is not None else None
        if (attachment is None or message is None or message.client_id != order.client_id
                or message.order_id != order.id or attachment.attached_order_id != order.id
                or attachment.linked_document_id != doc.id or attachment.sha256 != job.sha256
                or attachment.size != job.size_bytes or not isinstance(attachment.storage_path, str)
                or Path(attachment.storage_path) != Path(path)):
            raise ResourceOwnershipError('order_document_inbound_source_mismatch')
        if job.draft_document_id is not None:
            source_doc = db.get(DraftDocument, job.draft_document_id)
            draft = db.get(OrderDraft, source_doc.draft_id) if source_doc is not None else None
            data = draft.extracted_data if draft is not None else None
            if (source_doc is None or source_doc.inbound_message_attachment_id != attachment.id
                    or not isinstance(data, dict) or type(data.get('client_id')) is not int
                    or data['client_id'] != order.client_id or draft.order_id != order.id
                    or source_doc.order_document_id not in (None, doc.id)):
                raise ResourceOwnershipError('order_document_secondary_draft_mismatch')
    elif job.source in {'order_upload', 'legacy_order_rescan'}:
        if (job.order_id != order.id or job.order_document_id != doc.id
                or job.inbound_attachment_id is not None or job.draft_document_id is not None):
            raise ResourceOwnershipError('order_document_direct_source_mismatch')
    elif job.source == 'draft_upload':
        source_doc = db.get(DraftDocument, job.draft_document_id) if job.draft_document_id is not None else None
        draft = db.get(OrderDraft, source_doc.draft_id) if source_doc is not None else None
        data = draft.extracted_data if draft is not None else None
        if (source_doc is None or not isinstance(data, dict) or type(data.get('client_id')) is not int
                or data['client_id'] != order.client_id or draft.order_id != order.id
                or source_doc.order_document_id != doc.id or source_doc.sha256 != job.sha256
                or source_doc.size_bytes != job.size_bytes or source_doc.inbound_message_attachment_id is not None
                or job.inbound_attachment_id is not None):
            raise ResourceOwnershipError('order_document_draft_source_mismatch')
    else:
        raise ResourceOwnershipError('order_document_source_unknown')
    return job
