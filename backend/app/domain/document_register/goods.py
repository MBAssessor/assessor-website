"""Additive human-reviewed shipment worksheet; never writes legacy summary/Records."""
from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal, localcontext
from typing import Annotated, Literal
import re

from pydantic import Field, StrictBool, StrictInt, StrictStr, field_validator, model_validator, model_serializer
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.domain.document_register import preview, reviews, shipment_math
from app.domain.document_register.contracts import StrictContract, FieldEvidence, _uuid, _safe
from app.domain.declarations import attachment_packager as packages
from app.domain.document_register.packing_allocation import PackingAllocation, validate_allocations
from app.domain.document_register.document_fact_allocation import DocumentFactAllocation, validate_allocations as validate_fact_allocations

KEY = '_document_register_goods_v1'
FIELDS = {'description', 'quantity', 'unit', 'unit_price', 'line_amount', 'currency', 'origin', 'hs_code', 'net_weight', 'mass_unit', 'conditions'}
ADDITIVE_FIELDS = {'gross_weight', 'packages'}
DecimalText = Annotated[StrictStr, Field(pattern=r'^[0-9]{1,16}(\.[0-9]{1,6})?$', max_length=23)]
Reason = Annotated[StrictStr, Field(min_length=3, max_length=1000)]


def _reason(value):
    if value is not None:
        _safe(value)
        if value != value.strip() or len(value) < 3:
            raise ValueError('reason_invalid')
    return value


class GoodsEvidence(FieldEvidence):
    document_id: Annotated[StrictInt, Field(gt=0)]


class GoodsPackage(StrictContract):
    """An explicitly identified physical package set, not a proportional split.

    The same ID may be associated with several goods lines; it is counted once.
    A type is a worksheet value, not proof of an official customs code.
    """
    package_id: Annotated[StrictStr, Field(min_length=1, max_length=128)]
    type_code: Annotated[StrictStr, Field(min_length=1, max_length=35)]
    count: Annotated[StrictInt, Field(gt=0, le=1_000_000_000)]
    marks: Annotated[StrictStr, Field(min_length=1, max_length=512)] | None = None
    parent_package_id: Annotated[StrictStr, Field(min_length=1, max_length=128)] | None = None

    @model_validator(mode='after')
    def valid(self):
        for value in (self.package_id, self.parent_package_id):
            if value is not None and not shipment_math._id(value):
                raise ValueError('package_identity_invalid')
        for value in (self.type_code, self.marks):
            if value is not None and not shipment_math._text(value, 512):
                raise ValueError('package_text_invalid')
        if self.package_id == self.parent_package_id:
            raise ValueError('package_parent_invalid')
        return self


class GoodsLine(StrictContract):
    line_id: StrictStr
    logical_document_id: StrictStr
    description: Annotated[StrictStr, Field(min_length=1, max_length=2000)]
    quantity: DecimalText | None = None
    unit: Annotated[StrictStr, Field(min_length=1, max_length=128)] | None = None
    unit_price: DecimalText | None = None
    line_amount: DecimalText
    currency: Annotated[StrictStr, Field(pattern=r'^[A-Z]{3}$', max_length=3)]
    origin: Annotated[StrictStr, Field(pattern=r'^[A-Z]{2}$', max_length=2)] | None = None
    hs_code: Annotated[StrictStr, Field(pattern=r'^(?:[0-9]{6}|[0-9]{8}|[0-9]{10})$', max_length=10)] | None = None
    net_weight: DecimalText | None = None
    gross_weight: DecimalText | None = None
    packages: Annotated[list[GoodsPackage], Field(min_length=1, max_length=200)] | None = None
    mass_unit: Literal['kg'] | None = None
    conditions: dict | None = None
    field_provenance: dict[str, GoodsEvidence] = Field(default_factory=dict)
    manual_reason: Reason | None = None
    packing_allocation: PackingAllocation | None = None
    document_fact_allocations: Annotated[list[DocumentFactAllocation],Field(min_length=1,max_length=2)] | None = None

    _ids = field_validator('line_id', 'logical_document_id')(_uuid)

    @model_validator(mode='after')
    def valid(self):
        for value in (self.description, self.unit, self.manual_reason):
            if value is not None:
                _safe(value)
                if value != value.strip():
                    raise ValueError('whitespace_invalid')
        if set(self.field_provenance) - (FIELDS | ADDITIVE_FIELDS):
            raise ValueError('provenance_field_invalid')
        if self.conditions is not None:
            if len(shipment_math._json(self.conditions).encode('utf-8')) > 8000:
                raise ValueError('conditions_too_large')
        if (self.net_weight is None and self.gross_weight is None) != (self.mass_unit is None):
            raise ValueError('explicit_mass_unit_required')
        if (self.net_weight is not None and self.gross_weight is not None
                and Decimal(self.net_weight) > Decimal(self.gross_weight)):
            raise ValueError('gross_less_than_net')
        if self.packages is not None and len({p.package_id for p in self.packages}) != len(self.packages):
            raise ValueError('package_identity_duplicate')
        if self.document_fact_allocations is not None and len({p.field for p in self.document_fact_allocations})!=len(self.document_fact_allocations):
            raise ValueError('document_fact_duplicate_field')
        return self

    @model_serializer(mode='wrap')
    def legacy_compatible_dump(self, handler):
        # Keep every old default exactly as serialized in immutable v1 receipts.
        # Only absent additive fields disappear; exclude_none/exclude_unset would
        # remove legacy defaults and invalidate historical request fingerprints.
        result = handler(self)
        for field in ADDITIVE_FIELDS | {'packing_allocation','document_fact_allocations'}:
            if result.get(field) is None:
                result.pop(field, None)
        return result


class InvoiceTotal(StrictContract):
    logical_document_id: StrictStr
    currency: Annotated[StrictStr, Field(pattern=r'^[A-Z]{3}$', max_length=3)]
    goods_total: DecimalText
    field_provenance: GoodsEvidence | None = None
    manual_reason: Reason | None = None
    _id = field_validator('logical_document_id')(_uuid)
    _reason = field_validator('manual_reason')(_reason)


class GoodsGroup(StrictContract):
    group_id: Annotated[StrictStr, Field(min_length=1, max_length=128)]
    line_ids: Annotated[list[StrictStr], Field(min_length=1, max_length=200)]
    reviewed_conditions: StrictBool
    reason: Reason
    _reason = field_validator('reason')(_reason)

    @field_validator('reviewed_conditions')
    @classmethod
    def review_required(cls, value):
        if value is not True:
            raise ValueError('group_review_required')
        return value

    @field_validator('line_ids')
    @classmethod
    def ids(cls, values):
        return [_uuid(v) for v in values]


class GoodsSaveIn(StrictContract):
    request_id: StrictStr
    expected_revision: Annotated[StrictInt, Field(ge=0)]
    expected_registry_revision: Annotated[StrictInt, Field(ge=1)]
    expected_source_fingerprint: Annotated[StrictStr, Field(pattern=r'^[0-9a-f]{64}$', max_length=64)]
    reviewed: StrictBool
    reason: Reason
    lines: Annotated[list[GoodsLine], Field(min_length=1, max_length=200)]
    invoice_totals: Annotated[list[InvoiceTotal], Field(min_length=1, max_length=200)]
    groups: Annotated[list[GoodsGroup], Field(max_length=200)] = Field(default_factory=list)
    _id = field_validator('request_id')(_uuid)
    _reason = field_validator('reason')(_reason)

    @field_validator('reviewed')
    @classmethod
    def reviewed_required(cls, value):
        if value is not True:
            raise ValueError('review_required')
        return value


def _fail(code):
    raise packages.DeclarationAttachmentConflictError(code)


def _intent(draft, client_id, actor_id, request):
    return reviews._bounded({'draft_id': draft.id, 'client_id': client_id, 'actor_id': actor_id, 'request': request})


def _ledger(draft, client_id):
    ledger = deepcopy((draft.extracted_data or {}).get(KEY, {'version': 1, 'revision': 0, 'entries': []}))
    try:
        reviews._bounded(ledger)
        if (type(ledger) is not dict or set(ledger) != {'version', 'revision', 'entries'}
                or type(ledger['version']) is not int or ledger['version'] != 1
                or type(ledger['revision']) is not int or type(ledger['entries']) is not list
                or ledger['revision'] != len(ledger['entries']) or not 0 <= ledger['revision'] <= 20):
            raise ValueError('ledger')
        previous, seen = None, set()
        for revision, entry in enumerate(ledger['entries'], 1):
            if set(entry) != {'revision', 'draft_id', 'client_id', 'actor_id', 'recorded_at', 'request', 'report', 'intent_sha256', 'previous_receipt_sha256', 'receipt_sha256'}:
                raise ValueError('entry')
            request = GoodsSaveIn.model_validate(entry['request']).model_dump(mode='json')
            if (entry['request'] != request or type(entry['revision']) is not int or entry['revision'] != revision
                    or request['expected_revision'] != revision - 1 or entry['draft_id'] != draft.id
                    or type(entry['client_id']) is not int or entry['client_id'] != client_id
                    or type(entry['actor_id']) is not int or entry['actor_id'] <= 0
                    or datetime.fromisoformat(entry['recorded_at']).tzinfo is None
                    or entry['previous_receipt_sha256'] != previous or request['request_id'] in seen
                    or entry['intent_sha256'] != _intent(draft, client_id, entry['actor_id'], request)
                    or entry['receipt_sha256'] != reviews._bounded({k: v for k, v in entry.items() if k != 'receipt_sha256'})):
                raise ValueError('entry')
            previous = entry['receipt_sha256']; seen.add(request['request_id'])
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        _fail('document_goods_history_invalid')
    return ledger


def _registry(draft, client_id, source):
    ledger = reviews._ledger(draft, client_id)
    state = reviews._response(draft, ledger, source)
    return state, {row['logical_id']: row for row in state['documents'] if row['confirmed']}


def _report(db, draft, docs, client_id, source, request, *, lock_sources=True):
    state, registry = _registry(draft, client_id, source)
    if state['revision'] != request['expected_registry_revision'] or not state['source_current']:
        _fail('document_goods_registry_changed')
    if source['source_fingerprint'] != request['expected_source_fingerprint']:
        _fail('document_register_source_changed')
    fact_decisions=validate_fact_allocations(db,draft,docs,client_id,source,state,request,_ledger(draft,client_id),lock_sources=lock_sources)
    fact_fields={(d['line_id'],d['field']) for d in fact_decisions}
    available = {file['document_id'] for file in source['files'] if file['state'] == 'available'}
    reviews_by_id = {}
    def invoice(identity):
        row = registry.get(identity)
        if not row or row['document_kind'] != 'invoice' or row['document_id'] not in available:
            _fail('document_goods_invoice_unconfirmed')
        return row
    def evidence(citation):
        doc_id, page_number = citation['document_id'], citation['page']
        if doc_id not in available or not any(row['document_id'] == doc_id and row['page_start'] <= page_number <= row['page_end'] for row in registry.values()):
            _fail('document_goods_provenance_invalid')
        if doc_id not in reviews_by_id:
            doc = next((doc for doc in docs if doc.id == doc_id), None)
            if doc is None:
                _fail('document_goods_provenance_invalid')
            reviews_by_id[doc_id], _ = preview._source(db, draft, doc, client_id, lock=lock_sources)
        review = reviews_by_id[doc_id]
        page = next((p for p in review['pages'] if p['page'] == page_number), None)
        if (not page or not page['start'] <= citation['start'] < citation['end'] <= page['end']
                or review['text'][citation['start']:citation['end']] != citation['raw_value']):
            _fail('document_goods_provenance_invalid')
        return {'document_id': doc_id, 'source_sha256': review['source_sha256'], **citation}
    rows = []
    for line in request['lines']:
        invoice_row = invoice(line['logical_document_id'])
        verified = {}
        for field in (FIELDS | ADDITIVE_FIELDS) - {'unit_price'}:
            value, citation = line.get(field), line['field_provenance'].get(field)
            if citation is not None:
                verified[field] = evidence(citation)
                belongs_to_invoice = (citation['document_id'] == invoice_row['document_id']
                    and invoice_row['page_start'] <= citation['page'] <= invoice_row['page_end'])
                # A genuine span from another document is not proof that this
                # invoice contains the commercial value. Supporting certificates
                # also need an explicit staff reason establishing the relation.
                if not belongs_to_invoice and not line['manual_reason'] and (line['line_id'],field) not in fact_fields:
                    _fail('document_goods_invoice_relationship_reason_required')
                if not line['manual_reason'] and (line['line_id'],field) not in fact_fields:
                    # Citations prove the selected value, not merely an arbitrary span.
                    if value is None or type(value) is dict or str(value).strip() != citation['raw_value'].strip():
                        _fail('document_goods_value_reason_required')
            elif value is not None and not line['manual_reason']:
                _fail('document_goods_field_source_required')
        rows.append({**{k: deepcopy(line[k]) for k in FIELDS if k != 'mass_unit'},
            **{k: deepcopy(line[k]) for k in ADDITIVE_FIELDS if k in line},
            'line_id': line['line_id'], 'invoice_id': line['logical_document_id'],
            'source': {'registry_revision': state['revision'], 'source_fingerprint': source['source_fingerprint'],
                'invoice_document_id': invoice_row['document_id'], 'field_provenance': verified,
                'manual_reason': line['manual_reason'], 'mass_unit': line['mass_unit']}})
    totals = []
    for total in request['invoice_totals']:
        invoice_row = invoice(total['logical_document_id'])
        if total['field_provenance'] is not None:
            citation = total['field_provenance']
            evidence(citation)
            if citation['document_id'] != invoice_row['document_id'] or not invoice_row['page_start'] <= citation['page'] <= invoice_row['page_end']:
                _fail('document_goods_invoice_total_source_invalid')
            if not total['manual_reason'] and total['goods_total'] != total['field_provenance']['raw_value'].strip():
                _fail('document_goods_value_reason_required')
            if not total['manual_reason']:
                review = reviews_by_id[citation['document_id']]
                invoice_text = '\n'.join(review['text'][page['start']:page['end']] for page in review['pages']
                    if invoice_row['page_start'] <= page['page'] <= invoice_row['page_end'])
                if not re.search(r'(?<![A-Z])' + re.escape(total['currency']) + r'(?![A-Z])', invoice_text):
                    _fail('document_goods_currency_source_required')
        elif not total['manual_reason']:
            _fail('document_goods_field_source_required')
        totals.append({'invoice_id': total['logical_document_id'], 'currency': total['currency'], 'goods_total': total['goods_total']})
    result = shipment_math.calculate_shipment(rows, totals, request['groups'])
    # Exact citations were checked, but manual transcription is not an
    # independently verified source value. Never promote the latter to proof.
    result['citations_validated'] = True
    result['contains_manual_values'] = any(line['manual_reason'] for line in request['lines']) or any(total['manual_reason'] for total in request['invoice_totals'])
    result['provenance_verified'] = not result['contains_manual_values']
    result['arithmetic_consistent'] = not result['warnings']
    result['can_apply'] = False
    result['scope'] = 'document_register_goods_working_draft'
    with localcontext() as context:
        context.prec = 80
        result['net_weight_kg'] = (shipment_math._render(sum((Decimal(line['net_weight']) for line in request['lines']), Decimal(0)))
            if all(line['net_weight'] is not None and line['mass_unit'] == 'kg' for line in request['lines']) else None)
    result['net_weight_complete'] = result['net_weight_kg'] is not None
    result['gross_weight_kg'] = result['mass_summary']['gross_weight_kg']
    result['gross_weight_complete'] = result['gross_weight_kg'] is not None
    if fact_decisions:
        result['document_fact_decisions']=fact_decisions
        result['commodity_classification_verified']=False
        result['legal_classification_verified']=False
    return result


def _active_report(stored):
    """Project current policy without rewriting an immutable historical report."""
    report = deepcopy(stored)
    report['warnings'] = [warning for warning in report['warnings']
                          if warning.get('code') != 'quantity_price_differs_from_line_amount']
    report['arithmetic_consistent'] = not report['warnings']
    return report


def _response(draft, ledger, registry, source, *, entry=None, replayed=False):
    latest = ledger['entries'][-1] if ledger['entries'] else None
    request = latest['request'] if latest else None
    current = bool(request and registry['source_current'] and request['expected_registry_revision'] == registry['revision'] and request['expected_source_fingerprint'] == source['source_fingerprint'])
    return {'contract_version': 1, 'scope': 'document_register_goods_working_draft', 'draft_id': draft.id,
        'revision': ledger['revision'], 'registry_revision': registry['revision'], 'source_fingerprint': source['source_fingerprint'],
        'source_current': current, 'lines': deepcopy(request['lines']) if request else [],
        'invoice_totals': deepcopy(request['invoice_totals']) if request else [], 'groups': deepcopy(request['groups']) if request else [],
        'report': _active_report(latest['report']) if latest else None,
        'history': [{k: e[k] for k in ('revision', 'actor_id', 'recorded_at', 'receipt_sha256')} for e in ledger['entries']],
        'operation_receipt': None if entry is None else {k: entry[k] for k in ('revision', 'actor_id', 'intent_sha256', 'receipt_sha256')} | {'request_id': entry['request']['request_id']},
        'confirmed_invoices': [{key: row[key] for key in ('logical_id', 'document_id', 'document_number', 'page_start', 'page_end')}
            for row in registry['documents'] if row['confirmed'] and row['document_kind'] == 'invoice'
            and any(file['document_id'] == row['document_id'] and file['state'] == 'available' for file in source['files'])],
        'can_edit': bool(registry['source_current'] and registry['revision'] > 0),
        'replayed': replayed, 'requires_review': True, 'can_apply': False, 'ready_for_submission': False}


def inspect_goods(draft_id, actor_id):
    with preview.readonly_session(draft_id, actor_id) as db:
        draft, docs, client_id = packages._context(db, draft_id, actor_id, lock=False)
        source = preview.inspect_register_in_session(db, draft_id=draft_id, actor_user_id=actor_id, lock_context=False)
        state, _ = _registry(draft, client_id, source)
        ledger=_ledger(draft,client_id)
        result=_response(draft,ledger,state,source)
        from app.domain.document_register.document_fact_allocation import build_proposals
        result['document_fact_proposals']=build_proposals(db,draft,docs,client_id,source,state,ledger)
        return result


def analyze_goods(draft_id, actor_id, payload=None):
    if payload is None:
        return inspect_goods(draft_id, actor_id)
    return _write(draft_id, actor_id, GoodsSaveIn.model_validate(payload), persist=False)


def save_goods(draft_id, actor_id, payload):
    return _write(draft_id, actor_id, GoodsSaveIn.model_validate(payload), persist=True)


def _write(draft_id, actor_id, dto, *, persist):
    request = dto.model_dump(mode='json')
    reviews._bounded(request)
    with packages.SessionLocal() as db:
        if db.get_bind().dialect.name == 'sqlite':
            db.execute(text('BEGIN IMMEDIATE'))
        draft, docs, client_id = packages._context(db, draft_id, actor_id)
        ledger = _ledger(draft, client_id)
        intent = _intent(draft, client_id, actor_id, request)
        previous = next((e for e in ledger['entries'] if e['request']['request_id'] == request['request_id']), None)
        if previous:
            if previous['intent_sha256'] != intent:
                _fail('document_goods_request_reused')
            # Receipt reconciliation is independent of today's source locks,
            # budgets and availability. A savepoint recovers failed source SQL
            # without losing the already-authorized immutable receipt.
            try:
                with db.begin_nested():
                    source = preview.inspect_register_in_session(db, draft_id=draft_id, actor_user_id=actor_id)
            except (packages.DeclarationAttachmentConflictError,
                    packages.DeclarationAttachmentValidationError, SQLAlchemyError, OSError):
                source = {'files': [], 'source_fingerprint': preview._digest({'source_unavailable': True})}
            state, _ = _registry(draft, client_id, source)
            return _response(draft, ledger, state, source, entry=previous, replayed=True)
        source = preview.inspect_register_in_session(db, draft_id=draft_id, actor_user_id=actor_id, lock_sources=True)
        state, _ = _registry(draft, client_id, source)
        if ledger['revision'] != request['expected_revision'] or ledger['revision'] >= 20:
            _fail('document_goods_revision_changed')
        report = _report(db, draft, docs, client_id, source, request)
        fact_decisions=report.get('document_fact_decisions',[])
        packing_decisions = validate_allocations(db, draft, docs, client_id, actor_id, source, request, ledger)
        if packing_decisions:
            report['packing_unit_decisions'] = packing_decisions
        if not persist:
            return {'report': report, 'revision': ledger['revision'], 'source_fingerprint': source['source_fingerprint'], 'can_apply': False, 'ready_for_submission': False}
        entry = {'revision': ledger['revision'] + 1, 'draft_id': draft.id, 'client_id': client_id, 'actor_id': actor_id,
            'recorded_at': datetime.now(timezone.utc).isoformat(), 'request': request, 'report': report,
            'intent_sha256': intent, 'previous_receipt_sha256': ledger['entries'][-1]['receipt_sha256'] if ledger['entries'] else None}
        entry['receipt_sha256'] = reviews._bounded(entry)
        updated = {'version': 1, 'revision': entry['revision'], 'entries': [*ledger['entries'], entry]}
        reviews._bounded(updated)
        draft.extracted_data = {**(draft.extracted_data or {}), KEY: updated}
        _ledger(draft, client_id)
        db.flush()
        if packing_decisions or fact_decisions:
            # A separate user/role revocation must not hide in the identity map
            # while the original and packing geometry were being reviewed.
            db.expire_all()
        final = preview.inspect_register_in_session(db, draft_id=draft_id, actor_user_id=actor_id, lock_sources=True)
        if final['source_fingerprint'] != source['source_fingerprint']:
            _fail('document_register_source_changed')
        if packing_decisions and validate_allocations(db, draft, docs, client_id, actor_id, final, request, ledger) != packing_decisions:
            _fail('document_goods_packing_review_changed')
        if fact_decisions:
            final_registry,_=_registry(draft,client_id,final)
            if validate_fact_allocations(db,draft,docs,client_id,final,final_registry,request,ledger)!=fact_decisions:
                _fail('document_goods_fact_allocation_changed')
        result = _response(draft, updated, state, final, entry=entry)
        packages.log_event_system(db, 'document_register_goods_saved', client_id=client_id, user_id=actor_id,
            meta_dict={'draft_id': draft_id, 'revision': entry['revision'], 'request_id': request['request_id'], 'receipt_sha256': entry['receipt_sha256'],
                **({'packing_unit_decision_sha256': reviews._bounded(packing_decisions)} if packing_decisions else {}),
                **({'document_fact_decision_sha256':reviews._bounded(fact_decisions),'commodity_classification_verified':False,'legal_classification_verified':False} if fact_decisions else {})})
        return result
