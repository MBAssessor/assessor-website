"""Validated saved review readback. No preparation context, file I/O or mutations."""
from copy import deepcopy
from app.domain.document_register import reviews


def saved_registry_snapshot(draft, client_id, documents):
    # Caller must authorize the actual draft/Order/document owner graph first.
    if (draft.status != 'confirmed' or type(draft.id) is not int or draft.id <= 0
            or type(draft.order_id) is not int or draft.order_id <= 0
            or type(client_id) is not int or client_id <= 0
            or type(draft.extracted_data) is not dict
            or type(draft.extracted_data.get('client_id')) is not int
            or draft.extracted_data['client_id'] != client_id):
        raise ValueError('saved_registry_context_invalid')
    ledger = reviews._ledger(draft, client_id)
    physical = {doc.id: doc for doc in documents}
    if (len(physical) != len(documents)
            or any(type(doc.id) is not int or doc.id <= 0 or doc.draft_id != draft.id for doc in documents)):
        raise ValueError('saved_registry_source_ambiguous')
    review = next((e for e in reversed(ledger['entries']) if e['operation'] == 'review'), None)
    applied = next((e for e in reversed(ledger['entries']) if e['operation'] == 'apply'), None)
    rows = deepcopy(review['request']['documents']) if review else []
    if any(row['document_id'] not in physical for row in rows):
        raise ValueError('saved_registry_source_missing')
    saved_apply = None
    if applied:
        original_review = next((e for e in reversed(ledger['entries'])
            if e['operation'] == 'review' and e['revision'] < applied['revision']), None)
        if original_review is None:
            raise ValueError('saved_registry_apply_review_missing')
        selected = {row['logical_id']: row for row in original_review['request']['documents']}
        ids = applied['request']['logical_ids']
        if (len(set(ids)) != len(ids) or any(key not in selected or not selected[key]['confirmed'] for key in ids)
                or original_review['request']['expected_source_fingerprint'] != applied['request']['expected_source_fingerprint']):
            raise ValueError('saved_registry_apply_selection_invalid')
        confirmation = applied['request'].get('invoice_confirmation')
        if confirmation is not None:
            row = selected.get(confirmation['logical_id'])
            doc = physical.get(confirmation['document_id'])
            if (row is None or row['logical_id'] not in ids or doc is None
                    or row['document_kind'] not in {'invoice', 'proforma_invoice'}
                    or (row['document_id'], row['page_start'], row['page_end']) !=
                       (confirmation['document_id'], confirmation['page_start'], confirmation['page_end'])
                    or doc.sha256 != confirmation['source_sha256']):
                raise ValueError('saved_registry_invoice_source_invalid')
        saved_apply = {'revision': applied['revision'], 'review_revision': original_review['revision'],
            'actor_id': applied['actor_id'], 'recorded_at': applied['recorded_at'],
            'receipt_sha256': applied['receipt_sha256'],
            'source_fingerprint': applied['request']['expected_source_fingerprint'],
            'logical_ids': deepcopy(ids), 'invoice_confirmation': deepcopy(confirmation)}
    return {'contract_version': 1, 'scope': 'saved_document_register',
        'draft_id': draft.id, 'order_id': draft.order_id, 'client_id': client_id,
        'read_only': True, 'source_current': None, 'can_edit': False, 'can_apply': False,
        'ready_for_submission': False, 'revision': ledger['revision'],
        'review_revision': review['revision'] if review else None, 'documents': rows,
        'applied': saved_apply,
        'history': [{key: e[key] for key in ('revision', 'operation', 'actor_id', 'recorded_at', 'receipt_sha256')}
                    for e in ledger['entries']]}
