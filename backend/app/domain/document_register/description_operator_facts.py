"""Closed operator review provenance, distinct from OCR/model facts."""
from copy import deepcopy
from datetime import datetime
from hashlib import sha256
import re
from app.domain.document_register.contracts import _safe

_SHA = re.compile(r'[0-9a-f]{64}')
FIELDS = {'wing_form', 'note', 'source_reference', 'base_context_sha256',
          'source_fingerprint', 'registry_revision', 'goods_revision', 'source_references'}
PROVENANCE = {'actor_id', 'client_id', 'draft_id', 'recorded_at', 'receipt_sha256'}
OMISSION_FIELDS = {'qualifier_disposition', 'qualifier_omission'}


def literal_omission(original):
    if type(original) is not str:
        raise ValueError('operator_omission_original')
    match = re.search(r'not\s+classified\s*\.?$', original, re.I)
    if not match:
        raise ValueError('operator_omission_literal_required')
    return {'text': original[match.start():match.end()], 'start': match.start(), 'end': match.end(),
            'original_description_sha256': sha256(original.encode('utf-8')).hexdigest()}


def validate(value, *, provenance=True, original=None):
    expected = FIELDS | (PROVENANCE if provenance else set())
    if type(value) is not dict or set(value) not in (expected, expected | OMISSION_FIELDS):
        raise ValueError('operator_facts_shape')
    if 'qualifier_disposition' in value:
        omission = value['qualifier_omission']
        if (value['qualifier_disposition'] != 'omit_supplier_label' or type(omission) is not dict
                or set(omission) != {'text','start','end','original_description_sha256'}
                or type(omission['text']) is not str or not re.fullmatch(r'not\s+classified\s*\.?', omission['text'], re.I)
                or type(omission['start']) is not int or type(omission['end']) is not int
                or not 0 <= omission['start'] < omission['end'] <= 2000
                or omission['end'] - omission['start'] != len(omission['text'])
                or type(omission['original_description_sha256']) is not str
                or _SHA.fullmatch(omission['original_description_sha256']) is None):
            raise ValueError('operator_omission_invalid')
        if original is not None and omission != literal_omission(original):
            raise ValueError('operator_omission_original_changed')
    if type(value['wing_form']) is not str or value['wing_form'] not in {'parts', 'whole'}:
        raise ValueError('operator_wing_form')
    for key in ('note', 'source_reference'):
        text = value[key]
        if (type(text) is not str or not 8 <= len(text) <= 500 or text != text.strip()
                or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in text)):
            raise ValueError('operator_review_text')
        _safe(text)
    for key in ('base_context_sha256', 'source_fingerprint'):
        if type(value[key]) is not str or _SHA.fullmatch(value[key]) is None:
            raise ValueError('operator_review_hash')
    for key in ('registry_revision', 'goods_revision'):
        if type(value[key]) is not int or value[key] < 1:
            raise ValueError('operator_review_revision')
    refs = value['source_references']
    if type(refs) is not list or not 1 <= len(refs) <= 4:
        raise ValueError('operator_review_sources')
    for source in refs:
        if type(source) is not dict or set(source) != {'document_id','page','source_sha256'}:
            raise ValueError('operator_review_source')
        if any(type(source[k]) is not int or source[k] < 1 for k in ('document_id','page')):
            raise ValueError('operator_review_source_id')
        if type(source['source_sha256']) is not str or _SHA.fullmatch(source['source_sha256']) is None:
            raise ValueError('operator_review_source_hash')
    if provenance:
        if any(type(value[k]) is not int or value[k] < 1 for k in ('actor_id','client_id','draft_id')):
            raise ValueError('operator_review_actor')
        if type(value['receipt_sha256']) is not str or _SHA.fullmatch(value['receipt_sha256']) is None:
            raise ValueError('operator_review_receipt')
        if type(value['recorded_at']) is not str or datetime.fromisoformat(value['recorded_at']).tzinfo is None:
            raise ValueError('operator_review_time')
    return deepcopy(value)
