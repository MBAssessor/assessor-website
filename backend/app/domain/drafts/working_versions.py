"""One same-Order preparation workspace. Caller owns transaction and audit."""
from copy import deepcopy
from pathlib import Path
from sqlalchemy import select
from app.core.client_resource_access import require_draft_resource,validated_draft_document_job
from app.core.config import get_imap_storage_dir
from app.models.order_draft import OrderDraft
from app.models.draft_document import DraftDocument
from app.models.order import Order
from app.models.preparation_working_version import PreparationWorkingVersion
from app.domain.drafts.working_sources import require,positive,digest,parent_snapshot,relation,WorkingVersionConflict
from app.domain.document_register.saved_review import saved_registry_snapshot
from app.services.audit import log_event

def _context(db,parent_id,actor,*,lock=False):
    require(positive(parent_id),'working_parent_id_invalid')
    query=select(OrderDraft).where(OrderDraft.id==parent_id)
    if lock:query=query.with_for_update().execution_options(populate_existing=True)
    parent=db.scalar(query)
    require(parent is not None,'working_parent_not_found')
    docs=list(db.scalars(select(DraftDocument).where(DraftDocument.draft_id==parent.id).order_by(DraftDocument.id).limit(31)))
    client_id=require_draft_resource(db,parent,actor,docs)
    snapshot=parent_snapshot(db,parent,client_id,docs)
    return parent,docs,client_id,snapshot

def _view(db,parent,docs,client_id,snapshot,link):
    if link is not None:
        child=db.get(OrderDraft,link.working_draft_id)
        require(child is not None and child.order_id==parent.order_id and child.inbound_message_id is None
            and link.parent_draft_id==parent.id and link.client_id==client_id and link.order_id==parent.order_id
            and type(child.extracted_data) is dict and type(child.extracted_data.get('client_id')) is int
            and child.extracted_data['client_id']==client_id
            and (link.state=='active' and child.status=='draft' or link.state=='parked_rollback' and child.status=='confirmed')
            and digest(snapshot)==link.parent_source_sha256,'working_version_owner_mismatch')
    return dict(parent_draft_id=parent.id,order_id=parent.order_id,client_id=client_id,
        parent_source_sha256=digest(snapshot),working_draft_id=link.working_draft_id if link else None,
        state=link.state if link else 'not_created',can_create=link is None,
        parent_saved_register=saved_registry_snapshot(parent,client_id,docs),
        inherited_facts_scope='HISTORICAL_SOURCE_REQUIRES_NEW_REVIEW',new_order_permitted=False)

def inspect(db,parent_id,actor):
    parent,docs,client_id,snapshot=_context(db,parent_id,actor)
    link=db.scalar(select(PreparationWorkingVersion).where(PreparationWorkingVersion.order_id==parent.order_id))
    return _view(db,parent,docs,client_id,snapshot,link)

def create(db,parent_id,actor,request,payload,*,audit=None):
    parent,docs,client_id,snapshot=_context(db,parent_id,actor,lock=True)
    # Cross-parent requests for one Order serialize at this existing owner row.
    db.scalar(select(Order).where(Order.id==parent.order_id).with_for_update())
    existing=db.scalar(select(PreparationWorkingVersion).where(PreparationWorkingVersion.order_id==parent.order_id))
    if existing is not None:
        require(existing.request_id==str(payload.request_id) and existing.parent_source_sha256==payload.expected_parent_source_sha256
            and existing.created_by_user_id==actor.id,'working_version_already_exists_use_existing')
        if audit is not None:audit.replay()
        return _view(db,parent,docs,client_id,snapshot,existing)
    require(payload.reviewed_source is True and payload.expected_parent_source_sha256==digest(snapshot),'working_parent_source_changed')
    for doc in docs:
        # Metadata only: source/owner/CLEAN/COMPLETE, no bytes or reprocessing.
        job=validated_draft_document_job(db,doc,client_id,get_imap_storage_dir()/doc.storage_key)
        proof=next(f for f in snapshot['documents'] if f['parent_document_id']==doc.id)
        import hashlib
        require(hashlib.sha256(job.storage_path.encode()).hexdigest()==proof['published_path_sha256'],'working_published_source_path_mismatch')
    child=OrderDraft(order_id=parent.order_id,inbound_message_id=None,status='draft',
        extracted_data={'client_id':client_id,'source':'linked_preparation_working_version'},reviewer_notes=None)
    db.add(child);db.flush();mapping=[]
    proofs={f['parent_document_id']:f for f in snapshot['documents']}
    for original in docs:
        alias=DraftDocument(draft_id=child.id,inbound_message_attachment_id=None,
            order_document_id=proofs[original.id]['order_document_id'],doc_code=original.doc_code,
            filename=original.filename,mime_type=original.mime_type,size_bytes=original.size_bytes,
            sha256=original.sha256,storage_key=original.storage_key,extracted_fields=deepcopy(original.extracted_fields),status=original.status)
        db.add(alias);db.flush();mapping.append(dict(working_document_id=alias.id,parent_document_id=original.id))
    link=PreparationWorkingVersion(working_draft_id=child.id,parent_draft_id=parent.id,
        order_id=parent.order_id,client_id=client_id,request_id=str(payload.request_id),
        parent_source_sha256=digest(snapshot),document_map=mapping,state='active',created_by_user_id=actor.id)
    db.add(link);db.flush()
    require(digest(parent_snapshot(db,parent,client_id,docs))==link.parent_source_sha256,'working_parent_source_changed')
    (audit.record if audit is not None else log_event)(db,'preparation.working_version.created',client_id,actor.id,request,
        {'actor_client_id':actor.client_id,'target_client_id':client_id,'parent_draft_id':parent.id,
         'working_draft_id':child.id,'order_id':parent.order_id,'request_id':str(payload.request_id),
         'parent_source_sha256':link.parent_source_sha256,'document_map':mapping},commit=False)
    return _view(db,parent,docs,client_id,snapshot,link)

def describe_working(db,draft,actor):
    link=relation(db,draft.id)
    if link is None:return None
    parent,docs,client_id,snapshot=_context(db,link.parent_draft_id,actor)
    return _view(db,parent,docs,client_id,snapshot,link)

def park_for_code_rollback(db,working_id,actor,request,expected_parent_sha):
    """Own-reverse prerequisite, not a public endpoint or general state editor.

    Old retained Confirm returns an existing Order for confirmed rows. Retain
    lineage and park only this exact newly-created workspace before reversing
    the compatibility guard. Never touch its confirmed parent or saved data.
    """
    child=db.scalar(select(OrderDraft).where(OrderDraft.id==working_id).with_for_update())
    require(child is not None,'working_version_not_found')
    link=relation(db,working_id)
    require(link is not None and link.parent_source_sha256==expected_parent_sha,'working_rollback_source_mismatch')
    require_draft_resource(db,child,actor)
    require(child.order_id==link.order_id and child.status=='draft' and link.state=='active','working_rollback_state_mismatch')
    child.status='confirmed';link.state='parked_rollback';db.flush()
    log_event(db,'preparation.working_version.parked_for_code_rollback',link.client_id,actor.id,request,
        {'actor_client_id':actor.client_id,'target_client_id':link.client_id,'working_draft_id':child.id,
         'parent_draft_id':link.parent_draft_id,'order_id':link.order_id,'parent_source_sha256':expected_parent_sha,
         'reason':'OLD_CONFIRM_COMPATIBILITY_ONLY_NOT_NEW_APPROVAL'},commit=False)
