"""Read-only physical packing review, with component and printed-total evidence.

No invoice relation, goods mutation, unit correction or human approval is made.
Derived arithmetic is separate from immutable OCR spans. Caller authenticates
original ownership/CLEAN and the current register before exposing the result.
"""
from copy import deepcopy
from decimal import Decimal, localcontext
import hashlib
import json
import re
from statistics import median
from uuid import NAMESPACE_URL, uuid5

from app.domain.document_register import layout_tables as geometry
from app.domain.document_register.cross_document import reconcile_documents

VERSION = 'packing_review_v4'
_NUMBER = re.compile(r'[0-9][0-9.,]*\Z', re.ASCII)
_LOT = re.compile(r'[A-Za-z0-9][A-Za-z0-9._/-]{0,127}\Z', re.ASCII)


def _footer_confidence(word):
    check = word.get('crop_check')
    return min(read['minimum_confidence'] for read in check['reads']) if check else word['confidence']


def _footer_kg(word):
    # validate_layout has checked both independent native reads and the exact
    # original crop binding. A kr/KT OCR glyph is never itself a kg synonym.
    return (word.get('crop_check', {}).get('kind') == 'unit'
            or geometry._token(word['text']) in {'kg', 'кг'})


def _packing_columns(words, header):
    """A repeated physical cell separator outranks a multiline header centre.

    Packaging is sometimes a spanning group header. Its centre is not the
    right edge of the preceding lot cell. Do not clip on one stray OCR glyph.
    """
    result = deepcopy(header)
    column = result['columns'].get('ref_lot')
    if column is None:
        return result
    label = column['header']
    separators = sorted([w for w in words if w['text'] == '|' and w['confidence'] >= 70
        and w['y'] > header['header_bottom'] and w['h'] >= w['w'] * 1.5
        and label['x'] + label['w'] < geometry._centrex(w) < column['right']],
        key=geometry._centrex)
    groups = []
    for word in separators:
        if groups and abs(geometry._centrex(word) - median(geometry._centrex(w) for w in groups[-1])) <= max(word['w'], 1) * 2:
            groups[-1].append(word)
        else:
            groups.append([word])
    boundaries = [median(geometry._centrex(w) for w in group) for group in groups
                  if len(group) >= 2 and max(w['y'] for w in group) - min(w['y'] for w in group) > max(w['h'] for w in group)]
    if len(boundaries) == 1:
        column['right'] = boundaries[0]
    return result


def _single_row_footer(words, header, anchor):
    """One final continuation row needs an explicit nearby total footer."""
    lower = anchor['y'] + anchor['h']
    upper = lower + anchor['h'] * 8
    labels = [w for w in words if geometry._token(w['text']) in {'pallets', 'паллеты', 'paletės'}
              and w['confidence'] >= 70 and lower < geometry._centrey(w) < upper]
    return bool(labels) and all(any(_NUMBER.fullmatch(w['text'])
        and geometry._in_column(w, header['columns'][field])
        and lower < geometry._centrey(w) < upper for w in words)
        for field in ('net_weight', 'gross_weight'))


def _sum(values):
    with localcontext() as ctx:
        ctx.prec = 40
        total = sum((Decimal(value) for value in values), Decimal(0))
        return format(total, 'f').rstrip('0').rstrip('.') if '.' in format(total, 'f') else str(total)


def analyze_packing(review, document, layout):
    """Return bounded review-only pallet candidates; never infer INV membership."""
    if type(document) is not dict or document.get('document_kind') != 'packing_list':
        raise ValueError('packing_document_kind_required')
    parsed = geometry.validate_layout(review, layout, source_sha256=document['source_sha256'])
    reconcile_documents(scope_id='packing-validation', source_fingerprint='0' * 64,
                        documents=[document], lines=[], required_fields=[])
    issues, rows, summaries, previous = [], [], [], None
    numeric_totals, format_rows = [], []
    footer_boundaries = {}

    def issue(code, **details):
        item = {'code': code, **details}
        if item not in issues:
            issues.append(item)

    def evidence(word):
        return {'document_id': document['document_id'], 'source_sha256': document['source_sha256'],
                **{key: word[key] for key in ('page', 'start', 'end')}, 'raw_value': word['text']}

    def observation(words, numeric_format=None, *, footer=False):
        words = sorted(words, key=lambda word: word['x'])
        a, b = min(word['start'] for word in words), max(word['end'] for word in words)
        raw = review['text'][a:b]
        token = ' '.join(word['text'] for word in words)
        value = geometry._number(token)
        if value is None and numeric_format == 'comma_decimal' and re.fullmatch(r'[0-9]{1,16},[0-9]{1,6}', token, re.ASCII):
            value = geometry._number(token.replace(',', '.'))
        elif value is None and numeric_format == 'comma_grouping' and re.fullmatch(r'[0-9]{1,3}(?:,[0-9]{3})+', token, re.ASCII):
            value = geometry._number(token.replace(',', ''))
        if value is None or len(raw) > 300 or raw.split() != [word['text'] for word in words]:
            return None
        result = {'value': value, 'evidence': {'document_id': document['document_id'],
            'source_sha256': document['source_sha256'], 'page': words[0]['page'],
            'start': a, 'end': b, 'raw_value': raw}}
        if footer and any('crop_check' in word for word in words):
            result['ocr_corroboration'] = [deepcopy(word['crop_check']) for word in words if 'crop_check' in word]
        return result

    def printed_numbers(words, header, anchors, pitch):
        """Independent printed footer observations; never infer kg from OCR."""
        last = anchors[-1]
        floor, ceiling = last['y'] + last['h'], last['y'] + pitch * 3
        labels = [w for w in words if geometry._token(w['text']) in {'pallets', 'паллеты', 'paletės'}
                  and w['confidence'] >= 70 and floor < geometry._centrey(w) < ceiling]
        found = []
        for label in labels:
            counts = [w for w in words if re.fullmatch(r'[0-9]{1,3}', w['text'], re.ASCII)
                and w['confidence'] >= 70 and floor < geometry._centrey(w) < ceiling
                and (abs(geometry._centrey(w) - geometry._centrey(label)) <= max(w['h'], label['h'])
                     and 0 <= label['x'] - w['x'] - w['w'] <= max(w['h'], label['h']) * 3
                     or abs(geometry._centrey(w) - geometry._centrey(label)) <= max(w['h'], label['h']) * 2
                     and abs(geometry._centrex(w) - geometry._centrex(label)) <= max(w['w'], label['w']) / 2)]
            if len(counts) != 1 or not 1 <= int(counts[0]['text']) <= 200:
                continue
            count = counts[0]
            cells = {field: [w for w in words if _NUMBER.fullmatch(w['text'])
                and geometry._in_column(w, header['columns'][field])
                and abs(geometry._centrey(w) - geometry._centrey(count)) <= max(w['h'], count['h'])]
                for field in ('net_weight', 'gross_weight')}
            if any(len(cell) != 1 for cell in cells.values()):
                continue
            # A clear pallet-count footer and two mass-column cells establish
            # a row boundary even when a total digit/unit is uncertain. This
            # does not promote the total to a fact or infer its numeric value.
            footer_boundaries.setdefault(count['page'], []).append(
                min(count['y'], *(cell[0]['y'] for cell in cells.values())))
            fields, positions = {}, []
            for field in ('net_weight', 'gross_weight'):
                candidates = cells[field]
                # Printed totals themselves must be unambiguous numbers. They
                # cannot be used to bootstrap their own comma interpretation.
                if len(candidates) != 1 or _footer_confidence(candidates[0]) < 70:
                    break
                value = observation(candidates, footer=True)
                if value is None:
                    break
                fields[field] = value
                positions.append(candidates[0]['y'])
            if len(fields) == 2:
                found.append({'page': count['page'], 'top': min(count['y'], *positions),
                    'package_count': {'value': int(count['text']), 'evidence': evidence(count), 'label_evidence': evidence(label)},
                    'fields': fields, 'mass_unit': None, 'requires_unit_review': True})
        return found[0] if len(found) == 1 else None

    def components(words, column, top, bottom):
        numeric = sorted([word for word in words if top <= geometry._centrey(word) < bottom
                          and geometry._in_column(word, column) and _NUMBER.fullmatch(word['text'])],
                         key=lambda word: (geometry._centrey(word), word['x']))
        groups = []
        for word in numeric:
            if groups and abs(geometry._centrey(word) - geometry._centrey(groups[-1][0])) <= max(word['h'], groups[-1][0]['h']) * .6:
                groups[-1].append(word)
            else:
                groups.append([word])
        if len(groups) > 10:
            raise ValueError('packing_component_limit')
        values = [observation(group) for group in groups]
        return groups, values

    for page in range(document['page_start'], document['page_end'] + 1):
        raw, size = parsed['words_by_page'].get(page), parsed['page_sizes'].get(page)
        if raw is None or size is None:
            issue('packing_page_missing', page=page); previous = None; continue
        choices = []
        for angle in (0, 90, 180, 270):
            words = geometry._rotate(raw, size, angle)
            width = size['height'] if angle in (90, 270) else size['width']
            for header in geometry._headers(words, width):
                anchors = geometry._primary_rows(words, header)
                if header['primary'] == 'ref_package' and anchors:
                    choices.append((angle, words, header, anchors, False))
        if not choices and previous and previous['page'] == page - 1:
            for angle in (0, 90, 180, 270):
                canonical = ((size['height'], size['width']) if angle in (90, 270)
                             else (size['width'], size['height']))
                if canonical != previous['canonical_size']:
                    continue
                words = geometry._rotate(raw, size, angle)
                header = deepcopy(previous['header']); header['header_bottom'] = -1
                anchors = geometry._primary_rows(words, header)
                if len(anchors) >= 2 or len(anchors) == 1 and _single_row_footer(words, header, anchors[0]):
                    choices.append((angle, words, header, anchors, True))
        if len(choices) != 1:
            issue('packing_header_ambiguous' if choices else 'packing_header_missing', page=page)
            previous = None; continue
        angle, words, header, anchors, carried = choices[0]
        header = _packing_columns(words, header)
        canonical = ((size['height'], size['width']) if angle in (90, 270)
                     else (size['width'], size['height']))
        previous = {'page': page, 'canonical_size': canonical, 'angle': angle, 'header': deepcopy(header)}
        distances = [b['y'] - a['y'] for a, b in zip(anchors, anchors[1:]) if b['y'] > a['y']]
        pitch = median(distances) if distances else max(anchors[0]['h'] * 3, 1)
        numeric_total = printed_numbers(words, header, anchors, pitch)
        if numeric_total:
            numeric_totals.append(numeric_total)
        # Summary mass+unit pairs must be in the same named mass column and
        # near one physical baseline below the last physical pallet anchor.
        summary_pairs = {}
        last = anchors[-1]
        for field in ('net_weight', 'gross_weight'):
            col = header['columns'][field]
            units = [word for word in words if _footer_kg(word)
                     and geometry._in_column(word, col)
                     and last['y'] + last['h'] < geometry._centrey(word) < last['y'] + pitch * 3]
            pairs = []
            for unit in units:
                candidates = [word for word in words if _NUMBER.fullmatch(word['text'])
                    and geometry._in_column(word, col) and word['x'] + word['w'] <= unit['x']
                    and 0 <= unit['x'] - word['x'] - word['w'] <= max(unit['h'], word['h']) * 3
                    and abs(geometry._centrey(word) - geometry._centrey(unit)) <= max(unit['h'], word['h'])]
                if len(candidates) == 1:
                    value = observation(candidates, footer=True)
                    if value:
                        pairs.append((value, unit, candidates[0]))
            if len(pairs) == 1:
                summary_pairs[field] = pairs[0]
            elif pairs:
                issue('packing_summary_ambiguous', page=page, field=field)
        summary = None
        if len(summary_pairs) == 2:
            net, gross = summary_pairs['net_weight'], summary_pairs['gross_weight']
            if abs(geometry._centrey(net[2]) - geometry._centrey(gross[2])) <= max(net[2]['h'], gross[2]['h']) * 2:
                summary_top = min(net[2]['y'], gross[2]['y'])
                summary = {'page': page, 'top': summary_top, 'package_count': None}
                for field, (value, unit, number) in summary_pairs.items():
                    summary[field] = {**value, 'unit_evidence': evidence(unit)}
                    if 'crop_check' in unit:
                        summary[field]['unit_corroboration'] = deepcopy(unit['crop_check'])
                    if min(_footer_confidence(unit), _footer_confidence(number)) < 70:
                        issue('packing_summary_low_confidence', page=page, field=field)
                labels = [word for word in words if geometry._token(word['text']) in {'pallets', 'паллеты', 'paletės'}
                          and summary_top - word['h'] <= geometry._centrey(word) <= summary_top + word['h'] * 5]
                counts = []
                for label in labels:
                    counts.extend(word for word in words if re.fullmatch(r'[0-9]{1,9}', word['text'], re.ASCII)
                        and abs(geometry._centrey(word) - summary_top) <= max(word['h'], label['h']) * 2
                        and abs(geometry._centrex(word) - geometry._centrex(label)) <= max(word['w'], label['w']) / 2)
                if len(counts) == 1:
                    summary['package_count'] = {'value': int(counts[0]['text']), 'evidence': evidence(counts[0]),
                                                'label_evidence': evidence(labels[0])}
                    if counts[0]['confidence'] < 70 or labels[0]['confidence'] < 70:
                        issue('packing_count_low_confidence', page=page)
                else:
                    issue('packing_count_missing_or_ambiguous', page=page)
                summaries.append(summary)
            else:
                issue('packing_summary_baselines_differ', page=page)
        # Missing physical anchors may not disappear merely because their mass
        # cell was unreadable. The explicit summary count is an additional gate.
        boundaries = footer_boundaries.get(page, [])
        ceiling = (summary['top'] if summary else numeric_total['top'] if numeric_total
                   else boundaries[0] if len(boundaries) == 1 else last['y'] + pitch * 1.25)
        candidates = [word for word in words if re.fullmatch(r'[0-9]{1,16}', word['text'], re.ASCII)
                      and geometry._in_column(word, header['columns']['ref_package'])
                      and header['header_bottom'] < word['y'] < ceiling]
        if {word['start'] for word in candidates} != {word['start'] for word in anchors}:
            issue('packing_unresolved_physical_row', page=page)
        for index, anchor in enumerate(anchors):
            top = anchor['y'] - anchor['h'] * .5
            bottom = anchors[index + 1]['y'] - anchors[index + 1]['h'] * .5 if index + 1 < len(anchors) else ceiling
            row_issues, fields = [], {}
            raw_fields = {}
            if index and top <= anchors[index - 1]['y'] + anchors[index - 1]['h'] * .5:
                row_issues.append('packing_row_overlap')
            lot_words = []
            if 'ref_lot' in header['columns']:
                lot_words = sorted([word for word in words if top <= geometry._centrey(word) < bottom
                    and geometry._in_column(word, header['columns']['ref_lot']) and _LOT.fullmatch(word['text'])],
                    key=lambda word: (geometry._centrey(word), word['x']))
            if len(lot_words) > 10:
                raise ValueError('packing_lot_limit')
            if any(word['confidence'] < 70 for word in lot_words):
                row_issues.append('packing_lot_low_confidence')
            for field in ('net_weight', 'gross_weight'):
                cell = [word for word in words if top <= geometry._centrey(word) < bottom
                        and geometry._in_column(word, header['columns'][field])]
                if any(not _NUMBER.fullmatch(word['text'])
                       and geometry._token(word['text']) not in {'kg', 'кг'}
                       and not (word['text'] in {'—', '–'} and word['h'] <= anchor['h'] * .25
                                and word['w'] >= word['h'] * 3)
                       and not re.fullmatch(r'[|\[\]{}_=:+\-.,;]*', word['text']) for word in cell):
                    row_issues.append('packing_cell_unexpected_text_' + field)
                groups, values = components(words, header['columns'][field], top, bottom)
                raw_fields[field] = groups
                if not values or any(value is None for value in values):
                    row_issues.append('packing_cell_missing_or_ambiguous_' + field)
                if any(word['confidence'] < 70 for group in groups for word in group):
                    row_issues.append('packing_cell_low_confidence_' + field)
                if len(groups) > 1:
                    # Multiline net is accepted only as explicit components
                    # aligned with each distinct lot subrow. Gross is never
                    # copied/summed over those components.
                    aligned = (field == 'net_weight' and len(groups) == len(lot_words)
                        and len(groups) <= 10 and len({word['text'] for word in lot_words}) == len(lot_words)
                        and all(abs(geometry._centrey(group[0]) - geometry._centrey(lot)) <= max(group[0]['h'], lot['h'])
                                for group, lot in zip(groups, lot_words)))
                    if not aligned:
                        row_issues.append('packing_multiline_unresolved_' + field)
                fields[field] = {'components': [value for value in values if value is not None],
                    'value': _sum([value['value'] for value in values]) if values and all(values)
                    and not any(code.endswith(field) for code in row_issues) else None}
            if anchor['confidence'] < 70:
                row_issues.append('packing_package_low_confidence')
            row = {'row_id': str(uuid5(NAMESPACE_URL, f"{document['source_sha256']}:{document['logical_document_id']}:{page}:{anchor['start']}")),
                'package_id': anchor['text'], 'page': page, 'package_evidence': evidence(anchor),
                'lots': [{'value': word['text'], 'evidence': evidence(word)} for word in lot_words],
                'net_components': fields['net_weight']['components'], 'gross_components': fields['gross_weight']['components'],
                'net_weight': fields['net_weight']['value'], 'gross_weight': fields['gross_weight']['value'],
                'mass_unit': None, 'issues': row_issues}
            if row['net_weight'] is not None and row['gross_weight'] is not None and Decimal(row['net_weight']) > Decimal(row['gross_weight']):
                row_issues.append('packing_gross_below_net')
            rows.append(row)
            format_rows.append((row, raw_fields))
            for code in row_issues:
                issue(code, page=page, package_id=row['package_id'])
            if len(rows) > 200:
                raise ValueError('packing_row_limit')
    if not rows:
        issue('packing_rows_missing')
    duplicate = len({row['package_id'] for row in rows}) != len(rows)
    if duplicate:
        issue('packing_duplicate_package_ids')
    # Resolve a column-wide notation only against a separate, explicit printed
    # total and complete physical pallet count. No likely-mass assumptions,
    # currency/unit inference or common numeric-parser changes are permitted.
    numeric_total = numeric_totals[0] if len(numeric_totals) == 1 else None
    profiles = {}
    if (numeric_total and not duplicate and numeric_total['package_count']['value'] == len(rows)
            and not any(i['code'] in {'packing_header_missing', 'packing_header_ambiguous',
                'packing_page_missing', 'packing_unresolved_physical_row', 'packing_row_overlap',
                'packing_package_low_confidence'} for i in issues)):
        for field in ('net_weight', 'gross_weight'):
            groups = [group for _, raw_fields in format_rows for group in raw_fields[field]]
            comma = [group[0]['text'] for group in groups if len(group) == 1 and ',' in group[0]['text']]
            if (len(comma) < 2 or len({len(v.split(',')[-1]) for v in comma}) != 1
                    or any(not raw_fields[field] for _, raw_fields in format_rows)
                    or any(w['confidence'] < 70 for group in groups for w in group)
                    or any(any(code.endswith(field) and code != 'packing_cell_missing_or_ambiguous_' + field
                               for code in row['issues']) for row, _ in format_rows)):
                continue
            alternatives = {}
            for name in ('comma_decimal', 'comma_grouping'):
                values = [observation(group, name) for group in groups]
                if all(values) and _sum([v['value'] for v in values]) == numeric_total['fields'][field]['value']:
                    alternatives[name] = values
            if len(alternatives) != 1:
                continue
            name = next(iter(alternatives))
            profiles[field] = {'format': name, 'authority': 'unique_column_format_matching_printed_total',
                'printed_total': deepcopy(numeric_total['fields'][field]),
                'package_count': deepcopy(numeric_total['package_count']), 'component_count': len(groups),
                'mass_unit_confirmed': False}
            for row, raw_fields in format_rows:
                values = [observation(group, name) for group in raw_fields[field]]
                row[('net' if field == 'net_weight' else 'gross') + '_components'] = values
                row[field] = _sum([v['value'] for v in values])
                code = 'packing_cell_missing_or_ambiguous_' + field
                row['issues'] = [v for v in row['issues'] if v != code]
                issues[:] = [v for v in issues if not (v['code'] == code
                    and v.get('page') == row['page'] and v.get('package_id') == row['package_id'])]
            for row, _ in format_rows:
                if (row['net_weight'] is not None and row['gross_weight'] is not None
                        and Decimal(row['net_weight']) > Decimal(row['gross_weight'])):
                    if 'packing_gross_below_net' not in row['issues']:
                        row['issues'].append('packing_gross_below_net')
                    issue('packing_gross_below_net', page=row['page'], package_id=row['package_id'])
    if len(summaries) != 1:
        issue('packing_summary_missing_or_ambiguous')
    summary = summaries[0] if len(summaries) == 1 else None
    totals = {'package_count': deepcopy(summary['package_count']) if summary else None, 'mass_unit': None}
    for field in ('net_weight', 'gross_weight'):
        complete = bool(rows) and not duplicate and all(row[field] is not None for row in rows)
        calculated = _sum([row[field] for row in rows]) if complete else None
        printed = deepcopy(summary[field]) if summary else None
        matches = calculated == printed['value'] if calculated is not None and printed else None
        totals[field] = {'printed': printed, 'calculated': calculated, 'matches': matches}
        if matches is False:
            issue('packing_total_mismatch', field=field)
    if totals['package_count'] and totals['package_count']['value'] != len(rows):
        issue('packing_count_mismatch')
    # A low-confidence explicit unit is shown as an observation, not trusted as
    # kg merely because header OCR looked like KT. Human review remains needed.
    if summary and not any(item['code'] in {'packing_summary_low_confidence', 'packing_summary_ambiguous'} for item in issues):
        totals['mass_unit'] = 'kg'
        for row in rows:
            row['mass_unit'] = 'kg'
    else:
        issue('packing_mass_unit_requires_review')
    # Different product headings need a separate assignment; descriptions must
    # never cause the whole packing document to be attached to one INV line.
    text = '\n'.join(review['text'][p['start']:p['end']] for p in review['pages']
                     if document['page_start'] <= p['page'] <= document['page_end'])
    if len(re.findall(r'(?m)(?:^|\n)\s*[0-9]{1,3}\.\s*[A-ZА-Я]', text)) > 1:
        issue('packing_multiple_product_sections_require_review')
    result = {'scope': 'packing_review', 'contract_version': 1, 'analyzer_version': VERSION,
        **{key: deepcopy(document[key]) for key in ('logical_document_id', 'document_id', 'source_sha256', 'page_start', 'page_end')},
        'rows': rows, 'totals': totals, 'issues': issues,
        'printed_total_observation': numeric_total, 'numeric_profiles': profiles,
        'ready_for_operator_assignment': not issues and bool(rows),
        'requires_review': True, 'can_apply': False, 'can_send': False}
    result['review_fingerprint'] = hashlib.sha256(json.dumps(result, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()).hexdigest()
    return result
