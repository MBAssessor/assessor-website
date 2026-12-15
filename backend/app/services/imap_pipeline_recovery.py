"""Prepared-original receipt/recovery; preserves existing immediate audit commits."""
from contextlib import contextmanager
import hashlib
import json
import os
import email
from pathlib import Path
from threading import RLock
from uuid import uuid4
from datetime import datetime, timezone

from sqlalchemy import select, text, func, cast, Integer
from sqlalchemy.dialects.postgresql import JSONB
from app.models.audit_log import AuditLog
from app.models.inbound_message import InboundMessage
from app.models.inbound_message_attachment import InboundMessageAttachment
from app.models.document_ingest import DocumentIngest
from app.models.order_draft import OrderDraft
from app.models.draft_document import DraftDocument
from app.models.order import Order
from app.models.order_document import OrderDocument
from app.services import document_pipeline as pipeline
from app.services.audit import log_event_system
from app.core.config import settings
from app.services.mime_attachment_filename import attachment_filename


class IngestRecoveryError(ValueError):
    pass


_LOCAL_LOCK = RLock()  # Nested mailbox/UID locks in SQLite-only unit fixtures.
PREPARED = "admin.inbound_message.originals_prepared"
FINAL = "admin.inbound_message.ingested"


@contextmanager
def provider_lock(db, identity):
    key = int.from_bytes(hashlib.sha256(("imap-originals-v1:"+identity).encode()).digest()[:8],"big",signed=True)
    if db.get_bind().dialect.name == "sqlite":
        if not _LOCAL_LOCK.acquire(blocking=False):raise IngestRecoveryError("provider_busy")
        try:yield lambda: None
        finally:_LOCAL_LOCK.release()
        return
    if db.get_bind().dialect.name != "postgresql":raise IngestRecoveryError("provider_lock_unavailable")
    # Dedicated connection stays checked out across all business/audit commits.
    with db.get_bind().connect() as connection:
        acquired=False
        try:
            acquired=connection.execute(text("SELECT pg_catalog.pg_try_advisory_lock(:key)"),{"key":key}).scalar_one()
            if acquired is not True:raise IngestRecoveryError("provider_busy")
            pid=connection.execute(text("SELECT pg_backend_pid()")).scalar_one()
            def check_lease():
                # Never silently reconnect to a different pooled backend after
                # losing the physical session that owns this advisory lock.
                if (connection.invalidated or connection.closed
                        or connection.execute(text("SELECT pg_backend_pid()")).scalar_one()!=pid):
                    raise IngestRecoveryError("provider_lease_lost")
            yield check_lease
        finally:
            if acquired:
                try:
                    if connection.execute(text("SELECT pg_catalog.pg_advisory_unlock(:key)"),{"key":key}).scalar_one() is not True:
                        raise IngestRecoveryError("provider_unlock_unavailable")
                except Exception:
                    connection.invalidate()
                    raise


def _sha(data):return hashlib.sha256(data).hexdigest()


def manifest(raw, parts):
    rows=[]
    for part in parts:
        payload=part.get_payload(decode=True) or b""
        rows.append({"filename":attachment_filename(part),"mime":part.get_content_type(),
                     "size":len(payload),"sha256":_sha(payload)})
    value={"raw_sha256":_sha(raw),"attachments":rows}
    return value,_sha(json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode())


def _receipt(db,event_type,inbound_id,identity_key="inbound_message_id"):
    if db.get_bind().dialect.name=="postgresql":
        identity=cast(AuditLog.meta_json,JSONB)[identity_key].astext.cast(Integer)
    else:identity=func.json_extract(AuditLog.meta_json,"$."+identity_key)
    values=list(db.scalars(select(AuditLog.meta_json).where(AuditLog.event_type==event_type,identity==inbound_id).order_by(AuditLog.id.desc()).limit(3)))
    result=[]
    for value in values:
        try:result.append(json.loads(value))
        except (ValueError,TypeError):raise IngestRecoveryError("ingest_receipt_invalid")
    return result


def _sync_original(path,root):
    # Source bytes and all created directory entries must survive power loss
    # before a prepared-receipt DB COMMIT can make them recoverable evidence.
    _read(path,root,pipeline.MAX_MESSAGE_BYTES)
    pipeline.sync_storage_path(path,root=root)


def _read(path,root,maximum):
    path=Path(path);root=Path(root).resolve()
    try:relative=path.relative_to(root)
    except ValueError:raise IngestRecoveryError("original_path_invalid")
    if not relative.parts or any(p in ("..",".") for p in relative.parts):raise IngestRecoveryError("original_path_invalid")
    current=root
    for part in relative.parts:
        current=current/part
        if current.is_symlink():raise IngestRecoveryError("original_path_invalid")
    flags=os.O_RDONLY|getattr(os,"O_NOFOLLOW",0)|getattr(os,"O_BINARY",0)
    with os.fdopen(os.open(path,flags),"rb") as source:data=source.read(maximum+1)
    if len(data)>maximum:raise IngestRecoveryError("original_size_invalid")
    return data


def _verify(db,inbound,expected,identity,root):
    if inbound.provider!="imap":raise IngestRecoveryError("ingest_provider_changed")
    receipts=_receipt(db,PREPARED,inbound.id)
    if (len(receipts)!=1 or receipts[0].get("manifest_sha256")!=identity
            or receipts[0].get("provider_message_id")!=inbound.provider_message_id
            or receipts[0].get("attachment_count")!=len(expected["attachments"])):
        raise IngestRecoveryError("legacy_or_partial_ingest_requires_review")
    if _sha(_read(inbound.raw_storage_path,root,pipeline.MAX_MESSAGE_BYTES))!=expected["raw_sha256"]:
        raise IngestRecoveryError("ingest_raw_changed")
    attachments=list(db.scalars(select(InboundMessageAttachment).where(InboundMessageAttachment.inbound_message_id==inbound.id).order_by(InboundMessageAttachment.id)))
    if len(attachments)!=len(expected["attachments"]):raise IngestRecoveryError("ingest_attachment_count_changed")
    jobs=[]
    for attachment,row in zip(attachments,expected["attachments"]):
        if (attachment.filename,attachment.content_type,attachment.size,attachment.sha256)!=(row["filename"],row["mime"],row["size"],row["sha256"]):
            raise IngestRecoveryError("ingest_attachment_changed")
        matching=list(db.scalars(select(DocumentIngest).where(DocumentIngest.inbound_attachment_id==attachment.id).limit(2)))
        if len(matching)!=1:raise IngestRecoveryError("ingest_outbox_ambiguous")
        job=matching[0]
        if (job is None or job.source!="inbound_attachment" or job.sha256!=attachment.sha256
                or job.size_bytes!=attachment.size or job.mime!=attachment.content_type
                or job.filename!=pipeline.safe_filename(attachment.filename)):
            raise IngestRecoveryError("ingest_outbox_changed")
        if attachment.storage_path!=job.storage_path:raise IngestRecoveryError("ingest_attachment_path_changed")
        original=_read(job.storage_path,root,pipeline.MAX_FILE_BYTES)
        if len(original)!=job.size_bytes or _sha(original)!=job.sha256:raise IngestRecoveryError("ingest_original_changed")
        if job.client_id not in (None,inbound.client_id):raise IngestRecoveryError("ingest_client_changed")
        jobs.append(job)
    return attachments,jobs


def ingest_message(db,service,msg,raw,parts,provider_id):
    if not service.storage_root.is_dir():raise IngestRecoveryError("storage_root_not_initialized")
    expected,identity=manifest(raw,parts)
    inbound=db.scalar(select(InboundMessage).where(InboundMessage.provider_message_id==provider_id))
    if inbound is None:
        inbound=InboundMessage(provider="imap",provider_message_id=provider_id,
            from_email=(msg.get("From") or "").strip(),subject=(msg.get("Subject") or "").strip() or None,
            received_at=service._parse_date(msg.get("Date")),status="new")
        db.add(inbound);db.flush()
        from app.services import storage_budget
        # UIDVALIDITY changes never reset the physical mailbox storage bucket.
        mailbox_key=':'.join(service._normalize_key_part(v) for v in
                             (service.host,service.username,service.mailbox))
        quota_context={'mailbox':mailbox_key,
                       'sender':service._normalize_sender_email(inbound.from_email)}
        rawdir=service.storage_root/"imap"/"raw"
        rawpath=rawdir/(uuid4().hex+".eml")
        reservation=storage_budget.reserve(service.storage_root,rawpath,len(raw),jobs=1,context=quota_context)
        rawdir.mkdir(parents=True,exist_ok=True,mode=0o700)
        with rawpath.open("xb") as destination:destination.write(raw);destination.flush();os.fsync(destination.fileno())
        os.chmod(rawpath,0o600);inbound.raw_storage_path=str(rawpath)
        _sync_original(rawpath,service.storage_root)
        storage_budget.written(reservation)
        for part in parts:
            data=part.get_payload(decode=True) or b""
            filename=attachment_filename(part)
            meta=pipeline.store_bytes(data,filename,part.get_content_type(),root=service.storage_root,quota_context=quota_context)
            attachment=InboundMessageAttachment(inbound_message_id=inbound.id,filename=filename,
                content_type=part.get_content_type(),size=len(data),sha256=meta["sha256"],storage_path=meta["storage_path"])
            db.add(attachment);db.flush()
            job=pipeline.enqueue(db,meta,source="inbound_attachment",inbound_attachment_id=attachment.id)
            job.work_status="BLOCKED";job.error_code="ingest_completion_pending"
        _sync_original(rawpath,service.storage_root)
        for job in db.scalars(select(DocumentIngest).join(InboundMessageAttachment,
                InboundMessageAttachment.id==DocumentIngest.inbound_attachment_id).where(
                InboundMessageAttachment.inbound_message_id==inbound.id)):
            _sync_original(job.storage_path,service.storage_root)
        # First COMMIT includes every source/outbox pair and the immutable raw.
        log_event_system(db,PREPARED,meta_dict={"inbound_message_id":inbound.id,
            "provider_message_id":provider_id,"manifest_sha256":identity,"attachment_count":len(parts)})
    attachments,jobs=_verify(db,inbound,expected,identity,service.storage_root)
    finals=_receipt(db,FINAL,inbound.id)
    if finals:
        if (len(finals)!=1 or finals[0].get("manifest_sha256")!=identity
                or finals[0].get("provider_message_id")!=provider_id
                or finals[0].get("attachment_count")!=len(parts)):raise IngestRecoveryError("ingest_final_receipt_invalid")
        _verify_draft(db,inbound,attachments,required=bool(attachments and inbound.client_id is not None))
        return False
    service._maybe_auto_assign_client(db,inbound=inbound)
    if inbound.client_id is not None:
        if type(inbound.client_id) is not int:raise IngestRecoveryError("ingest_client_invalid")
        # A legacy From-derived association is not a trusted intake identity.
        # Complete/operator-assigned mail uses the protected operator workflow;
        # an unfinished tenant-bound automatic intake requires review.
        raise IngestRecoveryError("manual_source_client_binding_required")
    service._maybe_auto_create_order(db,inbound=inbound,attachments_count=len(attachments))
    if inbound.order_id is not None:
        order=db.get(Order,inbound.order_id)
        if order is None or order.client_id!=inbound.client_id:raise IngestRecoveryError("ingest_order_client_mismatch")
    if attachments and inbound.client_id is not None:
        draft=_verify_draft(db,inbound,attachments,required=False)
        if draft is None:
            from app.domain.drafts.service import _create_draft_from_inbound
            _create_draft_from_inbound(
                db,
                inbound_message_id=inbound.id,
                force_recreate=False,
                authorized_client_id=inbound.client_id,
            )
        _verify_draft(db,inbound,attachments,required=True)
    else:
        for job in jobs:job.work_status="BLOCKED";job.error_code="source_client_unassigned"
    log_event_system(db,FINAL,client_id=inbound.client_id,meta_dict={"inbound_message_id":inbound.id,
        "provider_message_id":provider_id,"manifest_sha256":identity,"attachment_count":len(parts)})
    return True


def _verify_draft(db,inbound,attachments,required):
    drafts=list(db.scalars(select(OrderDraft).where(OrderDraft.inbound_message_id==inbound.id)))
    if not drafts:
        if required:raise IngestRecoveryError("ingest_draft_missing")
        return None
    if len(drafts)!=1:raise IngestRecoveryError("ingest_draft_ambiguous")
    draft=drafts[0]
    if (draft.order_id!=inbound.order_id or not isinstance(draft.extracted_data,dict)
            or type(draft.extracted_data.get("client_id")) is not int
            or draft.extracted_data["client_id"]!=inbound.client_id):raise IngestRecoveryError("ingest_draft_client_changed")
    docs=list(db.scalars(select(DraftDocument).where(DraftDocument.draft_id==draft.id,
                                                 DraftDocument.inbound_message_attachment_id.is_not(None))))
    by_source={d.inbound_message_attachment_id:d for d in docs}
    if len(docs)!=len(attachments) or len(by_source)!=len(docs):raise IngestRecoveryError("ingest_draft_sources_changed")
    for attachment in attachments:
        doc=by_source.get(attachment.id)
        if doc is None or (doc.filename,doc.mime_type,doc.size_bytes,doc.sha256)!=(attachment.filename,attachment.content_type,attachment.size,attachment.sha256):
            raise IngestRecoveryError("ingest_draft_source_changed")
        root=pipeline.get_imap_storage_dir().resolve()
        try:storage_key=Path(attachment.storage_path).relative_to(root).as_posix()
        except ValueError:raise IngestRecoveryError("ingest_draft_path_invalid")
        if doc.storage_key!=storage_key:raise IngestRecoveryError("ingest_draft_path_changed")
    return draft


def link_completed(db,ingest_id,service_class):
    """One already-published source → one legacy order doc, then classification.

    Called in a fresh Session after pipeline publication COMMIT. The first link
    audit commits both the new business row and attachment linkage together.
    Classification retains the previous, separately audited filename rules.
    """
    if not settings.INBOUND_AUTO_LINK_DOCUMENTS:return False
    job=db.scalar(select(DocumentIngest).where(DocumentIngest.id==ingest_id).with_for_update())
    if job is None or job.source!="inbound_attachment" or job.scan_status!="CLEAN" or job.work_status!="COMPLETE":return False
    attachment=db.scalar(select(InboundMessageAttachment).where(InboundMessageAttachment.id==job.inbound_attachment_id).with_for_update())
    if attachment is None:raise IngestRecoveryError("link_attachment_missing")
    inbound=db.scalar(select(InboundMessage).where(InboundMessage.id==attachment.inbound_message_id).with_for_update())
    if inbound is None:raise IngestRecoveryError("link_inbound_missing")
    if inbound.client_id is None or inbound.order_id is None:return False
    if type(inbound.client_id) is not int or job.client_id!=inbound.client_id:raise IngestRecoveryError("link_client_mismatch")
    order=db.scalar(select(Order).where(Order.id==inbound.order_id).with_for_update())
    if order is None or order.client_id!=inbound.client_id:raise IngestRecoveryError("link_order_mismatch")
    root=pipeline.get_imap_storage_dir().resolve()
    raw=_read(inbound.raw_storage_path,root,pipeline.MAX_MESSAGE_BYTES)
    message=email.message_from_bytes(raw)
    parts=list(service_class._iter_attachments(None,message))
    expected,identity=manifest(raw,parts)
    attachments,_=_verify(db,inbound,expected,identity,root)
    final=_receipt(db,FINAL,inbound.id)
    if (len(final)!=1 or final[0].get("manifest_sha256")!=identity
            or final[0].get("provider_message_id")!=inbound.provider_message_id
            or final[0].get("attachment_count")!=len(parts)):
        raise IngestRecoveryError("link_final_receipt_required")
    _verify_draft(db,inbound,attachments,required=True)
    if (attachment.sha256,attachment.size,attachment.storage_path)!=(job.sha256,job.size_bytes,job.storage_path):
        raise IngestRecoveryError("link_source_mismatch")
    pipeline.verified_bytes(job)
    drafts=list(db.scalars(select(OrderDraft).where(OrderDraft.inbound_message_id==inbound.id)))
    if len(drafts)!=1 or drafts[0].extracted_data.get("client_id")!=job.client_id:raise IngestRecoveryError("link_draft_client_mismatch")
    docs=list(db.scalars(select(DraftDocument).where(DraftDocument.draft_id==drafts[0].id,
                                                  DraftDocument.inbound_message_attachment_id==attachment.id)))
    if len(docs)!=1 or docs[0].sha256!=job.sha256:raise IngestRecoveryError("link_draft_source_mismatch")
    changed=False
    if attachment.linked_document_id is not None:
        document=db.scalar(select(OrderDocument).where(OrderDocument.id==attachment.linked_document_id).with_for_update())
        if document is None or (document.order_id,document.client_id,document.sha256,document.storage_path)!=(inbound.order_id,inbound.client_id,job.sha256,job.storage_path):
            raise IngestRecoveryError("link_existing_document_mismatch")
        if attachment.attached_order_id!=inbound.order_id:raise IngestRecoveryError("link_existing_order_mismatch")
    else:
        if attachment.attached_order_id is not None:raise IngestRecoveryError("link_partial_attachment")
        actor=service_class._resolve_system_user_id(db)
        if actor is None:raise IngestRecoveryError("link_active_actor_missing")
        document=OrderDocument(order_id=inbound.order_id,client_id=inbound.client_id,doc_type="other",
            filename_original=attachment.filename,mime=attachment.content_type or "application/octet-stream",
            size=attachment.size,sha256=attachment.sha256,storage_path=attachment.storage_path,uploaded_by_user_id=actor)
        db.add(document);db.flush()
        attachment.linked_document_id=document.id;attachment.attached_order_id=inbound.order_id
        attachment.attached_at=datetime.now(timezone.utc)
        log_event_system(db,"system.order_document.link_from_inbound",client_id=inbound.client_id,
            meta_dict={"message_id":inbound.id,"order_id":inbound.order_id,"ingest_id":job.id,
                       "order_document_id":document.id,"attachments_linked_count":1,"reason":"verified_clean_original"})
        changed=True
    # Existing helper is pure filename classification + its own immediate audit.
    service_class._maybe_auto_classify_document(None,db,inbound=inbound,doc=document)
    if settings.INBOUND_AUTO_CLASSIFY_DOCUMENTS and not document.doc_type_code:
        # An explicit terminal observation prevents old no-match documents
        # from occupying every bounded reconciliation slot forever.
        observation={"order_document_id":document.id,"sha256":document.sha256,
                     "filename":document.filename_original,"mime":document.mime,
                     "subject":inbound.subject or "","reason":"filename_rules_no_match"}
        previous=_receipt(db,"system.order_document.auto_classify_no_match",document.id,"order_document_id")
        if not any(all(item.get(k)==v for k,v in observation.items()) for item in previous):
            log_event_system(db,"system.order_document.auto_classify_no_match",client_id=inbound.client_id,meta_dict=observation)
    return changed


def reconcile_completed(factory,service_class,*,limit=5):
    if not settings.INBOUND_AUTO_LINK_DOCUMENTS:return 0
    if type(limit) is not int or not 1<=limit<=20:raise ValueError("reconcile_limit_invalid")
    with factory() as db:
        def value(key):
            if db.get_bind().dialect.name=="postgresql":return cast(AuditLog.meta_json,JSONB)[key].astext
            return func.json_extract(AuditLog.meta_json,"$."+key)
        query=select(DocumentIngest.id).join(InboundMessageAttachment,InboundMessageAttachment.id==DocumentIngest.inbound_attachment_id).join(
            InboundMessage,InboundMessage.id==InboundMessageAttachment.inbound_message_id).outerjoin(
            OrderDocument,OrderDocument.id==InboundMessageAttachment.linked_document_id).where(
            DocumentIngest.source=="inbound_attachment",DocumentIngest.scan_status=="CLEAN",DocumentIngest.work_status=="COMPLETE",
            InboundMessage.client_id.is_not(None),InboundMessage.order_id.is_not(None))
        pending=InboundMessageAttachment.linked_document_id.is_(None)
        if settings.INBOUND_AUTO_CLASSIFY_DOCUMENTS:
            observed=select(AuditLog.id).where(
                AuditLog.event_type=="system.order_document.auto_classify_no_match",
                cast(value("order_document_id"),Integer)==OrderDocument.id,
                value("sha256")==OrderDocument.sha256,value("filename")==OrderDocument.filename_original,
                value("mime")==OrderDocument.mime,value("subject")==func.coalesce(InboundMessage.subject,"")).exists()
            pending=pending|(OrderDocument.doc_type_code.is_(None)&~observed)
        # Durable audit ordering gives every source a turn even when the first
        # batch contains permanently blocked legacy/corrupt entries. Failed
        # attempts rotate behind never-attempted and older-attempted sources;
        # this does not depend on cron frequency or an in-memory cursor.
        last_failure=select(func.max(AuditLog.id)).where(
            AuditLog.event_type=="document.inbound_link_deferred",
            cast(value("ingest_id"),Integer)==DocumentIngest.id).correlate(DocumentIngest).scalar_subquery()
        ids=list(db.scalars(query.where(pending).order_by(last_failure.asc().nullsfirst(),DocumentIngest.id).limit(limit)))
    changed=0
    for identity in ids:
        with factory() as db:
            try:changed+=bool(link_completed(db,identity,service_class))
            except Exception:
                db.rollback()
                # Original CLEAN publication is immutable and is never changed
                # to FAILED by a later legacy-link failure. Next tick can retry.
                log_event_system(db,"document.inbound_link_deferred",meta_dict={"ingest_id":identity,"error_code":"verified_link_retry_required"})
    return changed
