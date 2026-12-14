"""Read-only commercial-row proposals from authenticated OCR word geometry.

Only explicit column headers and independently unambiguous quantity/amount cells
permit a row. Unit prices are ignored. Text offsets are never fabricated; country, mass and package
facts are never inherited from the seller, address, totals or another row.
"""
from copy import deepcopy
from statistics import median
import re
from uuid import NAMESPACE_URL, uuid5

from app.domain.document_register.cross_document import reconcile_documents
from app.domain.document_register.layout_tables import validate_layout, _rotate, _centrey, _token


VERSION = 'invoice_layout_v3'
_NUM = re.compile(r'[0-9]{1,16}(?:\.[0-9]{1,6})?\Z', re.ASCII)
_UNIT = re.compile(r'[A-Za-z][A-Za-z0-9.]{0,15}\Z', re.ASCII)
_CODE = re.compile(r'[0-9]{8}(?:[0-9]{2})?\Z', re.ASCII)
_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._/-]{0,127}\Z', re.ASCII)
_STOP = {'total', 'subtotal', 'grand', 'vat', 'packaging', 'tare'}


def number_candidates(raw):
    """Bounded decimal interpretations; more than one remains unresolved.

    A bare 1,000/1.000 is deliberately ambiguous. Mixed separator spellings
    are accepted only with strict three-digit groups and a final decimal.
    """
    raw = raw.replace('\u00a0', ' ')
    results = set()
    if re.fullmatch(r'[0-9]{1,16}', raw, re.ASCII):
        results.add(raw)
    if re.fullmatch(r'[0-9]{1,16}[.,][0-9]{1,6}', raw, re.ASCII):
        results.add(raw.replace(',', '.'))
    for grouping, decimal in ((',', '.'), ('.', ','), (' ', '.'), (' ', ',')):
        pattern = rf'[0-9]{{1,3}}(?:{re.escape(grouping)}[0-9]{{3}})+(?:{re.escape(decimal)}[0-9]{{1,6}})?'
        if re.fullmatch(pattern, raw, re.ASCII):
            results.add(raw.replace(grouping, '').replace(decimal, '.'))
    clean = set()
    for value in results:
        if _NUM.fullmatch(value):
            value = value.lstrip('0') or '0'
            if value.startswith('.'):
                value = '0' + value
            if '.' in value:
                value = value.rstrip('0').rstrip('.')
            clean.add(value)
    return sorted(clean)


def _headers(words):
    """Explicit English commercial headers; no template-specific coordinates."""
    good = [w for w in words if w['confidence'] >= 70]
    found = []
    for amount in [w for w in good if _token(w['text']) == 'amount']:
        height = amount['h']
        band = [w for w in good if abs(_centrey(w) - _centrey(amount)) <= height * .9]
        amounts = [w for w in band if _token(w['text']) == 'amount']
        quantities = [w for w in band if _token(w['text']) in {'qty', 'quantity'} and w['x'] < amount['x']]
        # Multi-line "Package Qty." is an optional, separate column. The
        # commercial Qty header has to be on the amount baseline.
        if len(amounts) != 1 or not quantities:
            continue
        nearest = min(abs(_centrey(w) - _centrey(amounts[0])) for w in quantities)
        quantities = [w for w in quantities if abs(_centrey(w) - _centrey(amounts[0])) == nearest]
        if len(quantities) != 1:
            continue
        descriptions = [w for w in band if _token(w['text']) in {'description', 'itemname'}]
        paired = []
        for item in [w for w in band if _token(w['text']) == 'item']:
            names = [w for w in band if _token(w['text']) == 'name'
                     and item['x'] + item['w'] <= w['x'] <= item['x'] + item['w'] + height * 2]
            if len(names) == 1:
                paired.append(item)
        descriptions += paired
        items = [w for w in band if _token(w['text']) in {'item', 'sku', 'article'} and w not in paired]
        units = [w for w in band if _token(w['text']) in {'sales', 'unit', 'uom'}]
        if len(descriptions) != 1 or len(items) != 1 or len(units) != 1:
            continue
        selected = {'item': items[0], 'description': descriptions[0], 'unit': units[0],
                    'quantity': quantities[0], 'line_amount': amounts[0]}
        # An optional printed price header is a geometric separator only. Its
        # cells are never read, normalised, proposed or used in arithmetic.
        separators = [w for w in band if _token(w['text']) == 'price'
                      and quantities[0]['x'] < w['x'] < amount['x']]
        if len(separators) > 1:
            continue
        if separators:
            selected['ignored_column'] = separators[0]
        for token, field in [('barcode', 'barcode'), ('custom', 'hs_code'), ('package', 'package_qty')]:
            matches = [w for w in band if _token(w['text']) == token]
            if token == 'custom':
                matches = [w for w in matches if len([other for other in band
                    if _token(other['text']) == 'code' and w['x'] + w['w'] <= other['x']
                    <= w['x'] + w['w'] + height * 2]) == 1]
            if len(matches) > 1:
                selected = None
                break
            if matches:
                selected[field] = matches[0]
        if selected is None:
            continue
        ordered = sorted(selected, key=lambda k: selected[k]['x'])
        if (ordered[0] != 'item' or ordered[-1] != 'line_amount'
                or selected['description']['x'] >= selected['unit']['x']
                or selected['unit']['x'] >= selected['quantity']['x']):
            continue
        columns = {}
        for i, name in enumerate(ordered):
            anchor = selected[name]
            left = anchor['x'] - height * .5
            right = selected[ordered[i + 1]]['x'] - height * .5 if i + 1 < len(ordered) else float('inf')
            columns[name] = (left, right)
        found.append({'columns': columns, 'bottom': max(w['y'] + w['h'] for w in selected.values()),
                      'height': height, 'selected': selected})
    return found


def _level_header(words, header):
    """Level a small, independently evidenced scan skew; preserve source boxes.

    Only the explicit header's horizontal coordinates determine the slope.
    Large/irregular offsets remain unsupported, never fitted to goods values.
    Original OCR text, offsets and stored geometry are not changed.
    """
    anchors = list(header['selected'].values())
    height = header['height']
    slopes = [(b['y'] - a['y']) / (b['x'] - a['x'])
              for a in anchors for b in anchors
              if b['x'] - a['x'] >= 4 * height]
    if len(slopes) < 3:
        return words, header, False
    slope = median(slopes)
    if not .004 < abs(slope) <= .04:
        return words, header, False
    origin = header['selected']['item']['x']
    baselines = [a['y'] - slope * (a['x'] - origin) for a in anchors]
    middle = median(baselines)
    if max(abs(y - middle) for y in baselines) > height * .75:
        return words, header, False
    leveled = [{**w, 'y': w['y'] - slope * (w['x'] - origin)} for w in words]
    matches = _headers(leveled)
    same = [h for h in matches if h['selected']['item']['start'] == header['selected']['item']['start']
            and h['selected']['line_amount']['start'] == header['selected']['line_amount']['start']]
    if len(same) != 1:
        return words, header, False
    return leveled, same[0], True


def extract_invoice_layout_observations(review, document, layout):
    """Return exact source-bound proposals, preserving supplied document fields.

    Caller authenticates ownership/CLEAN/current source before this pure parser.
    Unknown layouts and ambiguous cells do not produce speculative rows.
    """
    parsed = validate_layout(review, layout, source_sha256=document['source_sha256'])
    reconcile_documents(scope_id='invoice-layout-validation', source_fingerprint='0' * 64,
                        documents=[document], lines=[], required_fields=[])
    if document['document_kind'] != 'invoice':
        raise ValueError('invoice_layout_kind_invalid')
    if document['page_end'] > len(review['pages']):
        raise ValueError('invoice_layout_segment_invalid')
    result_doc, rows, warnings = deepcopy(document), [], []

    def warn(code, page, **kw):
        warnings.append({'code': code, 'page': page, **kw})

    def source(page, a, b):
        if not 0 <= a < b <= len(review['text']) or b - a > 300:
            return None
        return {'document_id': document['document_id'], 'source_sha256': document['source_sha256'],
                'page': page, 'start': a, 'end': b, 'raw_value': review['text'][a:b]}

    def cell(page, words):
        ordered = sorted(words, key=lambda w: (w['x'], w['start']))
        if not ordered or any(w['confidence'] < 70 for w in ordered):
            return None
        a, b = min(w['start'] for w in ordered), max(w['end'] for w in ordered)
        evidence = source(page, a, b)
        if evidence is None or evidence['raw_value'].split() != [w['text'] for w in ordered]:
            return None
        return evidence

    for page in range(document['page_start'], document['page_end'] + 1):
        raw, size = parsed['words_by_page'].get(page), parsed['page_sizes'].get(page)
        if not raw or size is None:
            warn('invoice_layout_page_unavailable', page)
            continue
        options = []
        for angle in (0, 90, 180, 270):
            words = _rotate(raw, size, angle)
            for header in _headers(words):
                table_words, header, leveled = _level_header(words, header)
                left, right = header['columns']['item']
                anchors = [w for w in table_words if w['y'] >= header['bottom']
                           and left <= w['x'] + w['w'] / 2 < right
                           and w['confidence'] >= 70 and _ID.fullmatch(w['text'])
                           and _token(w['text']) not in _STOP]
                # Header identification alone must not claim rows from a later
                # packaging table/footer, even when they share the item x value.
                anchors = [w for w in anchors if any(
                    abs(_centrey(w) - _centrey(n)) <= max(w['h'], n['h']) * .8
                    and header['columns']['line_amount'][0] <= n['x'] + n['w'] / 2
                    and re.fullmatch(r'[0-9][0-9.,]*', n['text'], re.ASCII) for n in table_words)]
                if anchors:
                    options.append((angle, table_words, header, anchors, leveled))
        if len(options) != 1:
            warn('invoice_layout_header_ambiguous' if options else 'invoice_layout_header_unavailable', page,
                 alternatives=len(options))
            continue
        angle, words, header, anchors, leveled = options[0]
        if leveled:
            warn('invoice_layout_header_skew_leveled', page)
        if angle:
            warn('invoice_layout_coordinate_rotation', page, degrees=angle)
        # Any explicit table/footer marker terminates this header's row scope.
        ends = [w['y'] for w in words if w['y'] > header['bottom'] and _token(w['text']) in _STOP]
        stop = min(ends) if ends else size['height' if angle in (0, 180) else 'width']
        for anchor in sorted(anchors, key=lambda w: (w['y'], w['x'])):
            if anchor['y'] >= stop:
                continue
            # Multi-token identifiers or duplicate OCR boxes in the item cell
            # must not materialize two goods rows from one commercial baseline.
            item_left, item_right = header['columns']['item']
            peers = [w for w in words if w is not anchor
                     and w['y'] >= header['bottom'] and w['y'] < stop
                     and item_left <= w['x'] + w['w'] / 2 < item_right
                     and abs(_centrey(w) - _centrey(anchor)) <= max(w['h'], anchor['h']) * .8]
            if peers:
                warn('invoice_layout_item_cell_ambiguous', page, row=anchor['text'])
                continue
            row_words = [w for w in words if abs(_centrey(w) - _centrey(anchor)) <= max(w['h'], anchor['h']) * .8
                         and w['y'] >= header['bottom'] and w['y'] < stop]
            fields, citations = {}, {}
            for name, (left, right) in header['columns'].items():
                if name == 'ignored_column':
                    continue
                contained = [w for w in row_words if left <= w['x'] + w['w'] / 2 < right]
                citations[name] = cell(page, contained)
            if not all(citations.get(k) for k in ('quantity', 'line_amount')):
                warn('invoice_layout_cell_uncertain', page, row=anchor['text'])
                continue
            values = [number_candidates(citations[k]['raw_value']) for k in ('quantity', 'line_amount')]
            if any(len(choices) != 1 for choices in values):
                warn('invoice_layout_number_uncertain', page, row=anchor['text'])
                continue
            for name, choices in zip(('quantity', 'line_amount'), values):
                fields[name] = {'value': choices[0], 'evidence': citations[name]}
            unit = citations.get('unit')
            if unit and _UNIT.fullmatch(unit['raw_value']):
                fields['unit'] = {'value': unit['raw_value'], 'evidence': unit}
            else:
                warn('invoice_layout_unit_uncertain', page, row=anchor['text'])
            # The invoice's own single explicit currency applies to its prices;
            # this matches the text-table parser, not trader-country inference.
            currency = result_doc.get('fields', {}).get('currency')
            if (type(currency) is dict and type(currency.get('value')) is str
                    and re.fullmatch(r'[A-Z]{3}', currency['value'], re.ASCII)):
                fields['currency'] = deepcopy(currency)
            description = citations.get('description')
            # Some OCR engines concatenate the last descriptor and a numeric
            # barcode. Split only the exact literal suffix when its box spans
            # both explicit header columns; never promote the barcode to HS.
            if 'barcode' in header['columns']:
                boundary = header['selected']['barcode']['x']
                merged = [w for w in row_words if w['confidence'] >= 70 and w['x'] < boundary < w['x'] + w['w']
                          and re.fullmatch(r'[A-Za-z]+[0-9]{8}(?:[0-9]{4,6})?', w['text'], re.ASCII)]
                if len(merged) == 1 and description:
                    word = merged[0]
                    prefix = re.match(r'[A-Za-z]+', word['text'])[0]
                    # Evidence includes the descriptor prefix, not the barcode.
                    end = word['start'] + len(prefix)
                    a = description['start']
                    if a < end and (description['end'] <= word['start'] or description['end'] == word['end']):
                        selected = [w for w in row_words if a <= w['start'] < word['start']]
                        if review['text'][a:word['start']].split() == [w['text'] for w in sorted(selected, key=lambda w: w['x'])]:
                            description = source(page, a, end)
                            warn('invoice_layout_merged_description_barcode', page, row=anchor['text'])
            if description and not any(_token(part) in _STOP for part in description['raw_value'].split()):
                fields['description'] = {'value': ' '.join(description['raw_value'].split()), 'evidence': description}
            else:
                warn('invoice_layout_description_uncertain', page, row=anchor['text'])
            hs = citations.get('hs_code')
            # A separate OCR table-border glyph is not a commodity-code digit.
            # Only whitespace-separated edge bars may be omitted; internal
            # bars, unknown characters and multiple codes remain unresolved.
            hs_match = re.fullmatch(r'(?:\|[ \t]+)?([0-9]{8}(?:[0-9]{2})?)(?:[ \t]+\|)?',
                                   hs['raw_value'], re.ASCII) if hs else None
            if hs_match:
                fields['hs_code'] = {'value': hs_match[1], 'evidence': hs}
            elif 'hs_code' in header['columns']:
                warn('invoice_layout_hs_cell_uncertain', page, row=anchor['text'])
            ref = source(page, anchor['start'], anchor['end'])
            identity = str(uuid5(NAMESPACE_URL,
                f"{document['source_sha256']}:{document['logical_document_id']}:{page}:invoice-layout:{anchor['start']}"))
            rows.append({'line_id': identity, 'logical_document_id': document['logical_document_id'],
                         'references': [{'kind': 'item', 'value': anchor['text'], 'evidence': ref}], 'fields': fields})
            if len(rows) > 200:
                raise ValueError('invoice_layout_row_limit')
    from app.domain.document_register.invoice_total_layout import extract_invoice_totals
    total_review = extract_invoice_totals(review, result_doc, layout, invoice_lines=rows)
    total_review['existing_fields'] = {key: deepcopy(value) for key, value in result_doc.get('fields', {}).items()
                                       if key in {'total_amount', 'currency'}}
    if total_review['blocked']:
        result_doc.setdefault('fields', {}).pop('total_amount', None)
    else:
        for key, value in total_review['fields'].items():
            result_doc.setdefault('fields', {}).setdefault(key, deepcopy(value))
    warnings.extend(total_review['warnings'])
    reconcile_documents(scope_id='invoice-layout-validation', source_fingerprint='0' * 64,
                        documents=[result_doc], lines=rows, required_fields=[])
    return {'document': result_doc, 'lines': rows, 'warnings': warnings, 'layout_valid': True,
            'total_review': total_review,
            'analyzer_version': VERSION, 'provenance_verified': False, 'requires_review': True,
            'can_apply': False, 'can_send': False}
