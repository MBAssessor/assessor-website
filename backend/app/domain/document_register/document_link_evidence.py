"""Explicit operator citations for supporting-document associations.

No automatic identity inference or transitive acceptance. Quotes are resolved
only against the already authorized effective CURRENT review, within the
confirmed original page bounds. The existing link writer owns the transaction.
"""
from copy import deepcopy
from hashlib import sha256
import re
from typing import Annotated, Literal
from pydantic import Field, StrictInt, StrictStr, field_validator, model_validator
from app.domain.document_register.contracts import StrictContract, _uuid, _safe

KINDS = frozenset({'cmr', 'quality_certificate', 'origin_certificate', 'veterinary_certificate'})


class Citation(StrictContract):
    role: Literal['subject_invoice', 'bridge_invoice', 'bridge_vet', 'veterinary_identity', 'subject_vet']
    logical_document_id: StrictStr
    page: Annotated[StrictInt, Field(ge=1, le=20)]
    quote: Annotated[StrictStr, Field(min_length=3, max_length=300)]
    _id = field_validator('logical_document_id')(_uuid)

    @field_validator('quote')
    @classmethod
    def exact_quote(cls, value):
        _safe(value)
        if value != value.strip():
            raise ValueError('document_link_quote_invalid')
        return value


class LinkReview(StrictContract):
    basis: Literal['direct', 'reviewed_chain']
    bridge_logical_id: StrictStr | None = None
    veterinary_logical_id: StrictStr | None = None
    citations: Annotated[list[Citation], Field(min_length=1, max_length=4)]
    _ids = field_validator('bridge_logical_id', 'veterinary_logical_id')(lambda value: None if value is None else _uuid(value))

    @model_validator(mode='after')
    def unique_roles(self):
        if len({item.role for item in self.citations}) != len(self.citations):
            raise ValueError('document_link_citation_roles_duplicate')
        if self.basis == 'direct' and (self.bridge_logical_id or self.veterinary_logical_id):
            raise ValueError('document_link_direct_chain_invalid')
        if self.basis == 'reviewed_chain' and (not self.bridge_logical_id or not self.veterinary_logical_id):
            raise ValueError('document_link_chain_required')
        return self


def selection(request, rows):
    """Return the complete confirmed document identities required by a review."""
    evidence = request.get('review_evidence')
    if not evidence:
        return []
    subject = rows.get(request['packing_logical_id'])
    invoice = rows.get(request['invoice_logical_id'])
    if not subject or subject['document_kind'] not in KINDS or not invoice:
        raise ValueError('document_link_review_selection_invalid')
    if evidence['basis'] == 'direct':
        if subject['document_kind'] not in {'cmr', 'quality_certificate'}:
            raise ValueError('document_link_direct_kind_invalid')
        roles = {'subject_invoice': subject['logical_id']}
    else:
        bridge = rows.get(evidence['bridge_logical_id'])
        vet = rows.get(evidence['veterinary_logical_id'])
        if (subject['document_kind'] not in {'origin_certificate', 'veterinary_certificate'}
                or not bridge or bridge['document_kind'] != 'cmr'
                or not vet or vet['document_kind'] != 'veterinary_certificate'
                or not vet.get('document_number')
                or subject['document_kind'] == 'veterinary_certificate' and subject != vet):
            raise ValueError('document_link_chain_selection_invalid')
        roles = {'bridge_invoice': bridge['logical_id'], 'bridge_vet': bridge['logical_id'],
                 'subject_vet': subject['logical_id']}
        if subject != vet:
            roles['veterinary_identity'] = vet['logical_id']
    if {item['role']: item['logical_document_id'] for item in evidence['citations']} != roles:
        raise ValueError('document_link_chain_citations_invalid')
    identities = sorted(set(roles.values()) | {invoice['logical_id']})
    if any(not rows[identity]['confirmed'] for identity in identities):
        raise ValueError('document_link_unconfirmed')
    number = invoice.get('document_number')
    # A selected full invoice identity must be unique, not merely a number
    # guessed from a certificate or a second invoice with the same number.
    if (not number or not invoice.get('issuer') or not invoice.get('issue_date')
            or sum(row['confirmed'] and row['document_kind'] == 'invoice'
                   and (row.get('document_number') or '').casefold() == number.casefold()
                   for row in rows.values()) != 1):
        raise ValueError('document_link_invoice_ambiguous')
    return identities


def resolve(request, rows, reviews):
    evidence = request['review_evidence']
    identities = selection(request, rows)
    invoice_number = rows[request['invoice_logical_id']]['document_number']
    vet_number = rows[evidence['veterinary_logical_id']]['document_number'] if evidence['basis'] == 'reviewed_chain' else None
    resolved = []
    for citation in evidence['citations']:
        row = rows[citation['logical_document_id']]
        review, source_sha = reviews[row['logical_id']]
        if citation['role'].endswith('invoice'):
            selected_text = review['text'][review['pages'][row['page_start']-1]['start']:
                                           review['pages'][row['page_end']-1]['end']]
            references = re.findall(r'\binvoice\s+(?:(?:no\.?|number|nr\.?)\s*[:.]?\s*)?'
                r'((?=[a-z0-9]*[0-9])[a-z0-9]+)\b', selected_text, re.IGNORECASE)
            if not references or any(number.casefold() != invoice_number.casefold() for number in references):
                raise ValueError('document_link_invoice_reference_ambiguous')
        if not row['page_start'] <= citation['page'] <= row['page_end']:
            raise ValueError('document_link_page_outside_original')
        page = next((p for p in review['pages'] if p['page'] == citation['page']), None)
        quote = citation['quote']
        if page is None:
            raise ValueError('document_link_page_unavailable')
        content = review['text'][page['start']:page['end']]
        if content.count(quote) != 1:
            raise ValueError('document_link_quote_missing_or_ambiguous')
        number = invoice_number if citation['role'].endswith('invoice') else vet_number
        number_pattern = re.escape(number) if number else ''
        if number and not citation['role'].endswith('invoice'):
            number_pattern = r'[ \t]*/[ \t]*'.join(re.escape(part) for part in re.split(r'[ \t]*/[ \t]*', number))
        if (not number or re.search(r'(?<!\w)' + number_pattern + r'(?!\w)', quote, re.IGNORECASE) is None
                or citation['role'].endswith('invoice') and re.search(r'\binvoice\b', quote, re.IGNORECASE) is None):
            raise ValueError('document_link_reference_not_explicit')
        start = page['start'] + content.index(quote)
        resolved.append({**deepcopy(citation), 'document_id': row['document_id'],
            'source_sha256': source_sha, 'review_sha256': sha256(review['text'].encode()).hexdigest(),
            'start': start, 'end': start + len(quote)})
    return {'basis': evidence['basis'], 'is_automatic': False,
            'document_ids': identities, 'citations': resolved}


def validate_saved(request, binding):
    """Validate immutable receipt shape without reauthorizing historical text."""
    proof = binding['operator_evidence']
    rows = {item['document']['logical_id']: item['document'] for item in binding['evidence_documents']}
    identities = selection(request, rows)
    if (set(proof) != {'basis', 'is_automatic', 'document_ids', 'citations'}
            or proof['basis'] != request['review_evidence']['basis'] or proof['is_automatic'] is not False
            or proof['document_ids'] != identities or len(binding['evidence_documents']) != len(identities)
            or any(binding[field] not in binding['evidence_documents'] for field in ('packing_document', 'invoice_document'))
            or len(proof['citations']) != len(request['review_evidence']['citations'])):
        raise ValueError('document_link_history_evidence_invalid')
    for raw, saved in zip(request['review_evidence']['citations'], proof['citations']):
        row = rows[raw['logical_document_id']]
        wrapper = next(item for item in binding['evidence_documents'] if item['document'] == row)
        if (set(saved) != set(raw) | {'document_id', 'source_sha256', 'review_sha256', 'start', 'end'}
                or any(saved[key] != value for key, value in raw.items())
                or saved['document_id'] != row['document_id'] or saved['source_sha256'] != wrapper['sha256']
                or not re.fullmatch(r'[a-f0-9]{64}', saved['review_sha256'])
                or type(saved['start']) is not int or type(saved['end']) is not int
                or not 0 <= saved['start'] < saved['end'] <= 500_000
                or saved['end'] - saved['start'] != len(raw['quote'])
                or not row['page_start'] <= raw['page'] <= row['page_end']):
            raise ValueError('document_link_history_citation_invalid')
