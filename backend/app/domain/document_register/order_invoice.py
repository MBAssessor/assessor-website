"""Explicit page-scoped invoice readiness; never relabels a physical PDF.

The existing caller owns authorization, source locks and its transaction. No
session creation, original modification, Order creation or audit commit here.
"""
from copy import deepcopy
from datetime import date


class InvoiceReadinessError(ValueError):
    pass


def _need(value, code):
    if not value:
        raise InvoiceReadinessError(code)


def validate_confirmation(value, documents, selected_ids, files, draft_documents):
    """Validate a typed explicit Apply confirmation against CURRENT source data."""
    from app.domain.document_register.contracts import InvoiceConfirmationIn
    c = InvoiceConfirmationIn.model_validate(value).model_dump(mode='json')
    invoices = [row for row in documents
                if row['document_kind'] in {'invoice', 'proforma_invoice'}]
    _need(len(invoices) == 1, 'invoice_review_ambiguous_or_missing')
    row = invoices[0]
    _need(row['confirmed'] is True and row['logical_id'] in selected_ids
          and row['logical_id'] == c['logical_id'], 'invoice_review_selection_required')
    _need((row['document_id'], row['page_start'], row['page_end']) ==
          (c['document_id'], c['page_start'], c['page_end']), 'invoice_review_page_identity_changed')
    source = [f for f in files if f['document_id'] == c['document_id']]
    physical = [d for d in draft_documents if d.id == c['document_id']]
    _need(len(source) == len(physical) == 1 and source[0]['state'] == 'available'
          and source[0]['sha256'] == physical[0].sha256 == c['source_sha256'],
          'invoice_review_original_changed')
    _need(row.get('document_date_role') == 'issue'
          and row.get('document_date') == c['invoice_date'], 'invoice_review_issue_date_required')
    date.fromisoformat(c['invoice_date'])
    return deepcopy(c)


def _resolve_for_confirm(db, draft, actor_user_id):
    """Read an explicit CURRENT Apply receipt in the existing Confirm transaction.

    An absent optional confirmation preserves the legacy path. A present stale,
    ambiguous or contradictory receipt is a HOLD, never a silent fallback.
    """
    from app.domain.document_register import preview, reviews
    from app.domain.declarations import attachment_packager as packages
    data = draft.extracted_data or {}
    if reviews.KEY not in data:
        return None
    # Existing ledger validation verifies canonical DTOs, immutable hash chain,
    # draft/client/actor identities and request uniqueness before use.
    current, docs, client_id = packages._context(db, draft.id, actor_user_id)
    _need(current.id == draft.id, 'invoice_review_draft_changed')
    ledger = reviews._ledger(current, client_id)
    applied = next((e for e in reversed(ledger['entries']) if e['operation'] == 'apply'), None)
    if applied is None or applied['request'].get('invoice_confirmation') is None:
        return None
    source = preview.inspect_register_in_session(db, draft_id=draft.id,
        actor_user_id=actor_user_id, lock_sources=True)
    state = reviews._response(current, ledger, source)
    _need(state['source_current'] is True and state['applied'] is not None
          and state['applied']['current'] is True
          and state['applied']['revision'] == applied['revision'], 'invoice_review_stale')
    review = next((e for e in reversed(ledger['entries']) if e['operation'] == 'review'), None)
    _need(review is not None and applied['revision'] > review['revision']
          and applied['request']['expected_source_fingerprint'] == source['source_fingerprint'],
          'invoice_review_stale')
    c = validate_confirmation(applied['request']['invoice_confirmation'],
        review['request']['documents'], applied['request']['logical_ids'], source['files'], docs)
    row = next(r for r in review['request']['documents'] if r['logical_id'] == c['logical_id'])
    return {'fields': {'total_amount': c['total_amount'], 'currency': c['currency'],
                       'invoice_date': c['invoice_date']},
            'source': {'kind': 'explicit_applied_logical_invoice',
                'logical_id': c['logical_id'], 'document_id': c['document_id'],
                'sha256': c['source_sha256'], 'page_start': c['page_start'],
                'page_end': c['page_end'], 'document_kind': row['document_kind'],
                'client_id': client_id, 'review_revision': review['revision'],
                'apply_revision': applied['revision'], 'review_actor_id': review['actor_id'],
                'apply_actor_id': applied['actor_id'], 'apply_receipt_sha256': applied['receipt_sha256'],
                'source_fingerprint': source['source_fingerprint']}}


def require_legacy_agreement(documents, resolved):
    """Never choose a different or contradictory existing physical invoice."""
    if resolved is None:
        return
    physical = [d for d in documents if (d.doc_code or '').upper() in {'INV', 'PROFORMA'}]
    _need(len(physical) <= 1, 'invoice_review_legacy_ambiguous')
    if not physical:
        return
    doc = physical[0]
    _need(doc.id == resolved['source']['document_id'], 'invoice_review_legacy_source_conflict')
    old = doc.extracted_fields or {}
    for key in ('total_amount', 'currency', 'invoice_date'):
        value = old.get(key)
        if key == 'invoice_date' and value in (None, ''):
            value = old.get('date')
        if value in (None, ''):
            continue
        wanted = resolved['fields'][key]
        if key == 'total_amount':
            from decimal import Decimal, InvalidOperation
            try:
                _need(type(value) in (str, int, float) and not isinstance(value, bool)
                      and Decimal(str(value)).is_finite()
                      and Decimal(str(value)) == Decimal(wanted), 'invoice_review_legacy_value_conflict')
            except InvalidOperation as exc:
                raise InvoiceReadinessError('invoice_review_legacy_value_conflict') from exc
        else:
            _need(value == wanted, 'invoice_review_legacy_value_conflict')


def resolve_for_confirm(db, draft, actor_user_id):
    from app.domain.declarations import attachment_packager as packages
    try:
        return _resolve_for_confirm(db, draft, actor_user_id)
    except InvoiceReadinessError:
        raise
    except (ValueError, TypeError, KeyError,
            packages.DeclarationAttachmentAccessError,
            packages.DeclarationAttachmentNotFoundError,
            packages.DeclarationAttachmentConflictError,
            packages.DeclarationAttachmentValidationError) as exc:
        raise InvoiceReadinessError('invoice_review_context_invalid') from exc
