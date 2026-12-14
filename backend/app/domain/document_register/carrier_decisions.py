"""Explicit operator decisions for one source-bound shipment, not archive edits."""
from copy import deepcopy
import sqlite3
from datetime import datetime, timezone
from typing import Annotated, Literal
from pydantic import Field, StrictBool, StrictInt, StrictStr, field_validator
from app.domain.document_register.contracts import StrictContract, _uuid, _safe
from app.domain.document_register import carrier_registry as registry
from app.domain.declarations import attachment_packager as packages

KEY = '_document_register_carrier_decisions_v1'


class DecisionIn(StrictContract):
    request_id: StrictStr
    action: Literal['confirm', 'revoke']
    expected_revision: Annotated[StrictInt, Field(ge=0, le=50)]
    expected_review_fingerprint: Annotated[StrictStr, Field(pattern=r'^[a-f0-9]{64}$')]
    reviewed: StrictBool
    name: Annotated[StrictStr, Field(min_length=1, max_length=200)]
    country: Annotated[StrictStr, Field(pattern=r'^[A-Z]{2}$')]
    eori: Annotated[StrictStr, Field(pattern=r'^[A-Z]{2}[A-Z0-9]{1,15}$')]
    reason: Annotated[StrictStr, Field(min_length=3, max_length=1000)]
    _request = field_validator('request_id')(_uuid)

    @field_validator('reviewed')
    @classmethod
    def review(cls, value):
        if value is not True: raise ValueError('operator_review_required')
        return value

    @field_validator('name', 'reason')
    @classmethod
    def safe(cls, value):
        _safe(value)
        if value != value.strip(): raise ValueError('whitespace')
        return value


def fail(code):
    raise packages.DeclarationAttachmentConflictError('carrier_decision_' + code)


def load(draft, client):
    ledger = deepcopy((draft.extracted_data or {}).get(KEY, {'version': 1, 'revision': 0, 'entries': []}))
    try:
        if set(ledger) != {'version', 'revision', 'entries'} or ledger['version'] != 1:
            raise ValueError()
        if type(ledger['revision']) is not int or ledger['revision'] != len(ledger['entries']) or not 0 <= ledger['revision'] <= 50:
            raise ValueError()
        previous = None; seen = set()
        for revision, entry in enumerate(ledger['entries'], 1):
            request = DecisionIn.model_validate(entry['request']).model_dump(mode='json')
            if (entry['revision'] != revision or request['expected_revision'] != revision-1
                    or entry['draft_id'] != draft.id or entry['client_id'] != client
                    or type(entry['actor_id']) is not int or entry['actor_id'] < 1
                    or datetime.fromisoformat(entry['at']).tzinfo is None
                    or request != entry['request'] or request['request_id'] in seen
                    or entry['previous_sha256'] != previous
                    or entry['sha256'] != registry.digest({k:v for k,v in entry.items() if k != 'sha256'})):
                raise ValueError()
            previous = entry['sha256']; seen.add(request['request_id'])
        if len(str(ledger)) > 200000: raise ValueError()
    except (ValueError, KeyError, TypeError, OverflowError):
        fail('history_invalid')
    return ledger


def decorate(db, draft, client, report):
    from app.domain.document_register import carrier_identity as identity
    from app.domain.document_register.shipment_countries import reference
    from app.services.eori_automation import inspect_information
    report['registry_resolution'] = deepcopy(report.get('resolution'))
    match = (report.get('resolution') or {}).get('proposal')
    try: ref = reference()
    except (OSError, ValueError, sqlite3.Error): ref = {}
    comparison = identity.compare(report.get('observation'), match,
        inspect_information(db, client, draft_id=draft.id), ref or {})
    report['identity_check'] = comparison
    report['state'] = 'matched' if comparison['passed'] else 'requires_operator_confirmation'
    report['reason'] = comparison['reason']
    report['question_draft'] = None  # User decides before any client escalation.
    report['review_fingerprint'] = registry.digest(report)
    ledger = load(draft, client)
    report['decision_revision'] = ledger['revision']
    report['decision_history'] = [{'revision':e['revision'],'actor_id':e['actor_id'],'at':e['at'],
        'action':e['request']['action'],'name':e['request']['name'],'country':e['request']['country'],
        'eori':e['request']['eori'],'reason':e['request']['reason'],'receipt_sha256':e['sha256']} for e in ledger['entries']]
    report['operator_decision'] = None
    if ledger['entries']:
        entry = ledger['entries'][-1]; request = entry['request']
        current = request['expected_review_fingerprint'] == report['review_fingerprint']
        report['operator_decision'] = {'revision':entry['revision'], 'actor_id':entry['actor_id'],
            'at':entry['at'], 'current':current, 'request':deepcopy(request), 'receipt_sha256':entry['sha256']}
        if current and request['action'] == 'confirm':
            # This is labelled an operator decision, never an official PASSED.
            report['state'] = 'operator_confirmed'
            report['reason'] = 'carrier_operator_confirmed_current_sources'
            report['resolution'] = {'proposal': {'identification_number':request['eori'],
                'party_snapshot': {'name':request['name'], 'country':request['country']},
                'source':'operator_review', 'decision_receipt_sha256':entry['sha256']}}
    return report


def record(draft_id, actor, payload):
    from app.domain.document_register import carrier_preparation as preparation
    from app.domain.document_register.shipment_countries import reference
    from app.services.audit import log_event_system
    request = DecisionIn.model_validate(payload).model_dump(mode='json')
    with packages.SessionLocal() as db:
        draft, docs, client = packages._context(db, draft_id, actor)
        ledger = load(draft, client)
        # Replayed request is answered before new context validation, without writing.
        for entry in ledger['entries']:
            if entry['request']['request_id'] == request['request_id']:
                if entry['request'] != request or entry['actor_id'] != actor: fail('request_reused')
                return {'saved':True, 'replayed':True, 'revision':entry['revision'], 'receipt_sha256':entry['sha256']}
        report = preparation.current_report(db, draft, docs, client, actor, lock=True)
        if (not report.get('scope_verified') or ledger['revision'] != request['expected_revision']
                or report.get('review_fingerprint') != request['expected_review_fingerprint']): fail('context_changed')
        if ledger['revision'] >= 50: fail('history_limit')
        if request['country'] not in reference()['aliases']: fail('country_unknown')
        if request['eori'] == 'LT999999999999999': fail('placeholder_eori')
        if request['action'] == 'revoke' and (not ledger['entries'] or ledger['entries'][-1]['request']['action'] != 'confirm'):
            fail('nothing_to_revoke')
        entry = {'revision':ledger['revision']+1, 'draft_id':draft.id, 'client_id':client,
                 'actor_id':actor, 'at':datetime.now(timezone.utc).isoformat(), 'request':request,
                 'source_document':report['source_document'], 'previous_sha256':ledger['entries'][-1]['sha256'] if ledger['entries'] else None}
        entry['sha256'] = registry.digest(entry)
        ledger['entries'].append(entry); ledger['revision'] += 1
        draft.extracted_data = {**deepcopy(draft.extracted_data or {}), KEY:ledger}
        log_event_system(db, 'document_register.carrier.operator_decision', client_id=client,
                         user_id=actor, meta_dict={'draft_id':draft.id, **entry})
        return {'saved':True, 'replayed':False, 'revision':entry['revision'], 'receipt_sha256':entry['sha256']}


def inspect_case(draft_id, actor):
    from app.domain.document_register.carrier_preparation import current_report
    with packages.SessionLocal() as db:
        draft, docs, client = packages._context(db, draft_id, actor, lock=False)
        return current_report(db, draft, docs, client, actor, lock=False)
