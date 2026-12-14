"""Immutable source aliases for explicitly linked preparation working drafts."""
import hashlib,json
from sqlalchemy import select
from app.models.preparation_working_version import PreparationWorkingVersion
from app.models.order_draft import OrderDraft
from app.models.draft_document import DraftDocument
from app.models.order import Order
from app.models.inbound_message import InboundMessage
from app.models.inbound_message_attachment import InboundMessageAttachment
from app.models.order_document import OrderDocument

class WorkingVersionConflict(ValueError):pass
def require(value,code):
    if not value:raise WorkingVersionConflict(code)
def positive(v):return type(v) is int and v>0
def digest(value):
    raw=json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=True,allow_nan=False).encode()
    require(len(raw)<=8_000_000,'working_source_budget')
    return hashlib.sha256(raw).hexdigest()
def relation(db,draft_id):return db.get(PreparationWorkingVersion,draft_id)

def parent_snapshot(db,parent,client_id,docs=None):
    require(parent is not None and parent.status=='confirmed' and positive(parent.id)
        and positive(parent.order_id) and positive(parent.inbound_message_id)
        and type(parent.extracted_data) is dict and type(parent.extracted_data.get('client_id')) is int
        and parent.extracted_data['client_id']==client_id,'working_parent_invalid')
    require(relation(db,parent.id) is None,'working_parent_cannot_be_working_version')
    order=db.get(Order,parent.order_id);message=db.get(InboundMessage,parent.inbound_message_id)
    require(order is not None and order.client_id==client_id and message is not None
        and message.client_id==client_id and message.order_id==order.id,'working_parent_order_owner_mismatch')
    if docs is None:
        docs=list(db.scalars(select(DraftDocument).where(DraftDocument.draft_id==parent.id).order_by(DraftDocument.id).limit(31)))
    require(0<len(docs)<=30 and len({d.id for d in docs})==len(docs),'working_source_documents_invalid')
    files=[]
    for d in docs:
        require(d.draft_id==parent.id and positive(d.inbound_message_attachment_id),'working_source_attachment_required')
        attachment=db.get(InboundMessageAttachment,d.inbound_message_attachment_id)
        od=db.get(OrderDocument,attachment.linked_document_id) if attachment is not None and positive(attachment.linked_document_id) else None
        require(attachment is not None and attachment.inbound_message_id==message.id
            and attachment.attached_order_id==order.id and od is not None
            and od.order_id==order.id and od.client_id==client_id
            and d.sha256==attachment.sha256==od.sha256 and d.size_bytes==attachment.size==od.size
            and type(attachment.storage_path) is str and attachment.storage_path
            and attachment.storage_path==od.storage_path
            and d.order_document_id in (None,od.id),'working_source_order_document_mismatch')
        require(type(d.sha256) is str and len(d.sha256)==64 and all(c in '0123456789abcdef' for c in d.sha256)
            and type(d.size_bytes) is int and d.size_bytes>0 and d.status not in {'pending','blocked'}
            and type(d.storage_key) is str and d.storage_key,'working_source_not_ready')
        files.append(dict(parent_document_id=d.id,order_document_id=od.id,attachment_id=attachment.id,
            sha256=d.sha256,size_bytes=d.size_bytes,storage_key=d.storage_key,doc_code=d.doc_code,
            filename=d.filename,mime_type=d.mime_type,status=d.status,metadata_sha256=digest(d.extracted_fields),
            published_path_sha256=hashlib.sha256(attachment.storage_path.encode()).hexdigest()))
    require(sum(f['size_bytes'] for f in files)<=35*1024*1024,'working_source_byte_budget')
    return dict(parent_draft_id=parent.id,order_id=order.id,client_id=client_id,message_id=message.id,
        parent_data_sha256=digest(parent.extracted_data),documents=files)

def source_pair(db,draft,doc,client_id):
    """Return the exact original only for a validated persisted source mapping.

    No role grant or file read occurs here; existing callers still authorize
    the working resource and validate the original job before bytes.
    """
    link=relation(db,draft.id)
    if link is None:return None
    require(link.state=='active' and draft.status=='draft' and draft.inbound_message_id is None
        and link.client_id==client_id and draft.order_id==link.order_id
        and doc.draft_id==draft.id and doc.inbound_message_attachment_id is None,'working_source_context_invalid')
    parent=db.get(OrderDraft,link.parent_draft_id)
    snapshot=parent_snapshot(db,parent,client_id)
    require(digest(snapshot)==link.parent_source_sha256,'working_parent_source_changed')
    require(type(link.document_map) is list and len(link.document_map)==len(snapshot['documents'])
        and all(type(r) is dict and set(r)=={'working_document_id','parent_document_id'}
            and positive(r['working_document_id']) and positive(r['parent_document_id']) for r in link.document_map)
        and len({r['working_document_id'] for r in link.document_map})==len(link.document_map)
        and {r['parent_document_id'] for r in link.document_map}=={p['parent_document_id'] for p in snapshot['documents']},'working_document_map_invalid')
    children=list(db.scalars(select(DraftDocument).where(DraftDocument.draft_id==draft.id).limit(31)))
    require({d.id for d in children}=={r['working_document_id'] for r in link.document_map}
        and len(children)==len(link.document_map),'working_document_map_invalid')
    mapped=[r for r in link.document_map if type(r) is dict and r.get('working_document_id')==doc.id]
    require(len(mapped)==1 and set(mapped[0])=={'working_document_id','parent_document_id'},'working_document_map_invalid')
    original=db.get(DraftDocument,mapped[0]['parent_document_id'])
    proof=next((f for f in snapshot['documents'] if f['parent_document_id']==mapped[0]['parent_document_id']),None)
    require(original is not None and proof is not None and original.draft_id==parent.id
        and doc.order_document_id==proof['order_document_id']
        and (doc.sha256,doc.size_bytes,doc.storage_key,doc.doc_code,doc.filename,doc.mime_type,doc.status)==
            (original.sha256,original.size_bytes,original.storage_key,original.doc_code,original.filename,original.mime_type,original.status)
        and digest(doc.extracted_fields)==proof['metadata_sha256'],'working_document_source_mismatch')
    return parent,original

def lineage_snapshot(db,draft,client_id):
    link=relation(db,draft.id)
    if link is None:return None
    parent=db.get(OrderDraft,link.parent_draft_id)
    actual=digest(parent_snapshot(db,parent,client_id))
    require(actual==link.parent_source_sha256 and link.client_id==client_id
        and draft.order_id==link.order_id and link.state=='active','working_parent_source_changed')
    return dict(parent_draft_id=link.parent_draft_id,order_id=link.order_id,
        parent_source_sha256=actual,document_map=link.document_map,state=link.state)
