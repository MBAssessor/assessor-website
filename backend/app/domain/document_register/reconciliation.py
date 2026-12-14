"""Current, source-authenticated proposals spanning invoice/packing/transport.

Read-only adapter. Importing a proposal into an unsaved editor does not confirm
it; existing goods save/revision/audit and shipment Apply remain the writers.
"""
from copy import deepcopy
from uuid import UUID, uuid5

from app.domain.declarations import attachment_packager as packages
from app.domain.document_register import goods, preview, reviews, document_links
from app.domain.document_register.cross_document import reconcile_documents
from app.domain.document_register.document_observations import extract_observations


NAMESPACE = UUID('36e72d73-fb03-445d-bbab-4e6048d30590')
IMPORT_FIELDS = ('description', 'quantity', 'unit', 'line_amount',
                 'currency', 'origin', 'hs_code', 'net_weight', 'gross_weight')


def _export_context(db, draft, client_id):
    # An unaudited OCR/checklist scenario or a trader's country is not EX proof.
    from app.domain.preparation import saved_forms
    links = saved_forms._ledger(draft)['items']
    for pointer in reversed(links):
        with db.begin_nested():
            if saved_forms._verified_row(db, pointer, draft.id, client_id) is not None:
                return 'verified_export'
    return 'unconfirmed'


def _origin_question_preview(db, draft, client_id, result, registry, goods_state, binding):
    from app.domain.document_register.origin_questions import prepare_origin_questions
    from app.domain.document_register import reconciliation_answers as answers
    questions = prepare_origin_questions(result, registry['documents'],
                                         export_context=_export_context(db, draft, client_id))
    # Existing validated answer receipts settle only their exact current item.
    # Reading/generating a question must never create or close a ledger entry.
    ledger = answers._load(draft, client_id)
    from app.domain.document_register import reconciliation_jobs as jobs
    automation = jobs._load(draft, client_id)
    snapshot_id = automation['snapshots'][-1]['snapshot_id'] if automation['snapshots'] else None
    history = goods_state.get('history', [])
    goods_receipt = history[-1]['receipt_sha256'] if history else None
    lines = {line['line_id']: line for line in goods_state['lines']}
    settled = set()
    for entry in ledger['entries']:
        request, context = entry['request'], entry['binding']
        line = lines.get(request['line_id'])
        if (request['action'] == 'answer' and 'origin' in request['fields'] and line
                and snapshot_id is not None and context['automation_snapshot_id'] == snapshot_id
                and goods_receipt is not None and context['goods_receipt_sha256'] == goods_receipt
                and all(context[key] == binding[key] for key in binding)
                and context['proposal_fingerprint'] == result['proposal_fingerprint']
                and context['line_sha256'] == answers._hash(line)
                and line.get('origin') not in (None, '')):
            settled.add((request['task_id'], entry['task']['subject_id']))
    questions['questions'] = [question for question in questions['questions']
        # A current country answer settles the missing-origin question only.
        # It cannot establish a different certificate's relation/date validity.
        if question.get('question_kind') == 'origin_document_review'
        or (question['task_id'], question['invoice_line_id']) not in settled]
    questions['answer_ledger_sha256'] = answers._hash(ledger)
    questions['automation_snapshot_id'] = snapshot_id
    return questions


def _fail():
    raise packages.DeclarationAttachmentConflictError('document_register_reconciliation_changed')


def _suggestions(result, state, registry):
    """A conservative unsaved editor import; no missing mandatory value invented."""
    lines = []
    for candidate in result['goods']:
        fields = candidate['fields']
        values = {key: field['value'] for key, field in fields.items()
                  if field['state'] == 'proposed' and field['value'] is not None}
        if any(values.get(key) is None for key in ('description', 'line_amount', 'currency')):
            continue
        identity = str(uuid5(NAMESPACE, candidate['invoice_line_id']))
        existing = next((line for line in state['lines'] if line['line_id'] == identity), None)
        if existing and existing.get('manual_reason'):
            # A previous staff reason is not permission for new source values.
            # Preserve the entire manual row; proposals remain in reconciliation.
            lines.append(deepcopy(existing))
            continue
        row = deepcopy(existing) if existing else {
            'line_id': identity, 'logical_document_id': candidate['logical_document_id'],
            'description': '', 'quantity': None, 'unit': None, 'unit_price': None,
            'line_amount': '', 'currency': '', 'origin': None, 'hs_code': None,
            'net_weight': None, 'mass_unit': None, 'conditions': None,
            'field_provenance': {}, 'manual_reason': None}
        added = False
        for key in IMPORT_FIELDS:
            if values.get(key) is None or row.get(key) not in (None, ''):
                continue
            if key in {'net_weight', 'gross_weight'} and values.get('mass_unit') != 'kg':
                continue
            row[key] = values[key]
            added = True
            observations = fields[key]['observations']
            if observations:
                evidence = observations[0]['evidence']
                row['field_provenance'][key] = {name: evidence[name] for name in
                    ('document_id', 'page', 'start', 'end', 'raw_value')}
        if added:
            row['manual_reason'] = None
        if row.get('net_weight') is not None or row.get('gross_weight') is not None:
            row['mass_unit'] = 'kg'
        # The existing save requires a staff reason for normalised/cross-file
        # values. No program-supplied text may impersonate that decision.
        try:
            goods.GoodsLine.model_validate(row)
        except ValueError:
            continue
        lines.append(row)
    totals = []
    by_document = {doc['logical_document_id']: doc for doc in result['original_documents']}
    for doc in by_document.values():
        if doc['document_kind'] != 'invoice':
            continue
        fields = doc.get('fields', {})
        if not all(fields.get(key, {}).get('value') is not None for key in ('total_amount', 'currency')):
            continue
        raw = fields['total_amount']['evidence']
        totals.append({'logical_document_id': doc['logical_document_id'],
            'currency': fields['currency']['value'], 'goods_total': fields['total_amount']['value'],
            'field_provenance': {key: raw[key] for key in ('document_id', 'page', 'start', 'end', 'raw_value')},
            'manual_reason': None})
    return lines, totals


def inspect_reconciliation(draft_id, actor_id, *, layouts=None):
    with preview.readonly_session(draft_id, actor_id) as db:
        return inspect_reconciliation_in_session(db, draft_id, actor_id, layouts=layouts, lock_context=False)


def inspect_reconciliation_in_session(db, draft_id, actor_id, *, layouts=None, lock_context=True):
    """Read within the caller transaction; never commits or opens another session."""
    draft, docs, client_id = packages._context(db, draft_id, actor_id, lock=lock_context)
    source = preview.inspect_register_in_session(db, draft_id=draft_id, actor_user_id=actor_id, lock_context=lock_context)
    ledger = reviews._ledger(draft, client_id)
    registry = reviews._response(draft, ledger, source)
    link_ledger = document_links._load(draft, client_id)
    operator_links = document_links.trusted_links(draft, client_id, source, ledger, registry)
    goods_ledger = goods._ledger(draft, client_id)
    state = goods._response(draft, goods_ledger, registry, source)
    binding = {'source_fingerprint': source['source_fingerprint'],
               'registry_revision': registry['revision'], 'goods_revision': state['revision']}
    # Durable review-only geometry survives API/worker restarts. This helper
    # rechecks source/review bindings; it never calls this reconciliation or
    # changes originals, approved fields or the source fingerprint.
    from app.domain.document_register.reconciliation_jobs import load_current_layouts
    durable_layouts = load_current_layouts(db, draft, docs, client_id)
    documents, rows, warnings, packing_reviews, invoice_total_reviews = [], [], [], [], []
    cmr_shipment_fields = []
    available = {file['document_id'] for file in source['files'] if file['state'] == 'available'}
    for document in registry['documents']:
        if document['confirmed'] and document['document_id'] not in available:
            warnings.append({'code': 'confirmed_document_source_unavailable',
                             'logical_document_id': document['logical_id']})
    if registry['source_current']:
        for document in registry['documents']:
            if not document['confirmed'] or document['document_id'] not in available:
                continue
            doc = next(item for item in docs if item.id == document['document_id'])
            review, job = preview._source(db, draft, doc, client_id)
            core = {'logical_document_id': document['logical_id'],
                'document_kind': document['document_kind'], 'document_id': doc.id,
                'source_sha256': doc.sha256, 'page_start': document['page_start'],
                'page_end': document['page_end']}
            from app.domain.document_register.reconciliation_layout import cached_layout, select_layout
            layout = select_layout(review, doc.sha256, (layouts or {}).get(doc.id),
                (job.extraction or {}).get('layout_v1'), durable_layouts.get(doc.id),
                cached_layout(doc.sha256, review['text']))
            observation = extract_observations(review, core, layout=layout)
            if layout is not None and core['document_kind']=='cmr':
                from app.domain.document_register.cmr_shipment_layout import extract,invoice_number
                cmr_fields=extract(review,core,layout)
                reference=cmr_fields['invoice_reference']
                cmr_fields['invoice_matches']=[{'logical_document_id':r['logical_id'],
                    'document_number':r['document_number']} for r in registry['documents']
                    if reference and r['confirmed'] and r['document_kind']=='invoice'
                    and invoice_number(r.get('document_number')) is not None
                    and invoice_number(r['document_number'])==invoice_number(reference['value'])]
                cmr_shipment_fields.append(cmr_fields)
            if layout is not None and not observation['lines']:
                from app.domain.document_register.layout_tables import extract_layout_observations
                try:
                    if core['document_kind'] == 'invoice':
                        from app.domain.document_register.invoice_layout import extract_invoice_layout_observations
                        geometric = extract_invoice_layout_observations(review, observation['document'], layout)
                    else:
                        geometric = extract_layout_observations(review, core, layout)
                    observation['lines'] = geometric['lines']
                    # Preserve independent text observations, including unknown
                    # or conflicting totals; geometry never silently replaces them.
                    for field, value in geometric['document'].get('fields', {}).items():
                        observation['document'].setdefault('fields', {}).setdefault(field, value)
                    observation['warnings'].extend(geometric['warnings'])
                except ValueError:
                    observation['warnings'].append({'code': 'layout_source_binding_invalid',
                                                    'logical_document_id': core['logical_document_id']})
            if layout is not None and core['document_kind'] == 'invoice':
                from app.domain.document_register.invoice_total_layout import extract_invoice_totals
                try:
                    total_review = extract_invoice_totals(review, observation['document'], layout,
                                                          invoice_lines=observation['lines'])
                    total_review['logical_document_id'] = core['logical_document_id']
                    total_review['existing_fields'] = {key: deepcopy(value) for key, value in
                        observation['document'].get('fields', {}).items() if key in {'total_amount', 'currency'}}
                    invoice_total_reviews.append(total_review)
                    if total_review['blocked']:
                        observation['document'].setdefault('fields', {}).pop('total_amount', None)
                    else:
                        for key, value in total_review['fields'].items():
                            observation['document'].setdefault('fields', {}).setdefault(key, deepcopy(value))
                    observation['warnings'].extend(item for item in total_review['warnings']
                                                   if item not in observation['warnings'])
                except ValueError:
                    warnings.append({'code': 'invoice_total_layout_unavailable',
                                     'logical_document_id': core['logical_document_id']})
            if layout is not None and core['document_kind'] == 'packing_list':
                from app.domain.document_register.packing_analysis import analyze_packing
                try:
                    packing_reviews.append(analyze_packing(review, core, layout))
                except ValueError:
                    warnings.append({'code': 'packing_layout_review_unavailable',
                                     'logical_document_id': core['logical_document_id']})
            documents.append(observation['document'])
            rows.extend(observation['lines'])
            warnings.extend(observation['warnings'])
    result = reconcile_documents(scope_id=f'draft:{draft_id}',
        source_fingerprint=source['source_fingerprint'], documents=documents, lines=rows,
        operator_links=operator_links)
    if state['source_current'] and goods_ledger['entries']:
        from app.domain.document_register.packing_allocation import validate_allocations, project_assignments
        decisions = validate_allocations(db, draft, docs, client_id, actor_id, source,
            goods_ledger['entries'][-1]['request'], goods_ledger, lock_sources=lock_context)
        project_assignments(result, state, goods_ledger, packing_reviews, decisions)
    suggested, totals = _suggestions(result, state, registry)
    # Do not re-import an invoice's complete OCR row set beside an existing
    # manually entered set: matching them needs explicit item references.
    existing_invoices = {row['logical_document_id'] for row in state['lines']}
    known = {row['line_id'] for row in state['lines']}
    suppressed = [row['line_id'] for row in suggested
                  if row['logical_document_id'] in existing_invoices and row['line_id'] not in known]
    suggested = [row for row in suggested if row['line_id'] not in suppressed]
    if suppressed:
        warnings.append({'code': 'existing_invoice_rows_require_explicit_match', 'line_ids': suppressed})
    if state['source_current'] and goods_ledger['entries']:
        goods._report(db, draft, docs, client_id, source, goods_ledger['entries'][-1]['request'], lock_sources=lock_context)
    response = {'contract_version': 1, 'scope': 'document_register_reconciliation',
        'draft_id': draft_id, **binding, 'source_current': registry['source_current'],
        'reconciliation': result, 'warnings': warnings, 'packing_reviews': packing_reviews,
        'invoice_total_reviews': invoice_total_reviews,
        'cmr_shipment_fields': cmr_shipment_fields,
        'packing_links': {'revision': link_ledger['revision'],
            'source_fingerprint': source['source_fingerprint'], 'registry_revision': registry['revision'],
            'links': deepcopy(operator_links)},
        'registry_documents': [{'logical_document_id': row['logical_id'],
            'document_kind': row['document_kind'], 'document_id': row['document_id'],
            'page_start': row['page_start'], 'page_end': row['page_end'],
            'confirmed': row['confirmed']} for row in registry['documents']],
        'saved_goods': state, 'suggested_lines': suggested, 'invoice_totals': totals,
        'requires_review': True, 'can_apply': False, 'can_send': False,
        'ready_for_submission': False, 'changed': False,
        'fallback': {'max_additional_passes': 2, 'automatic_reprocessing_enabled':
                     bool((draft.extracted_data or {}).get('_document_reconciliation_jobs_v1', {}).get('enabled'))
                     and packages.settings.D2_DOCUMENT_JOBS_ENABLED is True,
                     'clarification_auto_send': False}}
    response['export_origin_questions'] = _origin_question_preview(
        db, draft, client_id, result, registry, state, binding) if registry['source_current'] else None
    db.expire_all()
    fresh_draft, _, fresh_client = packages._context(db, draft_id, actor_id, lock=lock_context)
    fresh_source = preview.inspect_register_in_session(db, draft_id=draft_id, actor_user_id=actor_id, lock_context=lock_context)
    from app.domain.document_register import reconciliation_answers as answers
    from app.domain.document_register import reconciliation_jobs as jobs
    question_preview = response['export_origin_questions']
    fresh_automation = jobs._load(fresh_draft, fresh_client) if question_preview is not None else None
    fresh_snapshot = fresh_automation['snapshots'][-1]['snapshot_id'] if fresh_automation and fresh_automation['snapshots'] else None
    if (fresh_client != client_id or fresh_source['source_fingerprint'] != binding['source_fingerprint']
            or reviews._ledger(fresh_draft, client_id) != ledger
            or document_links._load(fresh_draft, client_id) != link_ledger
            or goods._ledger(fresh_draft, client_id) != goods_ledger
            or question_preview is not None and (
                answers._hash(answers._load(fresh_draft, fresh_client)) != question_preview['answer_ledger_sha256']
                or fresh_snapshot != question_preview['automation_snapshot_id']
                or _export_context(db, fresh_draft, fresh_client) != question_preview['export_context'])):
        _fail()
    return response
