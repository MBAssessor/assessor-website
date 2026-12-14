"""Verified INV Truck No observations, independent of unreadable CMR letters.

The caller supplies current CLEAN/source-authorized reviews and geometry.
This module does not change OCR, choose a nationality, or authorize submission.
"""
from copy import deepcopy
import re

from app.domain.document_register.layout_tables import validate_layout

VERSION = 'invoice_truck_number_v1'
MIN_CONFIDENCE = 85
_IDENTIFIER = re.compile(r'[A-Z0-9][A-Z0-9-]{0,15}(?:/[A-Z0-9][A-Z0-9-]{0,15})?\Z', re.ASCII)


def _same_row(left, right):
    return abs(left['top'] + left['height'] / 2 - right['top'] - right['height'] / 2) <= max(left['height'], right['height']) * .55


def _page_observations(review, words, page, source):
    observations = []
    for truck in words:
        if truck['text'].casefold() != 'truck' or truck['confidence'] < MIN_CONFIDENCE:
            continue
        following = sorted((word for word in words if word['left'] >= truck['left'] + truck['width']
                            and _same_row(truck, word)), key=lambda word: word['left'])
        if len(following) < 2:
            continue
        number, word = following[:2]
        if (not re.fullmatch(r'no[.:]?', number['text'], re.I)
                or number['confidence'] < MIN_CONFIDENCE or word['confidence'] < MIN_CONFIDENCE
                or number['left'] - truck['left'] - truck['width'] > 6 * truck['height']
                or word['left'] - number['left'] - number['width'] > 6 * number['height']):
            continue
        raw = word['text']
        # A final separator printed after Truck No is formatting, not O/Q repair.
        value = raw[:-1] if raw.endswith('/') else raw
        if not _IDENTIFIER.fullmatch(value) or not re.search(r'[0-9]', value) or len(value) > 35:
            continue
        suffix = (following[2] if len(following) > 2 and following[2]['text'] == '/'
                  and following[2]['left'] - word['left'] - word['width'] <= 2 * word['height'] else None)
        value_words = [word] + ([suffix] if suffix else [])
        start, end = min(w['start'] for w in value_words), max(w['end'] for w in value_words)
        confidence = min(w['confidence'] for w in (truck, number, word))
        observations.append({**deepcopy(source), 'page': page, 'selected_page': page,
            'value': value, 'confidence': confidence, 'method': VERSION,
            'evidence': {'document_id': source['document_id'], 'source_sha256': source['source_sha256'],
                         'page': page, 'start': start, 'end': end, 'raw_value': review['text'][start:end]},
            'layout_evidence': {'role': 'invoice_truck_number', 'header_words': [deepcopy(truck), deepcopy(number)],
                                'value_words': deepcopy(value_words)},
            'formatting_suffix_removed': raw.endswith('/') or suffix is not None})
    return observations


def candidates(registry, source, selected_lines, ocr, layouts, road):
    result = {'status': 'todo', 'fields': [], 'sources': [], 'todo': [], 'ready_for_submission': False}
    def todo(reason):
        return {**result, 'todo': [reason]}
    if (road.get('status') != 'proposed' or len(road.get('sources', [])) != 1
            or not registry.get('source_current') or not (registry.get('applied') or {}).get('current')
            or not selected_lines):
        return todo('invoice_transport_current_cmr_invoice_scope_required')
    scope = road['sources'][0].get('scope_source') or {}
    selected = {line.get('logical_document_id') for line in selected_lines}
    identity = scope.get('invoice_logical_document_id')
    rows = [r for r in registry.get('documents', []) if r.get('logical_id') == identity]
    if (scope.get('binding') != 'cmr_box5_selected_invoice_v1' or len(selected) != 1
            or identity not in selected or len(rows) != 1):
        return todo('invoice_transport_selected_invoice_required')
    row = rows[0]
    if (row.get('document_kind') != 'invoice' or not row.get('confirmed')
            or identity not in registry['applied']['logical_ids']):
        return todo('invoice_transport_invoice_unconfirmed')
    file = next((f for f in source.get('files', []) if f['document_id'] == row['document_id']
                 and f.get('state') == 'available'), None)
    review, layout = ocr.get(row['document_id']), layouts.get(row['document_id'])
    if not file or not review or not review.get('complete') or not layout:
        return todo('invoice_transport_verified_layout_required')
    try:
        parsed = validate_layout(review, layout, source_sha256=file['sha256'])
    except (ValueError, OSError):
        return todo('invoice_transport_verified_layout_required')
    citation = {'logical_document_id': identity, 'document_id': row['document_id'],
                'document_kind': 'invoice', 'document_number': row.get('document_number'),
                'page_start': row['page_start'], 'page_end': row['page_end'],
                'source_sha256': file['sha256'], 'sha256': file['sha256'],
                'cmr_scope': deepcopy(road['sources'][0])}
    found = []
    for page in range(row['page_start'], row['page_end'] + 1):
        size = parsed['page_sizes'].get(page)
        if size and size['rotation_degrees'] == 0:
            found.extend(_page_observations(review, parsed['words_by_page'].get(page, []), page, citation))
    if not found:
        return todo('invoice_transport_truck_number_unreadable')
    if len({observation['value'] for observation in found}) != 1:
        return todo('invoice_transport_conflicting_values')
    primary = max(found, key=lambda item: item['confidence'])
    from app.domain.document_register.transport_modes import VEHICLE_PATHS
    fields = [{'field': key, 'path': 'Declaration/' + '/'.join(VEHICLE_PATHS[key]),
               'value': '1' if key == 'sequence' else primary['value'], 'source': deepcopy(primary)}
              for key in ('sequence', 'departure_identification')]
    return {**result, 'status': 'proposed', 'fields': fields, 'sources': found,
            'todo': ['transport_identification_type_requires_review',
                     'transport_nationality_not_inferred', 'transport_border_vehicle_requires_review'],
            'notice': 'Identifikatorius iš susietos INV Truck No grafos. CMR OCR raidės nekoreguotos; tipas, šalis ir pasienio priemonė nespėjami.'}
