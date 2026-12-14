"""Pure, conservative carrier observations in explicitly labelled CMR boxes."""
from copy import deepcopy
import re
from app.domain.document_register.layout_tables import validate_layout

VERSION = 'cmr_carrier_v1'
MIN_CONFIDENCE = 85
# Literal printed country names only; these are not an inferred ISO code.
COUNTRY_NAMES = {'UZBEKISTAN', 'LITHUANIA', 'LATVIA', 'ESTONIA', 'POLAND',
                 'GERMANY', 'TURKEY', 'TURKMENISTAN', 'KAZAKHSTAN'}
LEGAL = {'PE', 'LLC', 'UAB', 'MB', 'AB', 'LTD', 'GMBH'}


def extract(review, document, layout):
    parsed = validate_layout(review, layout, source_sha256=document['source_sha256'])
    page = document['page_start']
    result = {'version': VERSION, 'document_id': document['document_id'],
              'source_sha256': document['source_sha256'], 'page': page,
              'observations': [], 'fields': {}, 'todo': [],
              'requires_review': True, 'can_apply': False, 'can_send': False}
    size = parsed['page_sizes'].get(page)
    if (document['document_kind'] != 'cmr' or page != document['page_end'] or not size
            or size['rotation_degrees'] != 0 or not .65 <= size['width']/size['height'] <= .78):
        result['todo'] = ['cmr_carrier_supported_layout_required']
        return result
    words = parsed['words_by_page'].get(page, [])
    width, height = size['width'], size['height']

    def number(value, xlo, xhi, ylo, yhi):
        found = [w for w in words if w['text'] == value and w['confidence'] >= MIN_CONFIDENCE
                 and xlo*width <= w['left'] <= xhi*width and ylo*height <= w['top'] <= yhi*height]
        return found[0] if len(found) == 1 else None

    regions = []
    a, b = number('16', .48, .60, .10, .23), number('17', .48, .60, .20, .34)
    if a and b and b['top'] > a['top']+3*a['height'] and abs(a['left']-b['left']) < .03*width:
        regions.append(('cmr_box16_carrier', a, b, a['left'], .98*width))
    a, b = number('23', .28, .45, .68, .82), number('24', .62, .78, .68, .82)
    end = number('25', .03, .15, .82, .94)
    if a and b and end and abs(a['top']-b['top']) <= max(a['height'], b['height']) and end['top'] > a['top']:
        regions.append(('cmr_box23_carrier', a, end, a['left'], b['left']))

    for role, anchor, bottom, left, right in regions:
        labels = [w for w in words if w['text'].casefold().strip(':') in {'carrier', 'vežėjas'}
                  and w['confidence'] >= MIN_CONFIDENCE and left+anchor['width'] <= w['left'] < right
                  and abs(w['top']-anchor['top']) <= 1.5*anchor['height']]
        if not labels:
            continue
        top = max(anchor['top']+anchor['height'], max(w['top']+w['height'] for w in labels))
        region = [w for w in words if left <= w['left'] and w['left']+w['width'] < right
                  and top < w['top'] and w['top']+w['height'] < bottom['top']]
        lines = []
        for word in sorted(region, key=lambda w: (w['top']+w['height']/2, w['left'])):
            row = next((r for r in lines if abs((r[0]['top']+r[0]['height']/2)-(word['top']+word['height']/2))
                        <= .5*max(r[0]['height'], word['height'])), None)
            if row is None: lines.append([word])
            else: row.append(word)

        def observed(selected):
            selected = sorted(selected, key=lambda w: w['left'])
            if not selected or any(w['confidence'] < MIN_CONFIDENCE for w in selected): return None
            start, end = min(w['start'] for w in selected), max(w['end'] for w in selected)
            raw = review['text'][start:end]
            if raw.split() != [w['text'] for w in selected]: return None
            return {'value': ' '.join(w['text'] for w in selected), 'confidence': min(w['confidence'] for w in selected),
                    'evidence': {'document_id': document['document_id'], 'source_sha256': document['source_sha256'],
                                 'page': page, 'start': start, 'end': end, 'raw_value': raw},
                    'layout_evidence': {'role': role, 'page_size': deepcopy(size),
                                        'anchors': deepcopy([anchor, bottom, *labels]), 'words': deepcopy(selected)}}

        candidates = {k: [] for k in ('name', 'address', 'eori', 'country_name')}
        for row in lines:
            row.sort(key=lambda w: w['left'])
            first = row[0]['text'].strip(':').upper()
            if first in LEGAL and len(row) > 1:
                candidates['name'].append(observed(row))
            if first in {'NAME', 'ADDRESS', 'ADRESAS', 'PAVADINIMAS', 'EORI'} and row[0]['confidence'] >= MIN_CONFIDENCE:
                key = {'NAME': 'name', 'PAVADINIMAS': 'name', 'ADDRESS': 'address', 'ADRESAS': 'address', 'EORI': 'eori'}[first]
                field = observed(row[1:])
                if key != 'eori' or (field and re.fullmatch(r'[A-Z]{2}[A-Z0-9]{1,15}', field['value'])):
                    candidates[key].append(field)
            if len(row) == 1 and row[0]['text'].upper() in COUNTRY_NAMES:
                candidates['country_name'].append(observed(row))
        fields = {key: values[0] for key, values in candidates.items() if len(values) == 1 and values[0]}
        result['observations'].append({'role': role, 'fields': fields,
                                       'todo': [f'cmr_carrier_{k}_unavailable' for k in ('name', 'address', 'eori') if k not in fields]})
    for key in ('name', 'address', 'eori', 'country_name'):
        available = [o['fields'][key] for o in result['observations'] if key in o['fields']]
        normalized = {re.sub(r'\s+', ' ', v['value']).casefold() for v in available}
        if len(normalized) == 1:
            result['fields'][key] = available[0]
        elif len(normalized) > 1:
            result['todo'].append(f'cmr_carrier_{key}_conflict')
    # Do not join one carrier's name to another carrier's identifiers.
    if any(item.endswith('_conflict') and item!='cmr_carrier_address_conflict' for item in result['todo']):
        result['fields'] = {}
    result['todo'] += [f'cmr_carrier_{k}_unavailable' for k in ('name', 'address', 'eori') if k not in result['fields']]
    if not result['observations']: result['todo'].append('cmr_carrier_explicit_role_required')
    return result
