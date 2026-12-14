"""Read-only reply monitoring and reminder proposals; never SMTP or Apply.

Only a sent/audited clarification + an exact reply reference in the same tenant
can settle waiting. Subjects, quoted addresses and automatic replies cannot.
"""
from datetime import datetime,timedelta,timezone
from email import policy
from email.parser import BytesHeaderParser
from email.utils import getaddresses
from pathlib import Path
import json,re

from sqlalchemy import select,text
from app.models.audit_log import AuditLog
from app.models.inbound_message import InboundMessage
from app.models import OrderDraft
from app.models.order import Order
from app.models.system_setting import SystemSetting
from app.domain.preparation import clarifications
from app.core.config import get_imap_storage_dir

POLL_SECONDS=300
REMINDER_SECONDS=3600
MAX_ROWS=500
MAX_HEADER_BYTES=65536
MESSAGE_ID=re.compile(r'<[^<>\s]{1,250}>',re.ASCII)

def utc(value):
    if isinstance(value,str):value=datetime.fromisoformat(value.replace('Z','+00:00'))
    if not isinstance(value,datetime):raise ValueError('correspondence_time_invalid')
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)

def addresses(values):
    if not isinstance(values,list) or len(values)>10:raise ValueError('duty_contacts_invalid')
    out=[]
    for value in values:
        if not isinstance(value,str) or len(value)>254 or re.fullmatch(r'[A-Za-z0-9.!#$%&\'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}',value,re.ASCII) is None:
            raise ValueError('duty_contact_invalid')
        normalized=value.lower()
        if normalized in out:raise ValueError('duplicate_duty_contact')
        out.append(normalized)
    return out

def client_policy(db,client_id):
    row=db.get(SystemSetting,'preparation_correspondence_policy:'+str(client_id))
    raw=row.value_json if row else {}
    if not isinstance(raw,dict) or set(raw)-{'version','duty_emails','automatic_reminders_enabled','automatic_questions_enabled'}:
        raise ValueError('correspondence_policy_invalid')
    version=raw.get('version',0);enabled=raw.get('automatic_reminders_enabled',False)
    if type(version) is not int or version<0 or type(enabled) is not bool:raise ValueError('correspondence_policy_invalid')
    automatic=raw.get('automatic_questions_enabled',False)
    if type(automatic) is not bool:raise ValueError('correspondence_policy_invalid')
    emails=addresses(raw.get('duty_emails',[]))
    return {'version':version,'duty_emails':emails,'automatic_reminders_enabled':enabled,
            'automatic_questions_enabled':automatic,
            'poll_seconds':POLL_SECONDS,'reminder_after_seconds':REMINDER_SECONDS,'maximum_reminders':1}

def sent_questions(db,client_id):
    rows=list(db.scalars(select(AuditLog).where(AuditLog.client_id==client_id,AuditLog.event_type=='email.sent').order_by(AuditLog.id.desc()).limit(MAX_ROWS+1)))
    out=[]
    for row in rows[:MAX_ROWS]:
        try:
            root=json.loads(row.meta_json);meta=root.get('meta',{})
            if root.get('template') not in {'customs_exit_office_question_v1','document_clarification_v1'}:continue
            if not all(type(meta.get(k)) is int and meta[k]>0 for k in ('draft_id','order_id')):continue
            draft=db.get(OrderDraft,meta['draft_id']);order=db.get(Order,meta['order_id'])
            if not draft or not order or order.client_id!=client_id or draft.order_id!=order.id:continue
            question=next((q for q in clarifications._ledger(draft)['items'] if q['id']==meta.get('question_id')),None)
            if question is None:continue
            if root.get('template')=='customs_exit_office_question_v1' and question['fields']!=['customs_office_of_exit']:continue
            message_id=meta.get('message_id','');recipient=meta.get('to','')
            if not MESSAGE_ID.fullmatch(message_id) or addresses([recipient])!=[recipient.lower()]:continue
            recipients=addresses(meta.get('recipients',[recipient.lower()]))
            if not recipients or recipient.lower() not in recipients:continue
            out.append({'audit_id':row.id,'client_id':client_id,'draft_id':draft.id,'order_id':order.id,
              'question_id':question['id'],'question_status':question['status'],'template':root['template'],
              'question_review_accepted':(question.get('review') or {}).get('accepted') is True
                and clarifications._review_binding_valid(question,client_id,draft.id)
                and clarifications._answer_source_valid(db,client_id,question,draft.id),
              'message_id':message_id,
              'sent_at':utc(row.ts_utc).isoformat(),'recipient':recipient.lower(),'recipients':recipients,
              'subject':root.get('subject',''),'reminder':meta.get('reminder') is True})
        except (ValueError,TypeError,KeyError):continue
    return out,len(rows)<=MAX_ROWS

def header_evidence(inbound):
    root=get_imap_storage_dir().resolve();path=Path(inbound.raw_storage_path or '')
    if not path.is_absolute() or path.suffix.lower()!='.eml':raise ValueError('unsafe_reply_source')
    path.relative_to(root)
    if path.resolve(strict=True)!=path:raise ValueError('unsafe_reply_source')
    current=path
    while current!=root:
        if current.is_symlink() or getattr(current,'is_junction',lambda:False)():raise ValueError('unsafe_reply_source')
        current=current.parent
    with path.open('rb') as stream:
        header=b''
        while len(header)<=MAX_HEADER_BYTES:
            line=stream.readline(MAX_HEADER_BYTES+1)
            header+=line
            if line in (b'\r\n',b'\n',b''):break
    if len(header)>MAX_HEADER_BYTES:raise ValueError('reply_header_limit')
    msg=BytesHeaderParser(policy=policy.default).parsebytes(header)
    senders=getaddresses(msg.get_all('From',[]))
    if len(senders)!=1:raise ValueError('ambiguous_reply_sender')
    refs=' '.join(str(msg.get(k,'')) for k in ('In-Reply-To','References'))
    return {'inbound_message_id':inbound.id,'client_id':inbound.client_id,'order_id':inbound.order_id,
      'sender':senders[0][1].lower(),'references':MESSAGE_ID.findall(refs),
      'automatic':str(msg.get('Auto-Submitted','no')).lower()!='no'
                   or str(msg.get('Content-Type','')).lower().startswith('multipart/report')
                   or str(msg.get('X-Autoreply','')).strip()!=''
                   or str(msg.get('X-Autorespond','')).strip()!='',
      'received_at':utc(inbound.created_at).isoformat()}

def matching_questions(sent,reply,duty_emails=()):
    if reply.get('automatic'):return []
    matches=[]
    for item in sent:
        if (reply.get('client_id')==item['client_id'] and item['message_id'] in reply.get('references',[])
            and reply.get('sender') in {item['recipient'],*item.get('recipients',[]),*duty_emails}
            and utc(reply['received_at'])>=utc(item['sent_at'])):
            matches.append(item)
    return matches

def reply_target(sent,reply,duty_emails=()):
    if reply.get('automatic') and any(s['client_id']==reply.get('client_id') and s['message_id'] in reply.get('references',[]) for s in sent):
        return {'state':'automatic_reply'}
    matches=matching_questions(sent,reply,duty_emails)
    if not matches:return {'state':'not_a_known_reply'}
    targets={(m['client_id'],m['order_id'],m['draft_id'],m['question_id']) for m in matches}
    if len(targets)!=1:return {'state':'ambiguous_reply'}
    return {'state':'matched','sent':matches[0]}

def bind_inbound_reply(db,inbound,*,repair_empty_auto_order=False):
    """Before auto-create; exact correspondence wins over a new-order subject.

    Existing links are never silently replaced. The explicit recovery option
    can repair only an empty, provably machine-created order for this message;
    that old order and its immutable creation history are retained.
    """
    if not inbound.client_id:return {'state':'not_a_known_reply'}
    sent,complete=sent_questions(db,inbound.client_id)
    if not sent:return {'state':'not_a_known_reply'}
    try:reply=header_evidence(inbound)
    except (ValueError,OSError):return {'state':'source_unavailable'}
    result=reply_target(sent,reply,client_policy(db,inbound.client_id)['duty_emails'])
    if not complete and result['state']=='not_a_known_reply':return {'state':'source_unavailable'}
    if result['state']!='matched':return result
    target=result['sent']
    if inbound.order_id==target['order_id']:
        from app.domain.preparation.correspondence_dispatch import bind_answer_in_session
        bound=bind_answer_in_session(db,target,inbound)
        if bound:
            from app.services.audit import log_event_system
            log_event_system(db,'preparation_clarification_answer_auto_bound',client_id=inbound.client_id,
                meta_dict={'inbound_message_id':inbound.id,'question_id':target['question_id'],
                    'draft_id':target['draft_id'],'order_id':inbound.order_id,'accepted':False})
        return {'state':'linked','order_id':inbound.order_id,'changed':bound}
    verified=clarifications._verified_inbound(db,inbound.client_id,inbound.id)
    locked=db.scalar(select(InboundMessage).where(InboundMessage.id==inbound.id).with_for_update())
    if locked.order_id!=reply['order_id']:raise ValueError('reply_order_changed')
    order=db.scalar(select(Order).where(Order.id==target['order_id']).with_for_update())
    if not order or order.client_id!=inbound.client_id:raise ValueError('reply_target_changed')
    previous=locked.order_id
    if previous is not None:
        if not repair_empty_auto_order:return {'state':'reply_order_conflict','order_id':previous}
        old=db.scalar(select(Order).where(Order.id==previous).with_for_update())
        if not old or old.client_id!=inbound.client_id or old.status!='new':raise ValueError('reply_existing_order_has_work')
        for query in (
          'select count(*) from order_drafts where order_id=:id',
          'select count(*) from order_documents where order_id=:id',
          'select count(*) from record_links where order_id=:id',
          'select count(*) from inbound_messages where order_id=:id and id<>:message_id'):
            if db.execute(text(query),{'id':previous,'message_id':inbound.id}).scalar_one():raise ValueError('reply_existing_order_has_work')
        created=False
        for raw in db.scalars(select(AuditLog.meta_json).where(AuditLog.client_id==inbound.client_id,AuditLog.event_type=='system.order.auto_create_from_inbound')):
            meta=json.loads(raw)
            if meta.get('order_id')==previous and meta.get('message_id')==inbound.id:created=True
        if not created:raise ValueError('reply_existing_order_not_proven_automatic')
    locked.order_id=order.id;db.flush()
    from app.domain.preparation.correspondence_dispatch import bind_answer_in_session
    answer_bound=bind_answer_in_session(db,target,locked)
    from app.services.audit import log_event_system
    log_event_system(db,'system.inbound_message.link_clarification_reply',client_id=inbound.client_id,
      meta_dict={'inbound_message_id':inbound.id,'question_id':target['question_id'],'draft_id':target['draft_id'],
        'order_id':order.id,'previous_order_id':previous,'sent_message_id':target['message_id'],
        'raw_eml_sha256':verified['raw_eml_sha256'],'original_preserved':True,
        'answer_bound':answer_bound,'answer_accepted':False,
        'reason':'exact_same_client_authorized_correspondence'})
    return {'state':'linked','order_id':order.id,'previous_order_id':previous,'changed':True}

def waiting_state(items,replies,policy,now,*,complete=True):
    now=utc(now);initial=min(items,key=lambda x:utc(x['sent_at']));due=utc(initial['sent_at'])+timedelta(seconds=REMINDER_SECONDS)
    result={**{k:initial[k] for k in ('client_id','draft_id','order_id','question_id','sent_at')},
      'reminder_due_at':due.isoformat(),'poll_seconds':POLL_SECONDS,'can_send':False,
      'reply_inbound_message_id':None,'duty_contacts_configured':bool(policy['duty_emails']),
      'automatic_reminders_enabled':policy['automatic_reminders_enabled'],'source_coverage_complete':complete}
    if any(i.get('question_status')=='answer_accepted' or
           (i.get('question_status')=='answer_reviewed' and i.get('question_review_accepted') is True)
           for i in items):result['status']='resolved'
    else:
        hits=[r for r in replies if matching_questions(items,r,policy['duty_emails'])]
        conflicts=[r for r in hits if r.get('order_id') not in (None,initial['order_id'])]
        if conflicts:result.update(status='reply_order_conflict',reply_inbound_message_id=conflicts[0]['inbound_message_id'])
        elif hits:result.update(status='reply_received_needs_review',reply_inbound_message_id=hits[0]['inbound_message_id'])
        elif not complete:result['status']='source_check_incomplete'
        elif now<due:result['status']='waiting_for_reply'
        elif any(i.get('reminder') for i in items):result['status']='reminder_already_sent_needs_operator'
        elif not policy['duty_emails']:result['status']='reminder_blocked_missing_duty_contacts'
        elif not policy['automatic_reminders_enabled']:result['status']='reminder_requires_approval'
        else:result['status']='reminder_due'
    return result

def inspect_client(db,client_id,*,draft_id=None,now=None):
    from app.core.config import settings
    from app.domain.preparation.correspondence_dispatch import inspect_deliveries,reply_mailbox_current
    now=utc(now or datetime.now(timezone.utc));policy=client_policy(db,client_id)
    sent,complete=sent_questions(db,client_id)
    if draft_id is not None:sent=[s for s in sent if s['draft_id']==draft_id]
    replies=[]
    if sent:
        earliest=min(utc(s['sent_at']) for s in sent)
        rows=list(db.scalars(select(InboundMessage).where(InboundMessage.client_id==client_id,InboundMessage.created_at>=earliest.replace(tzinfo=None)).order_by(InboundMessage.id.desc()).limit(MAX_ROWS+1)))
        complete=complete and len(rows)<=MAX_ROWS
        for inbound in rows[:MAX_ROWS]:
            try:
                reply=header_evidence(inbound)
                if not matching_questions(sent,reply,policy['duty_emails']):continue
                verified=clarifications._verified_inbound(db,client_id,inbound.id)
                if not verified['body'].strip():continue
                reply['raw_eml_sha256']=verified['raw_eml_sha256'];replies.append(reply)
            except (ValueError,OSError,clarifications.packages.DeclarationAttachmentError):complete=False
    grouped={}
    for item in sent:grouped.setdefault(item['question_id'],[]).append(item)
    states=[waiting_state(v,replies,policy,now,complete=complete) for v in grouped.values()]
    for state in states:
        if state['status']=='reminder_due' and not reply_mailbox_current(db,settings.CORRESPONDENCE_REPLY_TO,state['sent_at'],now):
            state['status']='reply_mailbox_check_required'
    return {'contract_version':1,'scope':'preparation_correspondence_waiting','client_id':client_id,
      'checked_at':now.isoformat(),'poll_seconds':POLL_SECONDS,'reminder_after_seconds':REMINDER_SECONDS,
      'monitor_enabled':settings.CORRESPONDENCE_MONITOR_ENABLED,
      'automatic_questions_enabled':settings.CORRESPONDENCE_AUTO_SEND_ENABLED and policy.get('automatic_questions_enabled',False),
      'automatic_reminders_enabled':settings.CORRESPONDENCE_AUTO_SEND_ENABLED and settings.CORRESPONDENCE_MONITOR_ENABLED and policy['automatic_reminders_enabled'],
      'deliveries':inspect_deliveries(db,client_id,draft_id),
      'source_coverage_complete':complete,
      'duty_contacts_status':'configured' if policy['duty_emails'] else 'todo','can_send':False,
      'items':states}

def inspect_draft(draft_id,actor_id):
    from app.domain.declarations import attachment_packager as packages
    with packages.SessionLocal() as db:
        draft,_,client=packages._context(db,draft_id,actor_id)
        return inspect_client(db,client,draft_id=draft.id)

def monitor_tick(factory):
    """Existing scheduler only; a nonblocking transaction advisory lock, no send."""
    with factory() as db:
        if db.get_bind().dialect.name!='postgresql':raise ValueError('monitor_pg_required')
        if not db.execute(text('select pg_try_advisory_xact_lock(7265130298198011)')).scalar_one():
            return {'state':'already_running','poll_seconds':POLL_SECONDS,'can_send':False}
        clients=list(db.scalars(select(AuditLog.client_id).where(AuditLog.event_type=='email.sent',AuditLog.client_id.is_not(None)).distinct().limit(101)))
        if len(clients)>100:raise ValueError('monitor_client_limit')
        reports=[inspect_client(db,cid) for cid in clients]
        return {'state':'checked','poll_seconds':POLL_SECONDS,'checked_at':datetime.now(timezone.utc).isoformat(),
                'clients':reports,'can_send':False}
