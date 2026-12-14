"""Explicit reviewed shipment projection. Originals, old summaries and Records stay intact."""
from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal, localcontext
from typing import Annotated, Literal
import re

from pydantic import Field, StrictBool, StrictInt, StrictStr, field_validator, model_validator, model_serializer
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.domain.declarations import attachment_packager as packages
from app.domain.document_register import goods, preview, reviews
from app.domain.document_register.contracts import StrictContract, _uuid, _safe

KEY = '_document_register_shipment_v1'
SCOPE = 'document_register_shipment'
SHA = Annotated[StrictStr, Field(pattern=r'^[0-9a-f]{64}$', max_length=64)]
Positive = Annotated[StrictInt, Field(gt=0)]
Reason = Annotated[StrictStr, Field(min_length=3, max_length=1000)]
FIELDS = {'currency', 'total_amount', 'incoterm', 'incoterm_place', 'gross_weight',
          'net_weight', 'package_count', 'vehicle'}
INVOICE_FIELDS = {'currency', 'total_amount', 'incoterm'}
AGGREGATES = {'total_amount', 'gross_weight', 'net_weight', 'package_count'}


def _fail(code):
    raise packages.DeclarationAttachmentConflictError('document_register_shipment_' + code)


def _reason(value):
    _safe(value)
    if value != value.strip() or len(value) < 3:
        raise ValueError('shipment_reason_required')
    return value


class AutomaticShipmentCandidate(StrictContract):
    candidate_id: SHA
    proposal_fingerprint: SHA


class ShipmentField(StrictContract):
    field: Literal['currency', 'total_amount', 'incoterm', 'incoterm_place', 'gross_weight',
                   'net_weight', 'package_count', 'vehicle']
    value: Annotated[StrictStr, Field(min_length=1, max_length=300)]
    logical_document_id: StrictStr
    page: Annotated[StrictInt, Field(ge=1, le=20)]
    reason: Reason
    automatic_candidate: AutomaticShipmentCandidate | None = None

    @model_serializer(mode='wrap')
    def historical_shape(self,handler):
        data=handler(self)
        if self.automatic_candidate is None:data.pop('automatic_candidate',None)
        return data

    _id = field_validator('logical_document_id')(_uuid)
    _reason = field_validator('reason')(_reason)

    @model_validator(mode='after')
    def normalized(self):
        _safe(self.value)
        if self.value != self.value.strip():
            raise ValueError('shipment_value_whitespace')
        if self.field in {'total_amount', 'gross_weight', 'net_weight'}:
            if re.fullmatch(r'[0-9]{1,16}(?:\.[0-9]{1,6})?', self.value, re.ASCII) is None:
                raise ValueError('shipment_decimal_required')
            if self.field == 'total_amount':
                with localcontext() as ctx:
                    ctx.prec = 80
                    if Decimal(self.value) != Decimal(self.value).quantize(Decimal('.01')):
                        raise ValueError('shipment_amount_precision')
        if self.field == 'package_count' and re.fullmatch(r'[0-9]{1,9}', self.value, re.ASCII) is None:
            raise ValueError('shipment_package_count')
        if self.field == 'currency' and re.fullmatch(r'[A-Z]{3}', self.value, re.ASCII) is None:
            raise ValueError('shipment_currency')
        if self.field == 'incoterm' and self.value not in {'EXW','FCA','CPT','CIP','DAP','DPU','DDP','FAS','FOB','CFR','CIF'}:
            raise ValueError('shipment_incoterm')
        if self.field == 'incoterm_place' and len(self.value) > 35:
            raise ValueError('shipment_location_too_long')
        return self


class ShipmentApplyIn(StrictContract):
    request_id: StrictStr
    expected_revision: Annotated[StrictInt, Field(ge=0, le=20)]
    expected_registry_revision: Positive
    expected_goods_revision: Positive
    expected_source_fingerprint: SHA
    line_ids: Annotated[list[StrictStr], Field(min_length=1, max_length=200)]
    fields: Annotated[list[ShipmentField], Field(max_length=8)]
    reviewed: StrictBool
    reason: Reason
    _id = field_validator('request_id')(_uuid)
    _reason = field_validator('reason')(_reason)

    @model_validator(mode='after')
    def explicit_selection(self):
        if self.reviewed is not True:
            raise ValueError('shipment_explicit_review_required')
        if len(set(self.line_ids)) != len(self.line_ids):
            raise ValueError('shipment_duplicate_lines')
        for identity in self.line_ids:
            _uuid(identity)
        if len({f.field for f in self.fields}) != len(self.fields):
            raise ValueError('shipment_duplicate_fields')
        return self


class ShipmentProposalIn(StrictContract):
    expected_revision: Positive
    reviewed: StrictBool

    @field_validator('reviewed')
    @classmethod
    def explicit(cls, value):
        if value is not True:
            raise ValueError('shipment_explicit_review_required')
        return value


class ShipmentFormSourceIn(StrictContract):
    source_kind: Literal['document_register_shipment']
    draft_id: Positive
    expected_shipment_revision: Positive
    expected_shipment_receipt_sha256: SHA
    expected_source_fingerprint: SHA
    expected_proposal_fingerprint: SHA
    reviewed_scope: StrictBool

    @field_validator('reviewed_scope')
    @classmethod
    def explicit(cls, value):
        if value is not True:
            raise ValueError('shipment_explicit_review_required')
        return value


def _intent(draft, client_id, actor_id, request):
    return reviews._bounded({'draft_id': draft.id, 'client_id': client_id, 'actor_id': actor_id,
                             'operation': 'shipment', 'request': request})


def _ledger(draft, client_id):
    ledger = deepcopy((draft.extracted_data or {}).get(KEY, {'version': 1, 'revision': 0, 'entries': []}))
    try:
        reviews._bounded(ledger)
        if (type(ledger) is not dict or set(ledger) != {'version','revision','entries'}
                or type(ledger['version']) is not int or ledger['version'] != 1
                or type(ledger['revision']) is not int or type(ledger['entries']) is not list
                or ledger['revision'] != len(ledger['entries']) or not 0 <= ledger['revision'] <= 20):
            _fail('history_invalid')
        previous, seen = None, set()
        for number, entry in enumerate(ledger['entries'], 1):
            if type(entry) is not dict or set(entry) != {'revision','draft_id','client_id','actor_id','recorded_at',
                    'request','projection','intent_sha256','previous_receipt_sha256','receipt_sha256'}:
                _fail('history_invalid')
            request = ShipmentApplyIn.model_validate(entry['request']).model_dump(mode='json')
            if (entry['request'] != request or type(entry['revision']) is not int or entry['revision'] != number
                    or request['expected_revision'] != number - 1 or type(entry['draft_id']) is not int
                    or entry['draft_id'] != draft.id or type(entry['client_id']) is not int or entry['client_id'] != client_id
                    or type(entry['actor_id']) is not int or entry['actor_id'] <= 0
                    or datetime.fromisoformat(entry['recorded_at']).tzinfo is None
                    or request['request_id'] in seen or entry['previous_receipt_sha256'] != previous
                    or entry['intent_sha256'] != _intent(draft,client_id,entry['actor_id'],request)
                    or entry['receipt_sha256'] != reviews._bounded({k:v for k,v in entry.items() if k != 'receipt_sha256'})):
                _fail('history_invalid')
            previous = entry['receipt_sha256']; seen.add(request['request_id'])
    except (ValueError,TypeError,KeyError,RecursionError,OverflowError):
        _fail('history_invalid')
    return ledger


def _states(db, draft, actor_id, client_id, *, lock=False, lock_context=True):
    source = preview.inspect_register_in_session(db,draft_id=draft.id,actor_user_id=actor_id,lock_sources=lock,lock_context=lock_context)
    registry = reviews._response(draft,reviews._ledger(draft,client_id),source)
    ledger = goods._ledger(draft,client_id)
    return source, registry, goods._response(draft,ledger,registry,source), ledger


def _binding(entry):
    request = entry['request']
    return {'source_fingerprint':request['expected_source_fingerprint'],
        'registry_revision':request['expected_registry_revision'], 'goods_revision':request['expected_goods_revision'],
        'shipment_revision':entry['revision'], 'shipment_receipt_sha256':entry['receipt_sha256']}


def _current(draft, entry, source, registry, goods_state):
    if not entry:
        return False
    request=entry['request']
    summary=(draft.extracted_data or {}).get('summary',{})
    if type(summary) is not dict:
        return False
    return (registry['source_current'] and bool(registry['applied'] and registry['applied']['current'])
        and goods_state['source_current'] and request['expected_registry_revision']==registry['revision']
        and request['expected_goods_revision']==goods_state['revision']
        and request['expected_source_fingerprint']==source['source_fingerprint']
        and reviews._bounded(summary.get('document_shipment'))
            == reviews._bounded(entry['projection']))


def _response(draft, ledger, source, registry, goods_state, *, entry=None, replayed=False):
    latest=ledger['entries'][-1] if ledger['entries'] else None
    projection=deepcopy(latest['projection']) if latest else None
    if projection:
        projection['binding']=_binding(latest)
    return {'contract_version':1,'scope':SCOPE,'draft_id':draft.id,'revision':ledger['revision'],
        'registry_revision':registry['revision'],'goods_revision':goods_state['revision'],
        'source_fingerprint':source['source_fingerprint'],'source_current':registry['source_current'],
        'registry_documents':deepcopy(registry['documents']),'goods':goods_state,
        'applied':projection,'current':bool(_current(draft,latest,source,registry,goods_state)),
        'history':[{k:e[k] for k in ('revision','actor_id','recorded_at','receipt_sha256')} for e in ledger['entries']],
        'operation_receipt':None if not entry else {k:entry[k] for k in ('revision','actor_id','intent_sha256','receipt_sha256')}
            | {'request_id':entry['request']['request_id'],'operation':'shipment'},
        'replayed':replayed,'requires_review':True,'ready_for_submission':False,'handoff_available':False}


def inspect_shipment(draft_id, actor_id):
    with preview.readonly_session(draft_id, actor_id) as db:
        draft,_,client_id=packages._context(db, draft_id, actor_id, lock=False)
        source,registry,state,_=_states(db,draft,actor_id,client_id,lock_context=False)
        ledger=_ledger(draft,client_id)
        result=_response(draft,ledger,source,registry,state)
        result['field_proposals']=_field_proposals(db,draft,actor_id,source,registry,state,ledger['revision'],lock_context=False)
        return result


def _field_proposals(db,draft,actor_id,source,registry,state,revision,*,lock_context=True):
    from app.domain.document_register.reconciliation import inspect_reconciliation_in_session
    from app.domain.document_register.shipment_field_proposals import build_field_proposals
    report=inspect_reconciliation_in_session(db,draft.id,actor_id,lock_context=lock_context)
    if (report['source_fingerprint']!=source['source_fingerprint']
            or report['registry_revision']!=registry['revision'] or report['goods_revision']!=state['revision']):
        _fail('program_source_changed')
    return build_field_proposals(report,revision)


def _projection(db,draft,docs,client_id,source,registry,state,goods_ledger,request):
    if (not registry['source_current'] or not registry['applied'] or not registry['applied']['current']
            or request['expected_registry_revision']!=registry['revision']):
        _fail('registry_changed')
    if not state['source_current'] or request['expected_goods_revision']!=state['revision']:
        _fail('goods_changed')
    if request['expected_source_fingerprint']!=source['source_fingerprint']:
        _fail('source_changed')
    original_request=goods_ledger['entries'][-1]['request']
    report=goods._report(db,draft,docs,client_id,source,original_request)
    if not report['arithmetic_consistent']:
        _fail('arithmetic_conflict')
    by_id={line['line_id']:line for line in state['lines']}
    if any(identity not in by_id for identity in request['line_ids']):
        _fail('line_selection_changed')
    selected=[deepcopy(by_id[identity]) for identity in request['line_ids']]
    selected_ids = set(request['line_ids'])
    selected_packages = {p['package_id'] for line in selected for p in (line.get('packages') or [])}
    outside_packages = [p for line in state['lines'] if line['line_id'] not in selected_ids
                        for p in (line.get('packages') or [])]
    if (any(p['package_id'] in selected_packages or p.get('parent_package_id') in selected_packages
            for p in outside_packages)
            or any(p.get('parent_package_id') and p['parent_package_id'] not in selected_packages
                   for line in selected for p in (line.get('packages') or []))):
        _fail('package_scope_incomplete')
    invoices={line['logical_document_id'] for line in selected};currencies={line['currency'] for line in selected}
    if not invoices or len(currencies)!=1:
        _fail('one_invoice_currency_required')
    currency=next(iter(currencies))
    documents={row['logical_id']:row for row in registry['documents'] if row['confirmed']}
    available={f['document_id'] for f in source['files'] if f['state']=='available'}
    applied_ids=set(registry['applied']['logical_ids'])
    fields={}
    for item in request['fields']:
        row=documents.get(item['logical_document_id'])
        if (not row or row['logical_id'] not in applied_ids or row['document_id'] not in available
                or not row['page_start']<=item['page']<=row['page_end']):
            _fail('field_source_invalid')
        if item['field'] in INVOICE_FIELDS and (row['document_kind']!='invoice' or row['logical_id'] not in invoices):
            _fail('invoice_field_source_invalid')
        fields[item['field']]={k:deepcopy(v) for k,v in item.items() if k not in ('field','automatic_candidate')}
        if item['field']=='package_count':
            fields[item['field']]['value']=int(item['value'])
    if 'incoterm_place' in fields and 'incoterm' not in fields:
        _fail('delivery_term_required')
    all_invoice_lines={line['line_id'] for line in state['lines'] if line['logical_document_id'] in invoices}
    if AGGREGATES & fields.keys() and set(request['line_ids'])!=all_invoice_lines:
        _fail('aggregate_scope_incomplete')
    if 'currency' in fields and fields['currency']['value']!=currency:
        _fail('currency_conflict')
    with localcontext() as ctx:
        ctx.prec=80
        amount=sum((Decimal(line['line_amount']) for line in selected),Decimal(0))
        if 'total_amount' in fields and Decimal(fields['total_amount']['value'])!=amount:
            _fail('invoice_total_conflict')
        net=(sum((Decimal(line['net_weight']) for line in selected),Decimal(0))
             if all(line['net_weight'] is not None and line['mass_unit']=='kg' for line in selected) else None)
        if 'net_weight' in fields and (net is None or Decimal(fields['net_weight']['value'])!=net):
            _fail('net_weight_conflict')
        if 'gross_weight' in fields and net is not None and Decimal(fields['gross_weight']['value'])<net:
            _fail('gross_below_net')
        if all(line.get('gross_weight') is not None for line in selected):
            gross = sum((Decimal(line['gross_weight']) for line in selected), Decimal(0))
            if 'gross_weight' in fields and gross != Decimal(fields['gross_weight']['value']):
                _fail('gross_weight_conflict')
        if all(line.get('packages') for line in selected):
            roots = {p['package_id']: p for line in selected for p in line['packages']
                     if p.get('parent_package_id') is None}
            if len({p['type_code'] for p in roots.values()}) == 1 and 'package_count' in fields:
                if sum(p['count'] for p in roots.values()) != fields['package_count']['value']:
                    _fail('package_count_conflict')
    return {'scope':SCOPE,'fields':fields,'lines':selected,'registry_revision':registry['revision'],
        'goods_revision':state['revision'],'source_fingerprint':source['source_fingerprint'],
        'contains_manual_values':True,'independently_verified':False,'requires_freshness_check':True}


def apply_shipment(draft_id,actor_id,payload):
    dto=ShipmentApplyIn.model_validate(payload);request=dto.model_dump(mode='json')
    reviews._bounded(request)
    with packages.SessionLocal() as db:
        if db.get_bind().dialect.name=='sqlite':db.execute(text('BEGIN IMMEDIATE'))
        draft,docs,client_id=packages._context(db,draft_id,actor_id)
        ledger=_ledger(draft,client_id);intent=_intent(draft,client_id,actor_id,request)
        previous=next((e for e in ledger['entries'] if e['request']['request_id']==request['request_id']),None)
        if previous:
            if previous['intent_sha256']!=intent:_fail('request_reused')
            try:
                with db.begin_nested():source,registry,state,_=_states(db,draft,actor_id,client_id)
                return _response(draft,ledger,source,registry,state,entry=previous,replayed=True)
            except (packages.DeclarationAttachmentConflictError,packages.DeclarationAttachmentValidationError,SQLAlchemyError,OSError):
                # Reconciliation must not disappear because the current source failed.
                return {'contract_version':1,'scope':SCOPE,'draft_id':draft_id,'revision':ledger['revision'],
                    'replayed':True,'current':False,'source_current':False,'operation_receipt':
                    {k:previous[k] for k in ('revision','actor_id','intent_sha256','receipt_sha256')}
                    | {'request_id':request['request_id'],'operation':'shipment'},
                    'ready_for_submission':False,'handoff_available':False}
        if ledger['revision']!=request['expected_revision'] or ledger['revision']>=20:_fail('revision_changed')
        source,registry,state,goods_ledger=_states(db,draft,actor_id,client_id,lock=True)
        if any(item.get('automatic_candidate') is not None for item in request['fields']):
            from app.domain.document_register.shipment_field_proposals import match_field
            proposed=_field_proposals(db,draft,actor_id,source,registry,state,ledger['revision'])
            for item in request['fields']:
                if item.get('automatic_candidate') is not None and not match_field(item,proposed,request['line_ids']):
                    _fail('program_candidate_changed')
        projection=_projection(db,draft,docs,client_id,source,registry,state,goods_ledger,request)
        data=deepcopy(draft.extracted_data);summary=data.get('summary',{})
        if type(summary) is not dict:_fail('summary_invalid')
        existing=summary.get('document_shipment')
        if existing is not None and (type(existing) is not dict or existing.get('scope')!=SCOPE):
            _fail('summary_conflict')
        summary['document_shipment']=projection;data['summary']=summary
        entry={'revision':ledger['revision']+1,'draft_id':draft.id,'client_id':client_id,'actor_id':actor_id,
            'recorded_at':datetime.now(timezone.utc).isoformat(),'request':request,'projection':deepcopy(projection),
            'intent_sha256':intent,'previous_receipt_sha256':ledger['entries'][-1]['receipt_sha256'] if ledger['entries'] else None}
        entry['receipt_sha256']=reviews._bounded(entry)
        updated={'version':1,'revision':entry['revision'],'entries':[*ledger['entries'],entry]};reviews._bounded(updated)
        data[KEY]=updated;draft.extracted_data=data;_ledger(draft,client_id);db.flush()
        final_source,final_registry,final_goods,_=_states(db,draft,actor_id,client_id,lock=True)
        if (final_source['source_fingerprint']!=source['source_fingerprint']
                or final_registry['revision']!=registry['revision'] or final_goods['revision']!=state['revision']):
            _fail('source_changed')
        result=_response(draft,updated,final_source,final_registry,final_goods,entry=entry)
        packages.log_event_system(db,'document_register_shipment_applied',client_id=client_id,user_id=actor_id,
            meta_dict={'draft_id':draft_id,'revision':entry['revision'],'request_id':request['request_id'],
                'receipt_sha256':entry['receipt_sha256']})
        return result


def build_proposal_in_session(db,draft_id,actor_id,expected_revision=None):
    from app.domain.document_register.shipment_proposal import build_proposal
    from app.domain.document_register.reference_units import lookup_requirements
    draft,docs,client_id=packages._context(db,draft_id,actor_id)
    source,registry,state,goods_ledger=_states(db,draft,actor_id,client_id,lock=True)
    ledger=_ledger(draft,client_id)
    if not ledger['entries'] or (expected_revision is not None and expected_revision!=ledger['revision']):
        _fail('revision_changed')
    entry=ledger['entries'][-1]
    if not _current(draft,entry,source,registry,state):_fail('projection_stale')
    # Revalidate every current source and all manual decisions, not only the cached projection.
    projection=_projection(db,draft,docs,client_id,source,registry,state,goods_ledger,entry['request'])
    if reviews._bounded(projection)!=reviews._bounded(entry['projection']):_fail('projection_changed')
    selected_ids = {line['line_id'] for line in projection['lines']}
    reviewed_groups = [group for group in goods_ledger['entries'][-1]['request']['groups']
                       if selected_ids.intersection(group['line_ids'])]
    proposal=build_proposal(draft_id=draft_id,client_id=client_id,projection={
        'binding':_binding(entry),'fields':projection['fields'],'lines':projection['lines']},
        unit_requirements=lookup_requirements(projection['lines']), reviewed_groups=reviewed_groups)
    from app.domain.document_register.descriptions import augment_proposal as augment_descriptions
    proposal = augment_descriptions(db, draft, docs, client_id, actor_id, proposal)
    from app.domain.document_register.customs_locations import augment_proposal
    proposal=augment_proposal(db,draft,docs,client_id,actor_id,proposal)
    from app.domain.document_register.transport_modes import augment_proposal as augment_transport
    proposal=augment_transport(db,draft,docs,client_id,registry,source,projection['fields'],proposal,selected_lines=projection['lines'])
    from app.domain.document_register.supporting_documents import augment_proposal as augment_references
    proposal=augment_references(db,draft,docs,client_id,actor_id,proposal)
    from app.services.export_security_policy import evaluate as security_policy,reference as security_reference
    from app.domain.preparation.declaration_proposal import _set_leaf
    from app.services.customs_forms import profile,inspect
    security=security_policy(proposal['profile_id'],proposal['declaration'],security_reference(),proposal_mode=True)
    security['binding']={'source_fingerprint':source['source_fingerprint'],'registry_revision':registry['revision']}
    if security['status']=='proposed':
        _set_leaf(proposal['declaration'],profile(proposal['profile_id'])['tree'],('security',),'2')
        proposal['inspection']=inspect(proposal['profile_id'],proposal['declaration'])
    proposal['security_policy']=security
    from app.domain.document_register.carrier_preparation import augment_proposal as augment_carrier
    proposal=augment_carrier(db,draft,docs,client_id,actor_id,proposal)
    from app.domain.document_register.invoice_parties import augment_proposal as augment_invoice_parties
    proposal=augment_invoice_parties(db,draft,docs,client_id,actor_id,registry,source,projection['lines'],proposal)
    from app.domain.document_register.production_region import augment_proposal as augment_production_region
    proposal=augment_production_region(db,draft,docs,client_id,registry,source,proposal,selected_lines=projection['lines'])
    from app.domain.document_register.staff_field_defaults import augment_proposal as augment_staff_defaults
    proposal=augment_staff_defaults(db,client_id,actor_id,proposal)
    from app.domain.document_register.delivery_location import augment_proposal as augment_delivery_location
    proposal=augment_delivery_location(proposal,projection['fields'])
    from app.domain.document_register.ex1_collection_catalog import augment_proposal as augment_collection
    proposal=augment_collection(proposal)
    proposal['evidence_fingerprint']=source['source_fingerprint'];proposal['scope_reviewed_by']=entry['actor_id']
    proposal['proposal_fingerprint']=packages._digest({k:v for k,v in proposal.items() if k!='proposal_fingerprint'})
    db.expire_all()
    final_source,final_registry,final_goods,_=_states(db,draft,actor_id,client_id,lock=True)
    if not _current(draft,entry,final_source,final_registry,final_goods):_fail('projection_stale')
    return proposal


def build_shipment_proposal(draft_id,actor_id,payload):
    request=ShipmentProposalIn.model_validate(payload)
    with packages.SessionLocal() as db:
        return build_proposal_in_session(db,draft_id,actor_id,request.expected_revision)
