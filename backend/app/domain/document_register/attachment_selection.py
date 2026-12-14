"""Read-only suggestions from an existing staff plan, never customs obligations."""
from copy import deepcopy
from datetime import datetime
from time import monotonic

from pydantic import ValidationError
from app.domain.declarations import attachment_packager as packages
from app.domain.document_register import preview, reviews
from app.domain.document_register.attachment_code_proposals import propose_code, supporting_document_date_policy

_TYPES = {'CMR': 'cmr', 'INV': 'invoice', 'INVOICE': 'invoice',
    'PACKING': 'packing_list', 'PACKING_LIST': 'packing_list',
    'QUALITY_CERTIFICATE': 'quality_certificate', 'ORIGIN_CERTIFICATE': 'origin_certificate',
    'VETERINARY_CERTIFICATE': 'veterinary_certificate'}


def _policy(db, draft, docs, client_id):
    policy = {'basis': 'unknown', 'version': 1, 'plan_fingerprint': None,
        'current': False, 'reason': 'attachment_plan_missing', 'official_rules_verified': False}
    try:
        stored, plan = packages._plan(draft, docs)
        body = {'source_fingerprint': stored['source_fingerprint'], 'selection': plan.model_dump(mode='json')}
        actor_id = stored.get('saved_by')
        actor = db.get(packages.User, actor_id) if type(actor_id) is int and actor_id > 0 else None
        if (stored.get('fingerprint') != packages._digest(body) or not actor or actor.client_id != client_id
                or not actor.role or actor.role.name not in {'admin', 'manager'}
                or datetime.fromisoformat(stored['saved_at']).tzinfo is None):
            raise ValueError('attachment_plan_provenance_invalid')
        available = {doc.id for doc in docs}
        selected = {file.document_id for ref in plan.references for file in ref.files}
        excluded = {item.document_id for item in plan.excluded}
        if (selected & excluded or selected | excluded != available
                or len(excluded) != len(plan.excluded)):
            raise ValueError('attachment_plan_scope_invalid')
        policy.update(basis='existing_staff_attachment_plan', plan_fingerprint=stored['fingerprint'],
            current=True, reason='staff_plan_only_not_customs_approval')
        return policy, plan
    except packages.DeclarationAttachmentConflictError as exc:
        policy['reason'] = 'attachment_plan_stale' if str(exc) == 'attachment_plan_stale' else 'attachment_plan_missing'
    except (packages.DeclarationAttachmentValidationError, ValidationError, ValueError, TypeError, KeyError, OverflowError):
        policy['reason'] = 'attachment_plan_invalid'
    return policy, None


def inspect_selection(draft_id, actor_id):
    deadline = monotonic() + 15
    with preview.readonly_session(draft_id, actor_id) as db:
        draft, docs, client_id = packages._context(db, draft_id, actor_id, lock=False)
        source = preview.inspect_register_in_session(db, draft_id=draft_id, actor_user_id=actor_id, lock_context=False)
        registry = reviews._response(draft, reviews._ledger(draft, client_id), source)
        policy, plan = _policy(db, draft, docs, client_id)
        available = {file['document_id'] for file in source['files'] if file['state'] == 'available'}
        counts, coverage, documents = {}, [], []
        for doc in docs:
            count = None
            if (doc.id in available and type(doc.filename) is str and doc.filename.lower().endswith('.pdf')
                    and monotonic() < deadline):
                try:
                    _, job = preview._source(db, draft, doc, client_id)
                    count = packages._page_count(packages.verified_bytes(job))
                except (ValueError, OSError, packages.DeclarationAttachmentValidationError,
                        packages.DeclarationAttachmentConflictError):
                    pass
            counts[doc.id] = count
        for row in registry['documents']:
            pages = list(range(row['page_start'], row['page_end'] + 1))
            item = {key: deepcopy(row[key]) for key in ('logical_id', 'document_id', 'document_kind', 'document_number', 'issue_date')}
            item['code_proposal'] = propose_code(row['document_kind'],current=registry['source_current'],confirmed=row['confirmed'],purpose=row.get('purpose'))
            item['document_date'] = row.get('document_date')
            item['document_date_role'] = row.get('document_date_role')
            item['date_policy'] = supporting_document_date_policy()
            item.update(pages=pages, proposed='unknown', reason='document_not_confirmed', references=[], requires_review=True,
                rule='existing_staff_plan_exact_document_match', plan_fingerprint=policy['plan_fingerprint'],
                registry_revision=registry['revision'], source_fingerprint=source['source_fingerprint'])
            if row['confirmed']:
                if not registry['source_current'] or row['document_id'] not in available:
                    item['reason'] = 'registry_or_source_stale'
                elif not policy['current']:
                    item['reason'] = policy['reason']
                elif counts.get(row['document_id']) is None or row['page_end'] > counts[row['document_id']]:
                    item['reason'] = 'original_page_coverage_unknown'
                else:
                    exclusion = next((entry for entry in plan.excluded if entry.document_id == row['document_id']), None)
                    references = [(reference, binding) for reference in plan.references for binding in reference.files
                        if binding.document_id == row['document_id']]
                    item['references'] = [reference.model_dump(mode='json') for reference, _ in references]
                    if exclusion:
                        item.update(proposed='excluded', reason=exclusion.reason)
                    else:
                        exact, ambiguous = [], False
                        for reference, binding in references:
                            bound = binding.pages or list(range(1, counts[row['document_id']] + 1))
                            if set(bound) & set(pages):
                                matches = (bound == pages and reference.number == row['document_number']
                                    and (reference.date.isoformat() if reference.date else None) == row['issue_date']
                                    and _TYPES.get(reference.logical_type.upper()) == row['document_kind'])
                                if matches:
                                    exact.append(reference)
                                else:
                                    ambiguous = True
                        if len(exact) == 1 and not ambiguous:
                            item.update(proposed='selected', reason='exact_existing_staff_plan_reference')
                            reference_index = next(i for i,r in enumerate(plan.references) if r is exact[0])
                            item['submission_number'] = packages.submission_references(plan)[reference_index].number
                            item['code_proposal'] = {**item['code_proposal'], 'code':exact[0].code,
                                'candidate_code':None, 'state':'operator_selected',
                                'authority':'current_staff_attachment_plan',
                                'plan_fingerprint':policy['plan_fingerprint'],
                                'reason':'selected_in_current_staff_plan'}
                        else:
                            item['reason'] = 'plan_reference_ambiguous_or_partial' if ambiguous or len(exact) > 1 else 'segment_not_referenced'
            documents.append(item)
        for doc in docs:
            count = counts[doc.id]
            page_states = []
            for number in range(1, (count or 0) + 1):
                matching = [item for item in documents if item['document_id'] == doc.id and number in item['pages']]
                statuses = {item['proposed'] for item in matching}
                status = next(iter(statuses)) if len(statuses) == 1 and len(matching) == 1 else 'unknown'
                page_states.append({'page': number, 'proposed': status,
                    'logical_ids': [item['logical_id'] for item in matching],
                    'reason': matching[0]['reason'] if len(matching) == 1 else 'unassigned_or_overlapping_original_page'})
            coverage.append({'document_id': doc.id, 'page_count': count, 'pages': page_states,
                'complete': count is not None and all(page['proposed'] != 'unknown' for page in page_states),
                'reason': None if count is not None else 'original_page_coverage_unknown'})
        # Page inspection can take seconds. Expire cached ORM state and prove
        # that the observations used by proposals are still current at return.
        db.expire_all()
        fresh_draft, fresh_docs, fresh_client_id = packages._context(db, draft_id, actor_id, lock=False)
        final_source = preview.inspect_register_in_session(db, draft_id=draft_id, actor_user_id=actor_id, lock_context=False)
        final_registry = reviews._response(fresh_draft, reviews._ledger(fresh_draft, fresh_client_id), final_source)
        final_policy, _ = _policy(db, fresh_draft, fresh_docs, fresh_client_id)
        if (final_source['source_fingerprint'] != source['source_fingerprint']
                or final_registry['revision'] != registry['revision']
                or final_registry['source_current'] != registry['source_current']
                or final_policy != policy):
            raise packages.DeclarationAttachmentConflictError('document_register_source_changed')
        return {'contract_version': 1, 'draft_id': draft.id, 'registry_revision': registry['revision'],
            'source_fingerprint': source['source_fingerprint'], 'source_current': registry['source_current'],
            'policy': policy, 'documents': documents, 'coverage': coverage,
            'requires_review': True, 'can_build': False, 'ready_for_submission': False}
