"""Bounded manual BAP TEST intents. No startup jobs or production transport.

Confirmed tickets exist only in the caller's memory. The opt-in is deliberately
separate from login: BAP_TEST_LOGIN_ENABLED alone never enables a send.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, StringConstraints, field_validator, model_validator
from sqlalchemy import select, update, text
from sqlalchemy.exc import IntegrityError

from app.domain.bap import test_login
from app.domain.submissions import order_submission_messages_repo as messages
from app.domain.submissions.state_machine import MANUAL_TEST_KEY as KEY, validate_transition
from app.db import order_submissions_repo as repo
from app.integrations.customs.em_vartai_response_parser import (
    _one_xml_tree, _one_xml_text, decode_one_xml_content,
    parse_one_xml_soap, parse_one_xml_diagnostic,
    one_xml_metadata_refs,
)
from app.models.bap_user_cert_request import BapUserCertRequest
from app.models.order_submission import OrderSubmission
from app.services.audit import log_event, log_event_system

PURPOSES = {'record_submit', 'record_read'}
SHA = Annotated[StrictStr, StringConstraints(pattern=r'^[0-9a-f]{64}$')]
Positive = Annotated[StrictInt, Field(gt=0)]
WireText = Annotated[StrictStr, StringConstraints(min_length=1, max_length=35)]


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(value) -> str:
    return digest(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf8'))


def enabled() -> None:
    if os.getenv('BAP_RECORD_TEST_ENABLED', '0') != '1':
        raise HTTPException(503, 'BAP_ONE_XML_TEST_DISABLED')


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class Party(StrictModel):
    identifier: WireText
    domain: WireText

    @field_validator('identifier', 'domain')
    @classmethod
    def exact(cls, value):
        if value != value.strip():
            raise ValueError('routing must be exact, without surrounding whitespace')
        return value


class Routing(StrictModel):
    sender: Party
    recipient: Party
    agreement_ref: Annotated[StrictStr, StringConstraints(min_length=1, max_length=255)] | None = None
    agreement_sha256: SHA | None = None

    @field_validator('agreement_ref')
    @classmethod
    def provenance(cls, value):
        if value is not None and (not value.strip() or value != value.strip()):
            raise ValueError('exact nonblank provenance reference required')
        return value


class ArchiveParty(StrictModel):
    # CorrespondentType is xs:string. The legacy upload's 35-character limit
    # is deliberately not applied here; the complete context stays bounded.
    identifier: Annotated[StrictStr, StringConstraints(min_length=1)]
    domain: Annotated[StrictStr, StringConstraints(min_length=1)]

    @field_validator('identifier', 'domain')
    @classmethod
    def exact(cls, value):
        return Party.exact(value)


class ArchiveRouting(StrictModel):
    sender: ArchiveParty
    recipient: ArchiveParty

    @model_validator(mode='after')
    def bounded_context(self):
        if len(self.model_dump_json().encode('utf8')) > 16_384:
            raise ValueError('transport context exceeds the application input budget')
        return self


class RetryIntent(StrictModel):
    previous_submission_id: Positive
    reason: Annotated[StrictStr, StringConstraints(min_length=1, max_length=500)]

    @field_validator('reason')
    @classmethod
    def nonblank(cls, value):
        if not value.strip() or value != value.strip():
            raise ValueError('exact nonblank retry reason required')
        return value


class SubmitIntent(StrictModel):
    source: Literal['upload', 'archive_artifact'] = 'upload'
    record_id: Positive
    dataset_id: Positive
    dataset_version: Positive
    expected_dataset_sha256: SHA
    idempotency_key: StrictStr
    expected_xml_sha256: SHA
    routing: Routing | None = None
    acknowledge_one_send: Literal[True]
    acknowledge_routing_source: Literal[True] | None = None
    restart_expired_challenge: bool = False
    retry: RetryIntent | None = None

    @field_validator('acknowledge_one_send', 'acknowledge_routing_source', mode='before')
    @classmethod
    def true_only(cls, value):
        if value is not None and value is not True:
            raise ValueError('explicit JSON true required')
        return value

    @model_validator(mode='after')
    def upload_routing_remains_explicit(self):
        if self.retry is not None and (self.source != 'archive_artifact' or self.restart_expired_challenge):
            raise ValueError('retry requires selected stored XML and a new intent')
        if self.source == 'upload' and (self.routing is None or not self.routing.agreement_ref or not self.routing.agreement_sha256 or self.acknowledge_routing_source is not True):
            raise ValueError('legacy upload requires its explicit routing source')
        return self

    @field_validator('idempotency_key')
    @classmethod
    def uuid_text(cls, value):
        if str(uuid.UUID(value)) != value:
            raise ValueError('canonical UUID required')
        return value


class ReadIntent(StrictModel):
    submission_id: Positive
    idempotency_key: StrictStr
    expected_submission_binding_sha256: SHA
    acknowledge_read_only: Literal[True]

    @field_validator('idempotency_key')
    @classmethod
    def uuid_text(cls, value):
        return SubmitIntent.uuid_text(value)

    @field_validator('acknowledge_read_only', mode='before')
    @classmethod
    def true_only(cls, value):
        return SubmitIntent.true_only(value)


def exact_form(request, expected):
    # File/Form dependencies parse this once. Do not silently accept duplicate
    # fields, an additional file, or a client-supplied identity/purpose override.
    form = getattr(request, '_form', None)
    if form is None:
        raise HTTPException(422, 'BAP_ONE_XML_MULTIPART_REQUIRED')
    keys = [k for k, _ in form.multi_items()]
    if len(keys) != len(set(keys)) or set(keys) != expected:
        raise HTTPException(422, 'BAP_ONE_XML_MULTIPART_FIELDS_INVALID')


def parse_intent(purpose: str, raw: str):
    def unique(pairs):
        out = {}
        for k, v in pairs:
            if k in out:
                raise ValueError('duplicate JSON key')
            out[k] = v
        return out
    try:
        if purpose not in PURPOSES:
            raise ValueError('purpose')
        if not isinstance(raw, str) or len(raw) > 16_384:
            raise ValueError('intent size')
        value = json.loads(raw, object_pairs_hook=unique)
        return (SubmitIntent if purpose == 'record_submit' else ReadIntent).model_validate(value)
    except (ValueError, TypeError):
        raise HTTPException(422, 'BAP_ONE_XML_INTENT_INVALID') from None


def block_legacy(row) -> None:
    c = (row.generation_meta_json or {}).get('test_login_challenge') or {}
    if c.get('purpose') in PURPOSES and (c.get('phase') in {'INITIATING', 'CONFIRMING'} or
            (c.get('expires_at', 0) > time.time() and c.get('phase') not in {'COMPLETE', 'FAILED', 'CANCELLED'})):
        raise HTTPException(409, 'BAP_ONE_XML_PURPOSE_MISMATCH')


def fresh_submission(db, sid):
    return db.execute(select(OrderSubmission).where(OrderSubmission.id == sid)
                      .execution_options(populate_existing=True).with_for_update()).scalar_one_or_none()


def _request_hash(intent):
    value = intent.model_dump(exclude_none=True)
    if intent.source == 'archive_artifact':
        # These correspondents are derived from the selected saved XML.
        value.pop('routing', None)
    return canonical(value)


def inspect_manual_chain(db, record_id):
    """Read-only record-wide view. Callers enforce tenant access themselves.

    A missing/expired challenge is not evidence of a terminated operation.
    Only the durable, audited pre-submit authentication terminal proof qualifies.
    """
    sources = db.execute(text("SELECT id,dataset_id FROM record_submissions WHERE record_id=:rid"),
                         {'rid': record_id}).mappings().all()
    owners = {r['id']: r['dataset_id'] for r in sources}
    history = list(db.execute(select(OrderSubmission).where(
        OrderSubmission.record_submission_id.in_(owners)).order_by(OrderSubmission.id)
        .execution_options(populate_existing=True)).scalars()) if owners else []
    result = dict(history=history, can_start=not history, can_retry=False,
                  previous_submission_id=history[-1].id if history else None,
                  blocking_submission_id=None, block_reason=None)
    if not history:
        return result
    result['block_reason'] = 'BAP_MANUAL_RETRY_NOT_PROVEN_NOT_SENT'
    if len(history) > 128:
        result['block_reason'] = 'BAP_MANUAL_HISTORY_REVIEW_REQUIRED'
        return result
    root = history[0]
    record = db.execute(text("SELECT lrn,client_id FROM records WHERE id=:rid"), {'rid':record_id}).mappings().first()
    try:
        if not record or not root.lrn or root.lrn != record['lrn']:
            raise ValueError('root')
        for index, row in enumerate(history):
            state = (row.last_result_json or {}).get(KEY)
            binding = state['binding']
            source = binding['source_binding']
            if (row.order_id is not None or state['mode'] != 'manual_test' or binding['environment'] != 'test'
                or canonical(binding) != state['binding_sha256'] or binding['submission_id'] != row.id
                or binding['record_submission_id'] != row.record_submission_id
                or source['record_id'] != record_id or source['dataset_id'] != owners[row.record_submission_id]
                or binding['client_id'] != record['client_id'] or binding['lrn'] != root.lrn
                or row.sha256 != binding['xml_sha256']
                or row.max_retries != 0 or row.retry_count != 0 or row.next_retry_at is not None or row.next_poll_at is not None):
                raise ValueError('binding')
            if index == 0:
                if any(v is not None for v in (row.manual_root_submission_id, row.manual_previous_submission_id, row.manual_sequence)):
                    raise ValueError('root shape')
            else:
                retry = binding['manual_retry']
                if (row.lrn is not None or row.manual_root_submission_id != root.id
                    or row.manual_previous_submission_id != history[index-1].id or row.manual_sequence != index+1
                    or retry['root_submission_id'] != root.id or retry['previous_submission_id'] != history[index-1].id
                    or retry['sequence'] != index+1
                    or retry['previous_binding_sha256'] != history[index-1].last_result_json[KEY]['binding_sha256']
                    or retry['previous_terminal_proof_sha256'] != history[index-1].last_result_json[KEY]['terminal_proof_sha256']):
                    raise ValueError('retry shape')
    except (KeyError, ValueError, TypeError, AttributeError):
        result['block_reason'] = 'BAP_MANUAL_CHAIN_INVALID'
        return result
    from app.models.audit_log import AuditLog
    for row in history:
        result['blocking_submission_id'] = row.id
        state = row.last_result_json[KEY]
        binding = state['binding']
        proof = state.get('terminal_proof')
        expected = dict(kind='authentication_failed_before_submit', submission_id=row.id,
                        submission_binding_sha256=state['binding_sha256'],
                        actor_user_id=binding['actor_user_id'], client_id=binding['client_id'],
                        bap_request_id=binding['bap_request_id'])
        if (row.status != 'draft' or state.get('phase') != 'AUTHENTICATION_FAILED_BEFORE_SUBMIT'
            or state.get('delivery') != 'NOT_SENT' or state.get('submit_consumed') is not False
            or state.get('recording') != 'COMMITTED' or state.get('attempt_ref') is not None
            or state.get('doc_id') is not None or state.get('response_doc_id') is not None
            or not isinstance(proof, dict) or any(proof.get(k) != v for k,v in expected.items())
            or not isinstance(proof.get('challenge_id'), str) or len(proof['challenge_id']) != 24
            or not isinstance(proof.get('completed_at_utc'), str)
            or canonical(proof) != state.get('terminal_proof_sha256')):
            return result
        if db.execute(text("SELECT id FROM order_submission_attempts WHERE order_submission_id=:sid LIMIT 1"), {'sid':row.id}).first():
            return result
        audits = db.execute(select(AuditLog).where(AuditLog.event_type=='bap_one_xml.authentication_failed_before_submit',
            AuditLog.client_id==binding['client_id'], AuditLog.user_id==binding['actor_user_id'])
            .order_by(AuditLog.id.desc()).limit(2048)).scalars()
        witnessed = False
        for audit in audits:
            try:
                meta = json.loads(audit.meta_json)
                witnessed = (meta.get('transport_submission_id') == row.id
                    and meta.get('binding_sha256') == state['binding_sha256']
                    and meta.get('challenge_id') == proof['challenge_id']
                    and meta.get('proof_sha256') == state['terminal_proof_sha256'])
            except (ValueError, TypeError, AttributeError):
                continue
            if witnessed:
                break
        if not witnessed:
            return result
        # Inspect the original BAP as well, including when the new action uses
        # another same-client TEST identity. An in-flight challenge never expires
        # into retry permission. Later unrelated closed challenges are harmless.
        bap = db.execute(select(BapUserCertRequest).where(BapUserCertRequest.id==binding['bap_request_id'])
                         .execution_options(populate_existing=True)).scalar_one_or_none()
        if bap is None or bap.client_id != binding['client_id']:
            return result
        challenge = (bap.generation_meta_json or {}).get('test_login_challenge') or {}
        if challenge.get('submission_id') == row.id and challenge.get('purpose') == 'record_submit':
            if challenge.get('id') != proof['challenge_id'] or challenge.get('phase') != 'FAILED':
                return result
    result.update(can_retry=True, blocking_submission_id=None, block_reason=None)
    return result


class RecordingFailure(RuntimeError):
    pass


class ManualIntent:
    """The reviewed checkpoint adapter: real ORM/CAS/audit, no generic retry."""
    def __init__(self, db, request, user, bap_id: int):
        self.db, self.request = db, request
        self.uid, self.cid, self.bap_id = int(user.id), user.client_id, bap_id
        self.sid = None
        self.owned = []
        self.commit_attempted = False
        self.recording = 'COMMITTED'
        self.may_have_sent = False
        self.memory = {}
        self.identity_snapshot = None
        self.purpose = None
        self.challenge_id = None
        self.purpose_hash = None
        self.operation_counts = {}
        self.observed = {}
        self._session_ticket = None

    def bap(self):
        row = self.db.execute(select(BapUserCertRequest).where(
            BapUserCertRequest.id == self.bap_id, BapUserCertRequest.client_id == self.cid,
            BapUserCertRequest.archived_at.is_(None)).execution_options(populate_existing=True)
            .with_for_update()).scalar_one_or_none()
        if row is None:
            raise HTTPException(404, 'BAP_REQUEST_NOT_FOUND')
        meta = row.generation_meta_json or {}
        c = meta.get('test_login_challenge') or {}
        if getattr(self, '_persist_auto_owner', False) and c.get('automatic'):
            # Persistence only: a revoked identity cannot erase a claimed
            # HTTP result. This path never authorizes a new network operation.
            saved = self.db.execute(select(OrderSubmission.last_result_json).where(
                OrderSubmission.id == self.sid)).scalar_one_or_none() or {}
            state = saved.get(KEY) or {}
            binding = state.get('binding') or {}
            auth = c['automatic'].get('authorization') or {}
            original = {k:auth.get(k) for k in ('rin_sha256','eori','thumbprint')}
            if (self.purpose != 'record_read' or c.get('purpose') != 'record_read'
                    or not self.challenge_id or c.get('id') != self.challenge_id
                    or c.get('submission_id') != self.sid or c.get('user_id') != self.uid
                    or c.get('client_id') != self.cid or c.get('bap_request_id') != self.bap_id
                    or c.get('binding_sha256') != self.purpose_hash
                    or (not c.get('claimed_steps') and not (getattr(self, '_cancel_unclaimed_auto_owner', False)
                        and c.get('phase') == 'INITIATING'))
                    or state.get('recording') != 'COMMITTED' or state.get('mode') != 'manual_test'
                    or binding.get('environment') != 'test' or binding.get('submission_id') != self.sid
                    or binding.get('actor_user_id') != self.uid or binding.get('client_id') != self.cid
                    or binding.get('bap_request_id') != self.bap_id or binding.get('identity') != original
                    or canonical(binding) != state.get('binding_sha256')
                    or c.get('submission_binding_sha256') != state.get('binding_sha256')):
                raise HTTPException(409, 'BAP_ONE_XML_CONFIRMATION_OWNER_CHANGED')
            self.identity_snapshot = original
            return row
        thumb = (row.crt_parse_meta_json or {}).get('thumbprint_sha1', '')
        if meta.get('environment') != 'test' or not meta.get('rin') or not meta.get('represented_eori') or len(thumb) != 40:
            raise HTTPException(409, 'BAP_TEST_IDENTITY_REQUIRED')
        snapshot = {'rin_sha256': digest(meta['rin'].encode()), 'eori': meta['represented_eori'], 'thumbprint': thumb}
        if self.identity_snapshot is not None and snapshot != self.identity_snapshot:
            raise HTTPException(409, 'BAP_TEST_IDENTITY_CHANGED')
        self.identity_snapshot = snapshot
        return row

    def locked(self):
        bap = self.bap()
        # BAP -> source record/dataset -> common transport. No Order exists.
        owner = self.db.execute(select(OrderSubmission.record_submission_id).where(OrderSubmission.id==self.sid)).scalar_one_or_none()
        if owner is None:
            raise HTTPException(404,'SUBMISSION_NOT_FOUND')
        source = self.db.execute(text("SELECT rs.record_id,rs.dataset_id,r.client_id FROM record_submissions rs JOIN records r ON r.id=rs.record_id WHERE rs.id=:sid"),{'sid':owner}).mappings().first()
        if source is None or source['client_id'] != self.cid:
            raise HTTPException(404,'SUBMISSION_NOT_FOUND')
        lock = ' FOR UPDATE' if self.db.get_bind().dialect.name=='postgresql' else ''
        self.db.execute(text('SELECT id FROM records WHERE id=:id'+lock),{'id':source['record_id']}).one()
        self.db.execute(text('SELECT id FROM record_datasets WHERE id=:id'+lock),{'id':source['dataset_id']}).one()
        row = fresh_submission(self.db,self.sid)
        if row is None or row.record_submission_id != owner or row.order_id is not None:
            raise HTTPException(404,'SUBMISSION_NOT_FOUND')
        state = deepcopy((row.last_result_json or {}).get(KEY))
        if not isinstance(state, dict) or state.get('mode') != 'manual_test':
            raise HTTPException(409, 'BAP_ONE_XML_STATE_INVALID')
        binding = state.get('binding') or {}
        if binding.get('record_submission_id') != owner or binding.get('source_binding',{}).get('record_id') != source['record_id'] or binding.get('source_binding',{}).get('dataset_id') != source['dataset_id']:
            raise HTTPException(409,'RECORD_TRANSPORT_OWNER_CHANGED')
        if canonical(binding) != state.get('binding_sha256') or binding.get('actor_user_id') != self.uid or binding.get('client_id') != self.cid or binding.get('bap_request_id') != self.bap_id or binding.get('identity') != self.identity_snapshot:
            raise HTTPException(409, 'BAP_ONE_XML_BINDING_MISMATCH')
        return bap, row, state

    def locked_for_read_completion(self, *, allow_unclaimed_cancel=False):
        previous = getattr(self, '_persist_auto_owner', False)
        previous_cancel = getattr(self, '_cancel_unclaimed_auto_owner', False)
        self._persist_auto_owner = True
        # Only exact-owner cancellation can close a prepared operation whose
        # first claim was denied; this never authorizes a network step.
        self._cancel_unclaimed_auto_owner = allow_unclaimed_cancel
        try:
            return self.locked()
        finally:
            self._persist_auto_owner = previous
            self._cancel_unclaimed_auto_owner = previous_cancel

    def require_current_head(self, row):
        source = row.last_result_json[KEY]['binding']['source_binding']
        chain = inspect_manual_chain(self.db, source['record_id'])
        if chain['block_reason'] in {'BAP_MANUAL_CHAIN_INVALID','BAP_MANUAL_HISTORY_REVIEW_REQUIRED'}:
            raise HTTPException(409, chain['block_reason'])
        if chain['previous_submission_id'] != row.id:
            raise HTTPException(409, 'BAP_MANUAL_ATTEMPT_SUPERSEDED')
        if chain['blocking_submission_id'] not in (None, row.id):
            raise HTTPException(409, 'BAP_MANUAL_PREVIOUS_ATTEMPT_NOT_SAFE')

    def replay_submit(self, intent):
        """Exact HTTP retry only: no new challenge, audit or network."""
        row = self.db.execute(select(OrderSubmission).where(
            OrderSubmission.record_submission_id.is_not(None),
            OrderSubmission.idempotency_key==intent.idempotency_key)
            .execution_options(populate_existing=True)).scalar_one_or_none()
        if row is None:
            return None
        state = (row.last_result_json or {}).get(KEY) or {}
        binding = state.get('binding') or {}
        if (canonical(binding) != state.get('binding_sha256')
            or binding.get('actor_user_id') != self.uid or binding.get('client_id') != self.cid
            or binding.get('bap_request_id') != self.bap_id
            or binding.get('request_intent_sha256') != _request_hash(intent)):
            raise HTTPException(409, 'BAP_ONE_XML_IDEMPOTENCY_CONFLICT')
        self.sid = row.id
        self.locked()
        return dict(queued=False, replayed=True, purpose='record_submit',
                    transport_submission_id=row.id, record_submission_id=row.record_submission_id,
                    record_id=intent.record_id, dataset_id=intent.dataset_id,
                    dataset_version=intent.dataset_version, state=state.get('phase'),
                    delivery=state.get('delivery'), retryable=False)

    def source_binding(self, intent, data):
        from app.integrations.records_submission_bridge import prepare_record_transport_binding
        result = prepare_record_transport_binding(db=self.db, record_id=intent.record_id,dataset_id=intent.dataset_id,
            expected_dataset_version=intent.dataset_version,expected_dataset_sha256=intent.expected_dataset_sha256,
            actor_user_id=self.uid,actor_client_id=self.cid,bap_request_id=self.bap_id,bap_client_id=self.cid,
            bap_environment='test',represented_eori=self.identity_snapshot['eori'],xml_bytes=data,
            expected_xml_sha256=intent.expected_xml_sha256,routing=intent.routing.model_dump(exclude_none=True),operator_selected_archive=getattr(intent,'source','upload')=='archive_artifact')['binding']
        from app.services.exporter_gate import require_saved_record_exporter
        require_saved_record_exporter(self.db, intent.record_id, intent.dataset_id, self.cid)
        return result

    def revalidate_source(self, state):
        from types import SimpleNamespace
        b=state['binding']; source=b['source_binding']
        args=SimpleNamespace(record_id=source['record_id'],dataset_id=source['dataset_id'],dataset_version=source['dataset_version'],
            expected_dataset_sha256=source['dataset_sha256'],expected_xml_sha256=b['xml_sha256'],
            routing=(ArchiveRouting if b.get('archive_artifact') else Routing).model_validate(b['routing']),source='archive_artifact' if b.get('archive_artifact') else 'upload')
        if self.source_binding(args,self.xml(state)) != source:
            raise HTTPException(409,'RECORD_TRANSPORT_SOURCE_CHANGED')
        artifact = b.get('archive_artifact')
        if artifact is not None:
            from app.services.record_xml_artifacts import load_bytes
            raw, descriptor, _ = load_bytes(self.db, source['record_id'], source['dataset_id'], self.cid,
                for_manual_submission=True, expected_dataset_sha256=source['dataset_sha256'], expected_xml_sha256=b['xml_sha256'])
            actual = {k:descriptor[k] for k in artifact}
            if actual != artifact or digest(raw) != b['xml_sha256']:
                raise HTTPException(409, 'ARCHIVE_XML_BINDING_CHANGED')
            context = self.archive_transport_context(raw)
            if context != b.get('imdas_context') or context['routing'] != b['routing']:
                raise HTTPException(409, 'IMDAS_TRANSPORT_CONTEXT_CHANGED')

    def put(self, row, state):
        state = deepcopy(state)
        state['revision'] = int(state.get('revision', 0)) + 1
        row.last_result_json = {**(row.last_result_json or {}), KEY: state}
        row.updated_at = datetime.now(timezone.utc)
        self.db.add(row)
        self.memory = deepcopy(state)

    def transition(self, row, status):
        old = row.status
        validate_transition(old, status)
        row.status = status
        repo.append_submission_event(self.db, submission_id=row.id, event_type='bap_one_xml_state',
            event_status=status, provider='direct_emvartai', details={'from': old, 'to': status})

    def commit(self, kind, extra=None):
        safe = {'bap_request_id': self.bap_id, 'transport_submission_id': self.sid, 'record_submission_id': self.memory.get('binding',{}).get('record_submission_id'), **{k:self.memory.get('binding',{}).get('source_binding',{}).get(k) for k in ('record_id','dataset_id','dataset_version')}}
        for k, v in (extra or {}).items():
            if k in {'attempt_ref', 'xml_sha256', 'binding_sha256', 'http_status', 'result_code', 'doc_id', 'response_doc_id', 'kind', 'error_count', 'state', 'challenge_id', 'proof_sha256'}:
                safe[k] = v
        self.commit_attempted = True
        try:
            args = dict(db=self.db, user_id=self.uid, client_id=self.cid,
                        event_type='bap_one_xml.' + kind, meta_dict=safe)
            if self.request is None:
                log_event_system(**args)
            else:
                log_event(request=self.request, **args)
        except Exception as exc:
            self.db.rollback()
            self.recording = 'COMMIT_UNKNOWN'
            # Never delete a file that might now have a committed reference.
            raise RecordingFailure('BAP_ONE_XML_COMMIT_UNKNOWN') from exc
        self.commit_attempted = False
        self.owned.clear()

    def abort_before_commit(self):
        self.db.rollback()
        if not self.commit_attempted:
            messages.discard_uncommitted_owned(self.owned)
            self.owned.clear()

    def finish_confirmation(self, summary):
        if self.recording != 'COMMITTED':
            return
        bap, row, state = self.locked_for_read_completion()
        c = deepcopy(bap.generation_meta_json.get('test_login_challenge') or {})
        if c.get('id') != self.challenge_id or c.get('binding_sha256') != self.purpose_hash:
            raise HTTPException(409, 'BAP_ONE_XML_CONFIRMATION_OWNER_CHANGED')
        self.require_current_head(row)
        terminal = None
        if summary is None and self.purpose == 'record_submit':
            if (state.get('submit_consumed') is not False or state.get('delivery') != 'NOT_SENT'
                or state.get('phase') != 'PREPARED' or row.status != 'draft'
                or state.get('attempt_ref') is not None or c.get('phase') != 'CONFIRMING'
                or not c.get('used') or self.may_have_sent
                or self.db.execute(text("SELECT id FROM order_submission_attempts WHERE order_submission_id=:sid LIMIT 1"), {'sid':row.id}).first()):
                raise HTTPException(409, 'BAP_MANUAL_AUTH_FAILURE_NOT_PROVEN_PRE_SUBMIT')
            terminal = dict(kind='authentication_failed_before_submit', submission_id=row.id,
                submission_binding_sha256=state['binding_sha256'], actor_user_id=self.uid,
                client_id=self.cid, bap_request_id=self.bap_id, challenge_id=c['id'], completed_at_utc=now())
            state.update(phase='AUTHENTICATION_FAILED_BEFORE_SUBMIT', terminal_proof=terminal,
                         terminal_proof_sha256=canonical(terminal))
        if summary is None and self.purpose == 'record_read':
            state['latest_read'] = dict(checked_at_utc=now(), read_intent_ref=c['read_intent_ref'],
                                        state='READ_FAILED', response_doc_id=None,
                                        message_type=None, error='AUTHENTICATION_FAILED_NO_RESEND')
        if summary is None and self.purpose == 'record_read':
            from app.domain.bap.automatic_response_read import completed
            completed(self, bap, state, c, state['latest_read'])
        c['phase'] = 'COMPLETE' if summary is not None else 'FAILED'
        meta = {**bap.generation_meta_json, 'test_login_challenge': c}
        if summary is not None:
            # Explicit legacy summary allowlist: never the internal consumer
            # result or confirmed ticket, even if a future caller adds fields.
            allowed = {'environment', 'eori', 'rin', 'company', 'business_profiles', 'profiles', 'imdas_profiles',
                       'ntks_profiles', 'checked_at_utc', 'login_verified',
                       'representation_verified', 'business_messages_tested'}
            meta.update(test_login_result={k: v for k, v in summary.items() if k in allowed},
                        test_login_error=None, remote_login_verified=True)
        else:
            meta['test_login_error'] = 'AUTH_FAILED_PRE_SUBMIT'
        bap.generation_meta_json = meta
        self.put(row, state)
        self.commit('authentication_failed_before_submit' if terminal else
                    ('confirmation_finished' if summary is not None else 'authentication_failed'),
                    {'binding_sha256':state['binding_sha256'], 'challenge_id':c['id'],
                     'proof_sha256':canonical(terminal)} if terminal else None)

    def _new_challenge(self, bap, state, purpose_hash, owner):
        cid = uuid.uuid4().hex[:24]
        c = {'id': cid, 'purpose': self.purpose, 'submission_id': self.sid,
             'outbound_message_id': state['binding']['outbound_message_id'],
             'binding_sha256': purpose_hash, 'submission_binding_sha256': state['binding_sha256'],
             'user_id': self.uid, 'client_id': self.cid, 'bap_request_id': self.bap_id,
             'thumbprint': self.identity_snapshot['thumbprint'], 'ticket_hash': None,
             'created_at': time.time(), 'expires_at': time.time() + (120 if getattr(self, 'delivery', 'manual') == 'helper' else 600),
             'used': False, 'phase': 'INITIATING', 'start_owner_ref': owner}
        bap.generation_meta_json = {**bap.generation_meta_json, 'test_login_challenge': c}
        self.challenge_id, self.purpose_hash = cid, purpose_hash
        return c

    def prepare_submit(self, intent: SubmitIntent, data: bytes, *, delivery="manual"):
        enabled()
        replay = self.replay_submit(intent)
        if replay is not None:
            return replay
        if intent.source == 'archive_artifact' and getattr(self, 'archive_artifact', None) is None:
            raise HTTPException(422, 'ARCHIVE_XML_STORED_SOURCE_REQUIRED')
        if delivery not in {'manual', 'helper'}:
            raise HTTPException(422, 'BAP_RECORD_DELIVERY_INVALID')
        self.delivery = delivery
        self.purpose = 'record_submit'
        try:
            data.decode('utf8')
            tree = _one_xml_tree(data)
            if tree.tag != '{http://lrmuitine.lt/mdas/IE515.xsd}IE515' or any(x.tag.rsplit('}', 1)[-1] == 'Attachment' for x in tree.iter()):
                raise ValueError('minimal EX only')
            mid = _one_xml_text(tree, 'messageIdentification', True)
            lrn = _one_xml_text(tree, 'Declaration/lrn', True)
            if digest(data) != intent.expected_xml_sha256:
                raise ValueError('SHA mismatch')
        except (ValueError, UnicodeError, test_login.ET.ParseError):
            raise HTTPException(422, 'BAP_ONE_XML_INVALID_DOCUMENT_OR_SHA') from None
        bap = self.bap()
        connection=self.db.connection()
        if connection.dialect.name=='sqlite' and not connection.connection.driver_connection.in_transaction:
            connection.exec_driver_sql('BEGIN IMMEDIATE')
        source = self.source_binding(intent,data)
        replay = self.replay_submit(intent)
        if replay is not None:
            return replay
        # source_binding locks Records on PostgreSQL; this lock is shared by
        # every dataset and BAP identity for this declaration.
        chain = inspect_manual_chain(self.db, intent.record_id)
        previous = None
        if chain['history']:
            if intent.retry is None:
                raise HTTPException(409, 'BAP_MANUAL_EXPLICIT_RETRY_REQUIRED')
            if not chain['can_retry']:
                raise HTTPException(409, chain['block_reason'])
            previous = chain['history'][-1]
            if intent.retry.previous_submission_id != previous.id:
                raise HTTPException(409, 'BAP_MANUAL_PREVIOUS_ATTEMPT_CHANGED')
        elif intent.retry is not None:
            raise HTTPException(409, 'BAP_MANUAL_PREVIOUS_ATTEMPT_REQUIRED')
        from app.services.ie515_export import check_ie515_document
        check=check_ie515_document(data.decode('utf8'))
        if intent.source != 'archive_artifact' and (not check.get('checked') or not check.get('valid')):
            raise HTTPException(422,'RECORD_TRANSPORT_XSD_INVALID')
        rs=self.db.execute(text('SELECT id,submit_mode,status FROM record_submissions WHERE record_id=:rid AND dataset_id=:did'),
            {'rid':intent.record_id,'did':intent.dataset_id}).mappings().first()
        if rs is None:
            try:
                with self.db.begin_nested():
                    rs=self.db.execute(text("INSERT INTO record_submissions(record_id,dataset_id,submit_mode,status,created_by_user_id) VALUES(:rid,:did,'real','armed',:uid) RETURNING id,submit_mode,status"),
                        {'rid':intent.record_id,'did':intent.dataset_id,'uid':self.uid}).mappings().one()
            except IntegrityError:
                raise HTTPException(409,'RECORD_TRANSPORT_SOURCE_CONFLICT') from None
        if rs['submit_mode']!='real' or rs['status'] not in {'armed','awaiting_response','failed','rejected'}:
            raise HTTPException(409,'RECORD_TRANSPORT_EXISTING_SOURCE_CONFLICT')
        row=None
        created=row is None
        if created:
            try:
                with self.db.begin_nested():
                    row=OrderSubmission(order_id=None,record_submission_id=rs['id'],transport='direct_emvartai',status='draft',
                        sha256=digest(data),lrn=None if previous else lrn,idempotency_key=intent.idempotency_key,retry_count=0,max_retries=0,
                        manual_root_submission_id=chain['history'][0].id if previous else None,
                        manual_previous_submission_id=previous.id if previous else None,
                        manual_sequence=len(chain['history'])+1 if previous else None)
                    self.db.add(row);self.db.flush()
            except IntegrityError:
                raise HTTPException(409,'RECORD_TRANSPORT_LRN_OR_SOURCE_CONFLICT') from None
        elif row.idempotency_key!=intent.idempotency_key:
            raise HTTPException(409,'RECORD_TRANSPORT_INTENT_CONFLICT')
        self.sid = row.id
        if created:
            outbound_id = messages.record_submission_message(self.db, order_submission_id=row.id,
                direction='outbound', system='em_vartai', message_type='IE515', lrn=lrn, mrn=None,
                remote_message_id=None, payload_bytes=data, summary={'scope': KEY, 'state': 'PREPARED_NOT_SENT'},
                _owned_files=self.owned)
        else:
            old = (row.last_result_json or {}).get(KEY)
            if not isinstance(old, dict):
                raise HTTPException(409, 'BAP_ONE_XML_IDEMPOTENCY_CONFLICT')
            outbound_id = old.get('binding', {}).get('outbound_message_id')
        binding = {'version': 1, 'purpose': self.purpose, 'bap_request_id': self.bap_id,
                   'actor_user_id': self.uid, 'client_id': self.cid, 'record_submission_id': int(rs['id']), 'source_binding': source,
                   'submission_id': row.id, 'outbound_message_id': outbound_id,
                   'xml_sha256': digest(data), 'xml_size': len(data), 'message_identification': mid,
                   'lrn': lrn, 'identity': self.identity_snapshot, 'routing': intent.routing.model_dump(exclude_none=True),
                   'idempotency_key': intent.idempotency_key, 'environment': 'test',
                    'request_intent_sha256': _request_hash(intent),
                   'endpoint': test_login.ENDPOINT, 'acknowledge_one_send': True}
        if previous is not None:
            prior = previous.last_result_json[KEY]
            binding['manual_retry'] = dict(root_submission_id=chain['history'][0].id,
                previous_submission_id=previous.id, sequence=len(chain['history'])+1,
                previous_binding_sha256=prior['binding_sha256'], previous_attempt_ref=prior.get('attempt_ref'),
                previous_terminal_proof_sha256=prior['terminal_proof_sha256'],
                reason=intent.retry.reason, actor_user_id=self.uid, client_id=self.cid, approved_at_utc=now())
        if getattr(self, 'archive_artifact', None) is not None:
            binding['archive_artifact'] = self.archive_artifact
            binding['imdas_context'] = self.imdas_context
            binding['operator_selected_version'] = True
            binding['local_validation'] = {'xsd_checked':check.get('checked') is True,'xsd_valid':check.get('valid') is True,'business_rules_checked':False}
        h = canonical(binding)
        if created:
            state = {'schema_version': 1, 'mode': 'manual_test', 'revision': 0, 'binding': binding,
                     'binding_sha256': h, 'submit_consumed': False, 'phase': 'PREPARED',
                     'delivery': 'NOT_SENT', 'recording': 'COMMITTED', 'document_outcome': 'PENDING',
                     'doc_id': None, 'response_doc_id': None, 'attempt_ref': None}
        else:
            state = deepcopy(row.last_result_json[KEY])
            if state.get('binding_sha256') != h or state.get('binding') != binding:
                raise HTTPException(409, 'BAP_ONE_XML_IDEMPOTENCY_CONFLICT')
            c = (bap.generation_meta_json or {}).get('test_login_challenge') or {}
            if state.get('submit_consumed') or row.status != 'draft':
                raise HTTPException(409, 'BAP_ONE_XML_ALREADY_CONSUMED')
            if not intent.restart_expired_challenge or c.get('expires_at', 0) > time.time():
                raise HTTPException(409, 'BAP_ONE_XML_CHALLENGE_ACTIVE')
        block_legacy(bap)
        self._new_challenge(bap, state, h, uuid.uuid4().hex)
        self.put(row, state)
        self.commit('manual_retry_prepared' if previous else 'prepared', {'binding_sha256': h, 'xml_sha256': digest(data)})
        return self._initiate()

    def archive_transport_context(self, data):
        try:
            context = test_login.ie515_transport_context(data)
            ArchiveRouting.model_validate(context['routing'])
            return context
        except (test_login.LoginError, ValueError):
            raise HTTPException(422, 'IMDAS_SELECTED_XML_TRANSPORT_PARTY_REQUIRED') from None

    def prepare_archive_submit(self, intent: SubmitIntent):
        enabled()
        replay = self.replay_submit(intent)
        if replay is not None:
            return replay
        if intent.source != 'archive_artifact':
            raise HTTPException(422, 'ARCHIVE_XML_SOURCE_REQUIRED')
        bap=self.bap()
        from app.services.record_xml_artifacts import load_bytes
        data, artifact, _ = load_bytes(self.db, intent.record_id, intent.dataset_id, self.cid,
            for_manual_submission=True, expected_dataset_sha256=intent.expected_dataset_sha256,
            expected_xml_sha256=intent.expected_xml_sha256)
        if artifact['dataset_version'] != intent.dataset_version:
            raise HTTPException(409, 'ARCHIVE_XML_CURRENT_VERSION_CHANGED')
        self.imdas_context = self.archive_transport_context(data)
        intent=intent.model_copy(update={'routing':ArchiveRouting.model_validate(self.imdas_context['routing'])})
        self.archive_artifact = {k:artifact[k] for k in ('artifact_id','record_id','dataset_id','dataset_version',
            'dataset_sha256','source_snapshot_sha256','xml_sha256','xml_size_bytes','download_filename','sender_role')}
        # Keep the same immutable outbound snapshot, source revalidation,
        # durable claim/audit, helper delivery and no-resend implementation.
        return self.prepare_submit(intent, data, delivery='helper')

    def read_target(self, row, state):
        self.require_current_head(row)
        if (state.get('submit_consumed') is not True or state.get('recording') != 'COMMITTED'
                or not isinstance(state.get('doc_id'), str) or not state['doc_id'].strip()
                or state.get('delivery') not in {'REPOSITORY_ACKNOWLEDGED', 'RESPONSE_RECEIVED'}):
            raise HTTPException(409, 'BAP_ONE_XML_READ_DOCID_REQUIRED')

    def replay_read(self, intent):
        self.purpose, self.sid = 'record_read', intent.submission_id
        _, row, state = self.locked()
        if state['binding_sha256'] != intent.expected_submission_binding_sha256:
            raise HTTPException(409, 'BAP_ONE_XML_READ_BINDING_REQUIRED')
        history = state.get('read_intent_refs', [])
        if not isinstance(history, list):
            raise HTTPException(409, 'BAP_ONE_XML_READ_HISTORY_REVIEW_REQUIRED')
        if intent.idempotency_key not in history:
            return None
        return dict(queued=False, replayed=True, purpose='record_read',
                    transport_submission_id=row.id, record_submission_id=row.record_submission_id,
                    **{k:state['binding']['source_binding'][k] for k in ('record_id','dataset_id','dataset_version')},
                    state=state.get('phase'), delivery=state.get('delivery'),
                    latest_read=state.get('latest_read'), retryable=False)

    def prepare_read(self, intent: ReadIntent, *, delivery='manual', automatic=None):
        enabled()
        if delivery not in {'manual','helper'}:
            raise HTTPException(422, 'BAP_RECORD_DELIVERY_INVALID')
        self.delivery = delivery
        if automatic is not None:
            self.purpose, self.sid = 'record_read', intent.submission_id
            replay = None
        else:
            replay = self.replay_read(intent)
        if replay is not None:
            if delivery == 'manual':
                raise HTTPException(409, 'BAP_ONE_XML_READ_ALREADY_USED')
            return replay
        bap, row, state = self.locked()
        self.read_target(row, state)
        if state['binding_sha256'] != intent.expected_submission_binding_sha256:
            raise HTTPException(409, 'BAP_ONE_XML_READ_BINDING_REQUIRED')
        block_legacy(bap)
        job = (bap.generation_meta_json or {}).get('signer_job') or {}
        if job.get('status') in {'queued','signing','confirming'} and job.get('expires_at',0) > time.time():
            raise HTTPException(409, 'BAP_RECORD_HELPER_BUSY')
        history = state.get('read_intent_refs', [])
        if automatic is None and len(history) >= 128:
            raise HTTPException(409, 'BAP_ONE_XML_READ_HISTORY_REVIEW_REQUIRED')
        h = canonical({'purpose': self.purpose, 'submission_binding_sha256': state['binding_sha256'],
                       'actor_user_id': self.uid, 'client_id': self.cid, 'bap_request_id': self.bap_id,
                       'read_intent': intent.idempotency_key, 'identity': self.identity_snapshot,
                       'doc_id': state['doc_id'], 'actions': ['GetMessageList', 'GetMessage']})
        c = self._new_challenge(bap, state, h, uuid.uuid4().hex)
        c['read_intent_ref'] = intent.idempotency_key
        c['read_doc_id'] = state['doc_id']
        if automatic is not None:
            from app.domain.bap.automatic_response_read import bind
            if delivery != 'helper' or automatic.get('nonce') != intent.idempotency_key:
                raise HTTPException(409, 'AUTOMATIC_READ_SEQUENCE_CONFLICT')
            c['automatic'] = bind(self, bap, row, state, automatic)
        bap.generation_meta_json = {**bap.generation_meta_json, 'test_login_challenge': c}
        if automatic is None:
            state['read_intent_refs'] = [*history, intent.idempotency_key]
        self.put(row, state)
        self.commit('read_prepared', {'binding_sha256': h, 'doc_id':state['doc_id']})
        return self._initiate()

    def before_auth_step(self, action):
        from app.domain.bap.automatic_response_read import authorize_step
        authorize_step(self, action)

    def _initiate(self):
        # No DB row lock held across the network.
        self.before_auth_step('InitiateLogin')
        try:
            ticket = test_login.initiate()
        except test_login.LoginError:
            if self.purpose == 'record_read':
                bap, row, state = self.locked()
                c = deepcopy((bap.generation_meta_json or {}).get('test_login_challenge') or {})
                if (c.get('id') != self.challenge_id or c.get('binding_sha256') != self.purpose_hash
                        or c.get('phase') != 'INITIATING' or c.get('used')):
                    raise HTTPException(409, 'BAP_ONE_XML_START_OWNER_CHANGED') from None
                c['phase'] = 'FAILED'
                meta = {**bap.generation_meta_json, 'test_login_challenge': c}
                # No new helper job was issued. Remove the prior completed job
                # so status cannot accidentally bind it to this failed read.
                if getattr(self, 'delivery', 'manual') == 'helper':
                    meta['signer_job'] = {}
                bap.generation_meta_json = meta
                state['latest_read'] = dict(checked_at_utc=now(), read_intent_ref=c['read_intent_ref'],
                    state='READ_FAILED', response_doc_id=None, message_type=None,
                    error='LOGIN_INITIATION_FAILED_NO_RESEND')
                from app.domain.bap.automatic_response_read import completed
                completed(self, bap, state, c, state['latest_read'])
                self.put(row, state)
                self.commit('read_initiation_failed', {'challenge_id':c['id'], 'binding_sha256':self.purpose_hash})
            raise HTTPException(502, 'BAP_ONE_XML_LOGIN_INITIATION_FAILED') from None
        self.before_auth_step('issue_helper_job')
        bap, row, state = self.locked()
        self.require_current_head(row)
        c = deepcopy(bap.generation_meta_json.get('test_login_challenge') or {})
        if c.get('id') != self.challenge_id or c.get('binding_sha256') != self.purpose_hash or c.get('expires_at', 0) <= time.time():
            raise HTTPException(409, 'BAP_ONE_XML_START_OWNER_CHANGED')
        c.update(ticket_hash=digest(ticket.encode()), phase='SIGNING')
        meta = {**bap.generation_meta_json, 'test_login_challenge': c}
        if getattr(self, 'delivery', 'manual') == 'helper':
            h = meta.get('signer_helper') or {}
            if h.get('user_id') != self.uid or h.get('thumbprint') != c['thumbprint'] or h.get('expires_at', 0) <= time.time() or time.time() - h.get('last_seen', 0) >= 45:
                raise HTTPException(409, 'BAP_RECORD_HELPER_SCOPE_OR_AVAILABILITY_CHANGED')
            # Only unconfirmed InitiateLogin material, same protected legacy
            # delivery mechanism. The confirmed SSO ticket remains memory-only.
            c['expires_at'] = min(c['expires_at'], time.time() + 120)
            c['record_submission_id'] = row.record_submission_id
            meta['signer_job'] = {'id': c['id'], 'user_id': self.uid, 'client_id': self.cid,
                'bap_request_id': self.bap_id, 'purpose': self.purpose,
                'submission_id': self.sid, 'record_submission_id': row.record_submission_id,
                'binding_sha256': c['binding_sha256'], 'submission_binding_sha256': state['binding_sha256'],
                'thumbprint': c['thumbprint'], 'expires_at': c['expires_at'],
                'status': 'queued', 'ticket': ticket}
        bap.generation_meta_json = meta
        self.put(row, state)
        self.commit('challenge_started', {'binding_sha256': self.purpose_hash})
        if getattr(self, 'delivery', 'manual') == 'helper':
            return {'queued': True, 'purpose': self.purpose, 'transport_submission_id': row.id,
                    'record_submission_id': row.record_submission_id,
                    'record_id': state['binding']['source_binding']['record_id'],
                    'dataset_id': state['binding']['source_binding']['dataset_id']}

        return test_login.package(ticket, c['thumbprint'], self.bap_id, c['id']), {
            'Cache-Control': 'no-store', 'X-BAP-Purpose': self.purpose,
            'X-BAP-Challenge-ID': c['id'], 'X-BAP-Binding-SHA256': c['binding_sha256'],
            'X-BAP-Submission-ID': str(row.id), 'X-BAP-Submission-Binding-SHA256': state['binding_sha256'],
            'X-BAP-Record-Submission-ID': str(row.record_submission_id),
            'X-BAP-Record-ID': str(state['binding']['source_binding']['record_id']),
            'X-BAP-Dataset-ID': str(state['binding']['source_binding']['dataset_id']),
            'X-BAP-Dataset-Version': str(state['binding']['source_binding']['dataset_version'])}

    def claim_confirmation(self, data: bytes, challenge_id: str, binding_hash: str):
        enabled()
        bap = self.bap()
        c = deepcopy(bap.generation_meta_json.get('test_login_challenge') or {})
        self.sid, self.purpose = c.get('submission_id'), c.get('purpose')
        if self.purpose not in PURPOSES:
            raise HTTPException(409, 'BAP_ONE_XML_PURPOSE_MISMATCH')
        bap, row, state = self.locked()
        self.require_current_head(row)
        if self.purpose == 'record_read':
            self.read_target(row, state)
            if c.get('read_doc_id') != state['doc_id']:
                raise HTTPException(409, 'BAP_ONE_XML_READ_BINDING_REQUIRED')
        if (c.get('id') != challenge_id or c.get('binding_sha256') != binding_hash or
                c.get('submission_binding_sha256') != state['binding_sha256'] or
                c.get('user_id') != self.uid or c.get('client_id') != self.cid or
                c.get('thumbprint') != self.identity_snapshot['thumbprint'] or
                c.get('expires_at', 0) <= time.time() or c.get('used') or c.get('phase') != 'SIGNING'):
            raise HTTPException(409, 'BAP_ONE_XML_CONFIRMATION_CONFLICT')
        if self.purpose == 'record_submit' and (state.get('submit_consumed') or row.status != 'draft'):
            raise HTTPException(409, 'BAP_ONE_XML_ALREADY_CONSUMED')
        try:
            test_login.validate_signed(data, c)
        except test_login.LoginError:
            raise HTTPException(422, 'BAP_ONE_XML_SIGNATURE_STRUCTURE_INVALID') from None
        if self.purpose == 'record_submit':
            self.revalidate_source(state)
        c.update(used=True, used_at_utc=now(), phase='CONFIRMING')
        bap.generation_meta_json = {**bap.generation_meta_json, 'test_login_challenge': c}
        if self.purpose == 'record_read':
            state['last_read_intent_ref'] = c['read_intent_ref']
        self.challenge_id, self.purpose_hash = c['id'], c['binding_sha256']
        self.put(row, state)
        self.commit('confirmation_claimed', {'binding_sha256': binding_hash})

    def xml(self, state):
        mid = state['binding']['outbound_message_id']
        message = messages.get_submission_message(self.db, message_id=mid)
        if message is None or message.order_submission_id != self.sid or message.direction != 'outbound':
            raise HTTPException(409, 'BAP_ONE_XML_SNAPSHOT_MISSING')
        root = messages._messages_base_dir().resolve()
        path = payload_path(message.payload_path)
        messages._safe_directory(path.parent)
        if not path.resolve().is_relative_to(root) or path.is_symlink():
            raise HTTPException(409, 'BAP_ONE_XML_SNAPSHOT_PATH_INVALID')
        with path.open('rb') as source:
            data = source.read(1_048_577)
        if len(data) > 1_048_576 or len(data) != state['binding']['xml_size']:
            raise HTTPException(409, 'BAP_ONE_XML_SNAPSHOT_CHANGED')
        if digest(data) != state['binding']['xml_sha256'] or message.payload_sha256 != digest(data):
            raise HTTPException(409, 'BAP_ONE_XML_SNAPSHOT_CHANGED')
        return data

    def consume(self, ticket, tin):
        if self.purpose == 'record_read':
            self.before_auth_step('read_consumer')
        bap, row, state = self.locked()
        if tin != state['binding']['identity']['eori']:
            raise HTTPException(409, 'BAP_ONE_XML_SESSION_CONTEXT_MISMATCH')
        self._session_ticket = ticket
        try:
            return self._consume(ticket, tin, row, state)
        finally:
            self._session_ticket = None

    def _consume(self, ticket, tin, row, state):
        if self.purpose == 'record_read':
            self.read_target(row, state)
            c = (self.bap().generation_meta_json or {}).get('test_login_challenge') or {}
            if c.get('read_doc_id') != state['doc_id']:
                raise HTTPException(409, 'BAP_ONE_XML_READ_BINDING_REQUIRED')
            return self.read_only(ticket, tin)
        if self.purpose != 'record_submit':
            raise HTTPException(409, 'BAP_ONE_XML_PURPOSE_MISMATCH')
        self.require_current_head(row)
        binding = state['binding']
        scope = {'attempt_ref': str(uuid.uuid4()), 'approval_ref': f'bap-one-xml:{row.id}:{state["binding_sha256"]}',
                 'submission_id': row.id, 'xml_sha256': binding['xml_sha256'], 'tin': tin,
                 'message_identification': binding['message_identification'], 'lrn': binding['lrn']}
        if binding.get('archive_artifact'):
            scope['imdas_context'] = binding['imdas_context']
        routing = {f'{name}_{field}': binding['routing'][name][field]
                   for name in ('sender', 'recipient') for field in ('identifier', 'domain')}
        if binding['routing'].get('agreement_ref') and binding['routing'].get('agreement_sha256'):
            routing['source_ref'] = binding['routing']['agreement_ref'] + '#sha256:' + binding['routing']['agreement_sha256']
        else:
            routing['source_ref'] = binding['imdas_context']['rule']+'#sha256:'+canonical(binding['imdas_context'])
        data = self.xml(state)
        return test_login.one_xml_exchange(ticket, tin, scope, data, routing, self.checkpoint)

    def _attempt(self, row, state, facts, code):
        # Exactly one immutable transport result. Read/recovery never invents a
        # second outbound attempt, and an original uncertain attempt stays true.
        exists = self.db.execute(text('SELECT id FROM order_submission_attempts WHERE order_submission_id=:sid AND attempt_no=1'), {'sid': row.id}).first()
        if exists:
            return
        attempt_at = datetime.now(timezone.utc)
        provider_ok = facts.get('result_code') == '1' and 200 <= facts.get('http_status', 0) < 300
        self.db.execute(text('INSERT INTO order_submission_attempts (order_submission_id,attempt_no,mode,provider,provider_ok,provider_error_code,provider_response_raw,created_at) VALUES (:sid,1,:mode,:provider,:ok,:code,NULL,:at) ON CONFLICT(order_submission_id,attempt_no) DO NOTHING'),
            {'sid': row.id, 'mode': 'real', 'provider': 'direct_emvartai',
             'ok': provider_ok, 'code': code, 'at': attempt_at})
        row.last_attempt_no = 1
        row.last_attempt_at = attempt_at
        row.last_provider_ok = provider_ok
        row.last_error_code = code

    def checkpoint(self, kind, facts, payload=None):
        # A post-HTTP persistence failure must not be reported as COMMITTED.
        # Keep any observed DocID in memory separately from durable facts.
        if kind == 'submit_result':
            self.observed = deepcopy(facts)
        try:
            if payload is not None and kind != 'reserve_before_submit':
                import base64
                ticket = self._session_ticket
                if ticket and (ticket.encode() in payload or base64.b64encode(ticket.encode()) in payload):
                    raise ValueError('REMOTE_SESSION_ECHO_NOT_STORED')
            return self._checkpoint(kind, facts, payload)
        except RecordingFailure:
            raise
        except Exception:
            self.recording = 'FAILED'
            self.abort_before_commit()
            raise

    def _checkpoint(self, kind, facts, payload=None):
        completion = self.purpose == 'record_read' and kind in {
            'read_http_result','response_list_result','response_get_result',
            'document_diagnostic','correlated_unclassified','other_technical_content'}
        bap, row, state = self.locked_for_read_completion() if completion else self.locked()
        # inspect_manual_chain refreshes ORM identities (populate_existing).
        # SessionLocal has autoflush=False: read the head before changing status
        # or attempt summary fields, otherwise that refresh discards those changes.
        chain = inspect_manual_chain(self.db, state['binding']['source_binding']['record_id'])
        is_current_head = chain['previous_submission_id'] == row.id
        c = bap.generation_meta_json.get('test_login_challenge') or {}
        if kind == 'reserve_before_submit':
            self.require_current_head(row)
            if (self.purpose != 'record_submit' or c.get('id') != self.challenge_id or
                    c.get('binding_sha256') != self.purpose_hash or not c.get('used') or
                    c.get('phase') != 'CONFIRMING' or state.get('submit_consumed') or
                    row.status != 'draft' or digest(payload) != state['binding']['xml_sha256']):
                raise HTTPException(409, 'BAP_ONE_XML_RESERVATION_CONFLICT')
            self.revalidate_source(state)
            rev = state['revision']
            state.update(submit_consumed=True, attempt_ref=facts['attempt_ref'], reserved_attempt_no=1,
                         phase='RESERVED', delivery='UNKNOWN', reserved_at_utc=now(), revision=rev + 1)
            full = {**row.last_result_json, KEY: state}
            count = self.db.execute(update(OrderSubmission).where(OrderSubmission.id == row.id,
                OrderSubmission.status == 'draft', OrderSubmission.last_result_json[KEY]['revision'].as_integer() == rev,
                OrderSubmission.last_result_json[KEY]['submit_consumed'].as_boolean() == False,
                OrderSubmission.last_result_json[KEY]['binding_sha256'].as_string() == state['binding_sha256'])
                .values(last_result_json=full).execution_options(synchronize_session=False)).rowcount
            if count != 1:
                self.db.rollback()
                raise HTTPException(409, 'BAP_ONE_XML_RESERVATION_CONFLICT')
            self.db.refresh(row)
            self.transition(row, 'queued')
            self.transition(row, 'sending')
            self.memory = deepcopy(state)
            self.commit('reserved', facts)
            self.may_have_sent = True
            return
        if not state.get('submit_consumed'):
            raise HTTPException(409, 'BAP_ONE_XML_NOT_RESERVED')
        if (c.get('id') != self.challenge_id or c.get('binding_sha256') != self.purpose_hash
                or c.get('phase') != 'CONFIRMING' or not c.get('used')):
            raise HTTPException(409, 'BAP_ONE_XML_CONFIRMATION_OWNER_CHANGED')
        if kind.startswith('before_response_'):
            action = 'GetMessageList' if kind.endswith('list') else 'GetMessage'
            self.operation_counts[action] = self.operation_counts.get(action, 0) + 1
            if self.operation_counts[action] > 1:
                raise HTTPException(409, 'BAP_ONE_XML_READ_BUDGET_EXCEEDED')
        if kind == 'read_http_result':
            c = deepcopy(c)
            c['last_network_check_at'] = now()
            bap.generation_meta_json = {**bap.generation_meta_json, 'test_login_challenge':c}
        if kind in {'submit_unknown', 'submit_unreadable'}:
            if not state.get('doc_id') and row.status not in {'failed', 'rejected', 'accepted'}:
                state.update(phase='UNKNOWN_DELIVERY', delivery='UNKNOWN')
            self._attempt(row, state, facts, 'UNKNOWN_DELIVERY')
        elif kind == 'submit_result':
            self.memory.update(facts)
            ok = facts.get('kind') == 'RESULT' and facts.get('result_code') == '1' and 200 <= facts.get('http_status', 0) < 300
            self._attempt(row, state, facts, None if ok else 'GATEWAY_REJECTED')
            state['gateway_information'] = deepcopy(facts.get('information', []))
            if ok and facts.get('doc_id'):
                if state.get('doc_id') not in (None, facts['doc_id']):
                    raise HTTPException(409, 'BAP_ONE_XML_DOCID_CONFLICT')
                state['doc_id'] = facts['doc_id']
                if row.status not in {'failed', 'rejected', 'accepted'}:
                    state.update(delivery='REPOSITORY_ACKNOWLEDGED', phase='AWAITING_RESPONSE')
                if row.status == 'sending':
                    self.transition(row, 'submitted')
                    self.transition(row, 'awaiting_response')
            elif not ok:
                if not state.get('doc_id') and row.status not in {'failed', 'rejected', 'accepted'}:
                    state['phase'] = 'GATEWAY_REJECTED'
                if row.status == 'sending':
                    self.transition(row, 'failed')
            else:
                if not state.get('doc_id') and row.status not in {'failed', 'rejected', 'accepted'}:
                    state['phase'] = 'ACK_WITHOUT_DOCID_REVIEW_REQUIRED'
        elif kind == 'document_diagnostic':
            parsed = parse_one_xml_diagnostic(payload, state['binding']['message_identification'])
            rid = facts.get('response_doc_id')
            if not parsed.get('matched'):
                raise ValueError('DOCUMENT_CORRELATION_REQUIRED')
            expected_outcome = 'TECHNICAL_REJECTION' if parsed['kind'] == 'NACK' else 'BUSINESS_REJECTION'
            if row.status in {'failed', 'rejected', 'accepted'} and state.get('document_outcome') != expected_outcome:
                raise HTTPException(409, 'BAP_ONE_XML_TERMINAL_OUTCOME_CONFLICT')
            if state.get('response_doc_id') not in (None, rid):
                raise HTTPException(409, 'BAP_ONE_XML_RESPONSE_DOCID_CONFLICT')
            self.store_inbound(row, state, payload, rid, parsed['kind'])
            if row.status not in {'failed', 'rejected', 'accepted'}:
                if parsed['kind'] == 'NACK':
                    self.transition(row, 'failed')
                else:
                    if row.status == 'sending':
                        self.transition(row, 'submitted')
                    self.transition(row, 'rejected')
            state.update(phase='DOCUMENT_TECHNICAL_REJECTION' if parsed['kind'] == 'NACK' else 'DOCUMENT_BUSINESS_REJECTION',
                         delivery='RESPONSE_RECEIVED', document_outcome='TECHNICAL_REJECTION' if parsed['kind'] == 'NACK' else 'BUSINESS_REJECTION',
                         response_doc_id=rid, diagnostic=parsed)
        elif kind == 'correlated_unclassified':
            self.store_inbound(row, state, payload, facts['response_doc_id'], facts['kind'])
        elif kind == 'other_technical_content':
            self.store_inbound(row, state, payload, None, 'UNCLASSIFIED')
        if is_current_head and kind in {'submit_unknown','submit_unreadable','submit_result','document_diagnostic'}:
            self.db.execute(text('UPDATE record_submissions SET status=:status,updated_at=:at WHERE id=:id'), {'status':row.status,'at':datetime.now(timezone.utc),'id':row.record_submission_id})
        self.put(row, state)
        self.commit(kind, facts)

    def store_inbound(self, row, state, payload, rid, kind):
        found = self.db.execute(text('SELECT id,payload_sha256 FROM order_submission_messages WHERE order_submission_id=:sid AND direction=:direction AND remote_message_id=:rid'),
            {'sid': row.id, 'direction': 'inbound', 'rid': rid}).all() if rid else []
        if found:
            if any(x.payload_sha256 != digest(payload) for x in found):
                raise HTTPException(409, 'BAP_ONE_XML_RESPONSE_CONTENT_CONFLICT')
            return
        messages.record_submission_message(self.db, order_submission_id=row.id, direction='inbound',
            system='em_vartai', message_type=kind, lrn=state['binding']['lrn'], mrn=None,
            remote_message_id=rid, payload_bytes=payload, summary={'scope': KEY, 'binding_sha256': state['binding_sha256']},
            _owned_files=self.owned)

    def read_only(self, ticket, tin):
        result = self._read_only(ticket, tin)
        if self.recording == 'COMMITTED':
            bap, row, state = self.locked_for_read_completion()
            c = (bap.generation_meta_json or {}).get('test_login_challenge') or {}
            if c.get('id') != self.challenge_id or c.get('binding_sha256') != self.purpose_hash:
                raise HTTPException(409, 'BAP_ONE_XML_CONFIRMATION_OWNER_CHANGED')
            latest = {'checked_at_utc': now(), 'read_intent_ref':c['read_intent_ref'], 'state': result['state'],
                      'response_doc_id': result.get('response_doc_id'),
                      'message_type': result.get('message_type'), 'error': result.get('error')}
            from app.domain.bap.automatic_response_read import completed
            completed(self, bap, state, c, latest)
            state['latest_read'] = latest
            self.put(row, state)
            self.commit('read_finished', {'state':result['state'], 'response_doc_id':result.get('response_doc_id')})
        return result

    def _read_only(self, ticket, tin):
        import xml.etree.ElementTree as ET
        bap, row, state = self.locked()
        imdas = state['binding'].get('imdas_context')
        if imdas is not None and imdas != self.archive_transport_context(self.xml(state)):
            raise HTTPException(409, 'IMDAS_TRANSPORT_CONTEXT_CHANGED')
        wire_tin = imdas['header_tin'] if imdas is not None else tin
        q = lambda name: '{%s}%s' % (test_login.NS, name)
        def call(action, node):
            if action not in {'GetMessageList', 'GetMessage'}:
                raise HTTPException(409, 'BAP_ONE_XML_READ_ONLY')
            from app.domain.bap.automatic_response_read import authorize_step
            authorize_step(self, action)
            self.checkpoint('before_response_list' if action == 'GetMessageList' else 'before_response_get', {})
            observed = False
            def http_result(status):
                nonlocal observed
                self.checkpoint('read_http_result', {'http_status':status, 'state':action})
                observed = True
            status, envelope = test_login._one_xml_call(action, node, _http_observer=http_result)
            # Synthetic adapters may supply an already parsed response. The
            # real transport invokes this before any XML parsing.
            if not observed:
                http_result(status)
            parsed = parse_one_xml_soap(envelope, action)
            self.checkpoint('response_list_result' if action == 'GetMessageList' else 'response_get_result', {'http_status': status, 'result_code': parsed.get('result_code')})
            if status != 200 or parsed.get('result_code') != '1':
                raise test_login.LoginError('READ_REJECTED')
            return parsed['response_element']
        def request(action):
            n = test_login.element(action)
            n.append(test_login.element('Header', {'ticket': ticket, 'tin': wire_tin, 'typeOfIdentifier': 'EORI'}))
            return n
        try:
            binding = state['binding']
            listing = request('GetMessageList')
            criteria = {'includeRelated': 'true'}
            if state.get('doc_id'):
                criteria['docID'] = state['doc_id']
            else:
                criteria.update(messageReference=binding['message_identification'], localReference=binding['lrn'])
            ET.SubElement(listing, q('SearchCriteria'), criteria)
            response = call('GetMessageList', listing)
            matches = []
            for meta in response.findall(q('MetaData')):
                other = one_xml_metadata_refs(meta)
                rid = _one_xml_text(meta, q('DocID'))
                if state.get('doc_id'):
                    match = other.get('responseTo') == state['doc_id'] and rid != state['doc_id']
                else:
                    match = _one_xml_text(meta, q('Name')) == 'IE515' and other.get('messageReference') == binding['message_identification'] and other.get('localReference') == binding['lrn']
                if match and rid:
                    matches.append(rid)
            if len(matches) != 1:
                return {'state': 'AWAITING_RESPONSE' if not matches else 'AMBIGUOUS_RESPONSE_NO_GUESS'}
            get = request('GetMessage')
            ET.SubElement(get, q('Message'), {'docID': matches[0]})
            fetched = call('GetMessage', get)
            nodes = fetched.findall(q('Message'))
            metas = nodes[0].findall(q('MetaData')) if len(nodes) == 1 else []
            if len(metas) != 1 or _one_xml_text(metas[0], q('DocID'), True) != matches[0]:
                return {'state': 'RESPONSE_DOCID_MISMATCH'}
            if state.get('doc_id') and one_xml_metadata_refs(metas[0]).get('responseTo') != state['doc_id']:
                return {'state': 'RESPONSE_DOCID_MISMATCH'}
            data = decode_one_xml_content(_one_xml_text(nodes[0], q('Content'), True))
            if not state.get('doc_id'):
                if digest(data) != binding['xml_sha256']:
                    return {'state': 'RESPONSE_DOCID_MISMATCH'}
                # Exact outgoing bytes prove the repository receipt. No second
                # GetMessage is hidden in this read; next read is explicit.
                bap, row, current = self.locked()
                if current.get('doc_id') not in (None, matches[0]):
                    return {'state': 'RESPONSE_DOCID_MISMATCH'}
                if row.status in {'failed', 'rejected', 'accepted'}:
                    # Reconciliation is evidence, never permission to reopen
                    # a terminal transport/business decision automatically.
                    return {'state': 'AMBIGUOUS_RESPONSE_NO_GUESS'}
                current['doc_id'] = matches[0]
                if row.status not in {'failed', 'rejected', 'accepted'}:
                    current.update(phase='AWAITING_RESPONSE', delivery='REPOSITORY_ACKNOWLEDGED')
                if row.status == 'sending':
                    self.transition(row, 'submitted')
                    self.transition(row, 'awaiting_response')
                self.put(row, current)
                self.commit('read_reconciled_docid', {'doc_id': matches[0]})
                return {'state': 'AWAITING_RESPONSE'}
            parsed = parse_one_xml_diagnostic(data, binding['message_identification'])
            if not parsed['matched']:
                root = _one_xml_tree(data)
                kind = root.tag.rsplit('}', 1)[-1]
                if len(kind) > 64 or not all(ch.isascii() and (ch.isalnum() or ch == '_') for ch in kind):
                    kind = 'UNCLASSIFIED'
                self.checkpoint('correlated_unclassified', {'response_doc_id':matches[0], 'kind':kind}, data)
                return {'state':'OTHER_CORRELATED_CONTENT_NOT_CLASSIFIED', 'response_doc_id':matches[0],
                        'message_type':kind, 'error':'RESPONSE_TYPE_NOT_SUPPORTED'}
            self.checkpoint('document_diagnostic', {'response_doc_id': matches[0]}, data)
            return {'state':'DOCUMENT_REJECTED', 'response_doc_id':matches[0], 'message_type':parsed['kind']}
        except RecordingFailure:
            return {'state': 'POST_SEND_AUDIT_FAILURE'}
        except HTTPException as exc:
            from app.domain.bap.automatic_response_read import ReadStopped
            if isinstance(exc, ReadStopped):
                return {'state':'READ_CANCELLED', 'error':exc.detail}
            self.abort_before_commit()
            if exc.status_code == 409 and exc.detail == 'BAP_ONE_XML_RESPONSE_CONTENT_CONFLICT':
                # Rejected INSERT rolled back; earlier HTTP facts are durable.
                # Close only this proven collision and retain original bytes.
                bap, _, _ = self.locked_for_read_completion()
                c = (bap.generation_meta_json or {}).get('test_login_challenge') or {}
                if c.get('automatic') and c.get('id') == self.challenge_id:
                    from app.domain.bap.automatic_response_read import helper_failure, actor
                    helper_failure(self.db, bap, actor(self.db, self.uid), 'READ_CONFLICT')
            raise
        except (ValueError, test_login.ET.ParseError, test_login.ResponseFormatError):
            return {'state': 'RESPONSE_CONTENT_UNLINKED_OR_INVALID'}
        except test_login.LoginError:
            return {'state': 'RESPONSE_READ_FAILED_NO_RESEND'}
        except Exception:
            self.recording = 'FAILED'
            self.abort_before_commit()
            return {'state': 'POST_SEND_AUDIT_FAILURE'}

    def public_result(self, internal):
        state = deepcopy(self.memory)
        if self.recording == 'COMMITTED':
            try:
                _, _, state = self.locked_for_read_completion() if self.purpose == 'record_read' else self.locked()
            except Exception:
                self.recording = 'COMMIT_UNKNOWN'
        label = internal.get('state', 'POST_SEND_AUDIT_FAILURE')
        translate = {'POST_SEND_AUDIT_FAILURE': 'RECORDING_FAILED', 'TRANSPORT_OR_GATEWAY_REJECTED': 'GATEWAY_REJECTED',
                     'AMBIGUOUS_RESPONSE_NO_GUESS': 'CONFLICT_REVIEW_REQUIRED', 'RESPONSE_DOCID_MISMATCH': 'CONFLICT_REVIEW_REQUIRED',
                     'REPOSITORY_ID_MISSING_NO_RESEND': 'ACK_WITHOUT_DOCID_REVIEW_REQUIRED'}
        if label == 'DOCUMENT_REJECTED':
            label = state.get('phase', 'UNLINKED_OR_UNCLASSIFIED_RESPONSE')
        elif label.startswith('RESPONSE_') and ('FAILED' in label):
            label = 'READ_FAILED'
        elif 'UNLINKED' in label or 'NOT_CLASSIFIED' in label:
            label = 'UNLINKED_OR_UNCLASSIFIED_RESPONSE'
        label = translate.get(label, label)
        allowed = {'AWAITING_RESPONSE', 'UNKNOWN_DELIVERY', 'GATEWAY_REJECTED',
                   'AUTHENTICATION_FAILED_BEFORE_SUBMIT',
                   'DOCUMENT_TECHNICAL_REJECTION', 'DOCUMENT_BUSINESS_REJECTION',
                   'UNLINKED_OR_UNCLASSIFIED_RESPONSE', 'READ_FAILED', 'RECORDING_FAILED',
                   'COMMIT_UNKNOWN', 'ACK_WITHOUT_DOCID_REVIEW_REQUIRED', 'CONFLICT_REVIEW_REQUIRED'}
        if label not in allowed:
            label = 'UNLINKED_OR_UNCLASSIFIED_RESPONSE'
        if self.recording != 'COMMITTED':
            label = 'COMMIT_UNKNOWN' if self.recording == 'COMMIT_UNKNOWN' else 'RECORDING_FAILED'
        source = state.get('binding',{}).get('source_binding',{})
        result = {'submission_id': self.sid, 'transport_submission_id': self.sid,
                  'record_submission_id': state.get('binding',{}).get('record_submission_id'),
                  **{k:source.get(k) for k in ('record_id','dataset_id','dataset_version')},
                  'attempt_ref': state.get('attempt_ref'),
                  'binding_sha256': self.purpose_hash, 'submission_binding_sha256': state.get('binding_sha256'),
                  'purpose': self.purpose, 'state': label, 'delivery': state.get('delivery', 'UNKNOWN' if self.may_have_sent else 'NOT_SENT'),
                  'recording': self.recording, 'document_outcome': state.get('document_outcome', 'PENDING'),
                  'doc_id': state.get('doc_id') or internal.get('doc_id') or self.observed.get('doc_id'),
                  'response_doc_id': state.get('response_doc_id'),
                  'xml_sha256': state.get('binding', {}).get('xml_sha256'), 'retryable': False}
        artifact = state.get('binding', {}).get('archive_artifact')
        if artifact is not None:
            result.update(xml_source='saved_version_artifact', download_filename=artifact['download_filename'], artifact_id=artifact['artifact_id'])
        if state.get('latest_read'):
            result['latest_read'] = state['latest_read']
        if state.get('diagnostic'):
            result['document_diagnostic'] = state['diagnostic']
        if state.get('gateway_information'):
            result['gateway_information'] = state['gateway_information']
        if (self.observed.get('result_code') == '1' and self.observed.get('doc_id')
                and 200 <= self.observed.get('http_status', 0) < 300
                and result['delivery'] in {'NOT_SENT', 'UNKNOWN'}):
            result['delivery'] = 'REPOSITORY_ACKNOWLEDGED'
        return result


def payload_path(relative):
    from pathlib import Path
    if not relative:
        raise HTTPException(409, 'BAP_ONE_XML_SNAPSHOT_MISSING')
    p = Path(relative)
    return p if p.is_absolute() else messages._backend_root() / p
