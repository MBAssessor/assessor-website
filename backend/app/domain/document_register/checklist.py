"""Informational document presence from verified current human page decisions.

Never changes PDF classifications, summaries, approvals, or submission gates.
"""
from app.domain.documents.doc_codes import DocCode
from app.domain.drafts.checklist import compute_checklist, parse_scenario
from app.domain.document_register import preview, reviews

KIND_CODES = {
    'invoice': DocCode.INV, 'proforma_invoice': DocCode.PROFORMA,
    'packing_list': DocCode.PACKING, 'cmr': DocCode.CMR, 'awb': DocCode.AWB,
    'veterinary_certificate': DocCode.VETERINARY_CERT,
}


def from_registry(registry, source, scenario):
    current = registry['source_current'] is True
    available = {f['document_id'] for f in source['files'] if f['state'] == 'available'}
    documents = [row for row in registry['documents']
                 if current and row['confirmed'] is True and row['document_id'] in available]
    codes = {KIND_CODES[row['document_kind']] for row in documents if row['document_kind'] in KIND_CODES}
    return {**compute_checklist(codes, parse_scenario(scenario)),
            'basis': 'reviewed_logical_documents',
            'state': 'current' if current else 'review_required',
            'revision': registry['revision'],
            'documents': [{'document_id': row['document_id'], 'logical_id': row['logical_id'],
                           'document_kind': row['document_kind'], 'document_number': row['document_number'],
                           'page_start': row['page_start'], 'page_end': row['page_end']}
                          for row in documents],
            'ready_for_submission': False}


def inspect_checklist(db, draft, actor_id, legacy):
    # Authorization/ownership precede reading decisions or original bytes.
    checked, _, client_id = preview.packages._context(db, draft.id, actor_id, lock=False)
    if reviews.KEY not in (checked.extracted_data or {}):
        return {**legacy, 'basis': 'physical_file_classification', 'state': 'legacy',
                'ready_for_submission': False}
    source = preview.inspect_register_in_session(db, draft_id=draft.id, actor_user_id=actor_id, lock_context=False)
    registry = reviews._response(checked, reviews._ledger(checked, client_id), source)
    return from_registry(registry, source, (checked.extracted_data or {}).get('scenario'))
