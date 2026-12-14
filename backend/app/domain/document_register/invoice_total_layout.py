"""Printed goods-subtotal proposals from the invoice's authenticated geometry.

Grand totals are never substitutes for missing goods totals. A medium-confidence
printed goods total may be corroborated, but all values remain human-review
proposals; there is no write, approval, unit-price calculation or submission.
"""
from copy import deepcopy
from decimal import Decimal, localcontext
import re

from app.domain.document_register.layout_tables import validate_layout, _rotate, _centrey
from app.domain.document_register.cross_document import reconcile_documents

VERSION = 'invoice_total_layout_v2'
_NUMERIC = re.compile(r'[0-9][0-9.,]*\Z', re.ASCII)
_CURRENCY = re.compile(r'[A-Z]{3}\Z', re.ASCII)
_ADJUSTMENTS = {'freight', 'shipping', 'insurance', 'discount', 'handling', 'tax', 'surcharge'}
_EXCLUDED = {'vat', 'grand', 'payable', 'packaging', 'tare', 'netto', 'weight', 'subtotal'}


def extract_invoice_totals(review, document, layout, *, invoice_lines=None):
    """Return source-cited fields only when printed goods-total semantics hold.

    ``blocked`` means a detected ambiguity/conflict, not mere missing layout.
    The caller can therefore preserve independently valid text observations.
    Structural validation raises ValueError instead of accepting fabricated
    offsets, duplicate word boxes, another source or another logical segment.
    """
    # Local import permits invoice_layout to call us after its row extraction.
    from app.domain.document_register.invoice_layout import _headers, number_candidates
    parsed = validate_layout(review, layout, source_sha256=document['source_sha256'])
    reconcile_documents(scope_id='invoice-total-layout-validation', source_fingerprint='0' * 64,
                        documents=[document], lines=invoice_lines or [], required_fields=[])
    if document['document_kind'] != 'invoice':
        raise ValueError('invoice_total_kind_invalid')
    result = {'fields': {}, 'warnings': [], 'candidates': [], 'blocked': False,
              'analyzer_version': VERSION, 'requires_review': True, 'can_apply': False, 'can_send': False}

    def warning(code, page=None, **details):
        item = {'code': code, **({'page': page} if page is not None else {}), **details}
        if item not in result['warnings']:
            result['warnings'].append(item)

    def evidence(word, start=None, end=None):
        a = word['start'] if start is None else start
        b = word['end'] if end is None else end
        return {'document_id': document['document_id'], 'source_sha256': document['source_sha256'],
                'page': word['page'], 'start': a, 'end': b, 'raw_value': review['text'][a:b]}

    def parts(word):
        return [(match.group(), word['start'] + match.start(), word['start'] + match.end())
                for match in re.finditer(r'[A-Za-z]+', word['text'], re.ASCII)]

    def labels(band):
        return {part.lower() for word in band for part, _, _ in parts(word)}

    def currency(band):
        found = [(part, word, a, b) for word in band for part, a, b in parts(word)
                 if _CURRENCY.fullmatch(part) and part != 'VAT']
        if len(found) != 1:
            return None
        value, word, a, b = found[0]
        if word['confidence'] < 70:
            return None
        return {'value': value, 'evidence': evidence(word, a, b)}

    def band_at(words, anchor):
        return [word for word in words if abs(_centrey(word) - _centrey(anchor))
                <= max(word['h'], anchor['h']) * .65]

    def candidate(words, anchor, header, *, grand=False):
        band = band_at(words, anchor)
        names = labels(band)
        required = {'grand', 'total'} if grand else {'total', 'amount'}
        if not required <= names or (not grand and names & _EXCLUDED):
            return None
        if grand and names & {'vat', 'packaging', 'tare', 'payable'}:
            return None
        if names & _ADJUSTMENTS:
            return {'invalid': 'invoice_total_non_goods_scope', 'page': anchor['page']}
        tokens = [(word, part.lower()) for word in band for part, _, _ in parts(word)]
        if any(sum(part == label for _, part in tokens) != 1 for label in required):
            return {'invalid': 'invoice_total_duplicate_label', 'page': anchor['page']}
        label_words = [word for word in band if labels([word]) & required]
        if any(word['confidence'] < 70 for word in label_words):
            warning('invoice_total_label_low_confidence', anchor['page'])
            return None
        cur = currency(band)
        if cur is None:
            currencies = [part for word in band for part, _, _ in parts(word)
                          if _CURRENCY.fullmatch(part) and part != 'VAT']
            if len(currencies) > 1:
                return {'invalid': 'invoice_total_currency_ambiguous', 'page': anchor['page']}
            warning('invoice_total_currency_unavailable', anchor['page'])
            return None
        left = header['columns']['line_amount'][0]
        numbers = [word for word in band if word['x'] + word['w'] / 2 >= left
                   and _NUMERIC.fullmatch(word['text'])]
        if len(numbers) != 1:
            return {'invalid': 'invoice_total_amount_cell_ambiguous', 'page': anchor['page']}
        number = numbers[0]
        if any(word['x'] >= number['x'] for word in label_words):
            return None
        order = ['grand', 'total'] if grand else ['total', 'amount']
        ordered_labels = [next(word for word in band if label in labels([word])) for label in order]
        currency_word = next(word for word in band
                             if word['start'] <= cur['evidence']['start'] < word['end'])
        if (ordered_labels[0]['x'] >= ordered_labels[1]['x']
                or currency_word['x'] < ordered_labels[-1]['x']
                or currency_word['x'] + currency_word['w'] > number['x']):
            return {'invalid': 'invoice_total_label_order_invalid', 'page': anchor['page']}
        choices = number_candidates(number['text'])
        if len(choices) != 1:
            return {'invalid': 'invoice_total_number_ambiguous', 'page': anchor['page'], 'evidence': evidence(number)}
        return {'value': choices[0], 'currency': cur['value'], 'evidence': evidence(number),
                'currency_evidence': cur['evidence'], 'label_evidence': [evidence(word) for word in label_words],
                'confidence': number['confidence'], 'corroborating_evidence': [],
                '_word': number, '_header': header, '_words': words, '_grand': grand}

    def line_sum_matches(item):
        lines = invoice_lines or []
        if not lines or len(lines) > 200:
            return False
        selected, spans, item_spans = [], set(), set()
        item_left, item_right = item['_header']['columns']['item']
        item_words = [word for word in item['_words']
                      if item['_header']['bottom'] <= word['y'] < item['_word']['y']
                      and item_left <= word['x'] + word['w'] / 2 < item_right]
        # An unreadable amount does not make its commercial item disappear.
        # Every physical item cell must be represented by one cited row before
        # the sum can corroborate a medium-confidence printed total. Unknown,
        # split or low-confidence item cells make completeness unprovable.
        if (len(item_words) != len(lines) or any(word['confidence'] < 70
                or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/-]{0,127}', word['text'], re.ASCII)
                for word in item_words)):
            return False
        for row in lines:
            field = row.get('fields', {}).get('line_amount')
            if row.get('logical_document_id') != document['logical_document_id'] or not field:
                return False
            citation = field['evidence']
            if (citation['document_id'] != document['document_id']
                    or citation['source_sha256'] != document['source_sha256']
                    or citation['page'] != item['evidence']['page']
                    or review['text'][citation['start']:citation['end']] != citation['raw_value']):
                return False
            choices = number_candidates(citation['raw_value'])
            if len(choices) != 1 or choices[0] != field['value']:
                return False
            matched = [word for word in item['_words'] if word['start'] == citation['start'] and word['end'] == citation['end']]
            if len(matched) != 1 or matched[0]['confidence'] < 70:
                return False
            word = matched[0]
            if not item['_header']['bottom'] <= word['y'] < item['_word']['y']:
                return False
            if (word['start'], word['end']) in spans:
                return False
            references = [ref for ref in row.get('references', []) if ref['kind'] == 'item']
            if len(references) != 1:
                return False
            ref = references[0]
            ref_source = ref['evidence']
            anchors = [anchor for anchor in item_words
                       if anchor['start'] == ref_source['start'] and anchor['end'] == ref_source['end']]
            if (len(anchors) != 1 or ref_source['document_id'] != document['document_id']
                    or ref_source['source_sha256'] != document['source_sha256']
                    or ref_source['page'] != item['evidence']['page']
                    or ref_source['raw_value'] != anchors[0]['text'] or ref['value'] != anchors[0]['text']
                    or abs(_centrey(anchors[0]) - _centrey(word)) > max(anchors[0]['h'], word['h']) * .8
                    or (ref_source['start'], ref_source['end']) in item_spans):
                return False
            item_spans.add((ref_source['start'], ref_source['end']))
            spans.add((word['start'], word['end']))
            selected.append(Decimal(choices[0]))
        amount_left = item['_header']['columns']['line_amount'][0]
        all_amounts = [word for word in item['_words']
                       if item['_header']['bottom'] <= word['y'] < item['_word']['y']
                       and word['x'] + word['w'] / 2 >= amount_left and _NUMERIC.fullmatch(word['text'])]
        if {(word['start'], word['end']) for word in all_amounts} != spans:
            return False
        if {(word['start'], word['end']) for word in item_words} != item_spans:
            return False
        with localcontext() as context:
            context.prec = 40
            return sum(selected, Decimal(0)) == Decimal(item['value'])

    def noncommercial_continuation(page, raw, size, supported):
        """One explicitly identified signature-only continuation, not lost goods.

        A missing table header normally blocks document-scope promotion. The
        only exception is a two-page invoice with the same own invoice ID,
        an explicit Continue from page 1 marker, no commercial/charge/total
        labels and no numeric cells in the original amount-column region.
        """
        from app.domain.document_register.candidates import _OWN_NUMBERS, _INVOICE_CONTINUATION_FROM
        if (document['page_end']!=document['page_start']+1 or page!=document['page_end']
                or document['page_start'] not in supported): return None
        base_words,header,base_size=supported[document['page_start']]
        if size['width']!=base_size['width'] or size['height']!=base_size['height']:return None
        def page_body(number):
            info=review['pages'][number-1]
            return review['text'][info['start']:info['end']]
        body=page_body(page);base=page_body(document['page_start'])
        ids=[list(_OWN_NUMBERS['invoice'].finditer(value)) for value in (base,body)]
        if any(len(values)!=1 for values in ids):return None
        canonical=lambda match:re.sub(r'\s+','',match.group('value')).casefold()
        if canonical(ids[0][0])!=canonical(ids[1][0]):return None
        markers=list(_INVOICE_CONTINUATION_FROM.finditer(body))
        if len(markers)!=1 or markers[0].group('from_page')!='1':return None
        # A legal citation such as "VAT law item 41" is not a commercial
        # item-table label. Every other commercial/charge keyword still blocks.
        commercial_text=re.sub(r'\blaw[ \t]+item[ \t]+[0-9]+\b','',body,flags=re.I)
        if re.search(r'\b(?:ITEM|QTY|QUANTITY|AMOUNT|PRICE|TOTAL|SUBTOTAL|GRAND|FREIGHT|SHIPPING|INSURANCE|DISCOUNT|HANDLING|SURCHARGE)\b',commercial_text,re.I):return None
        # The header orientation must be the ordinary same-page portrait
        # geometry; no cross-orientation projection of amount columns.
        if any(w['x']!=w['left'] or w['y']!=w['top'] for w in base_words):return None
        left=header['columns']['line_amount'][0]
        if any(w['left']+w['width']/2>=left and _NUMERIC.fullmatch(w['text']) for w in raw):return None
        offset=review['pages'][page-1]['start']
        marker=markers[0];identity=ids[1][0]
        return {'invoice_identity':{'document_id':document['document_id'],'source_sha256':document['source_sha256'],
            'page':page,'start':offset+identity.start('value'),'end':offset+identity.end('value'),
            'raw_value':identity.group('value')},
            'continuation_marker':{'document_id':document['document_id'],'source_sha256':document['source_sha256'],
            'page':page,'start':offset+marker.start(),'end':offset+marker.end(),'raw_value':marker.group()},
            'amount_column_left':left}

    goods, grands, supported = [], [], {}
    for page in range(document['page_start'], document['page_end'] + 1):
        raw, size = parsed['words_by_page'].get(page), parsed['page_sizes'].get(page)
        if not raw or size is None:
            warning('invoice_total_page_unavailable', page)
            continue
        options = []
        for angle in (0, 90, 180, 270):
            words = _rotate(raw, size, angle)
            for header in _headers(words):
                options.append((words, header))
        if len(options) != 1:
            witness=noncommercial_continuation(page,raw,size,supported) if not options else None
            if witness is not None:
                warning('invoice_total_noncommercial_continuation',page,evidence=witness)
                continue
            warning('invoice_total_header_ambiguous' if options else 'invoice_total_header_unavailable', page)
            continue
        words, header = options[0]
        supported[page]=(words,header,size)
        page_goods, page_grands = [], []
        for anchor in words:
            if anchor['y'] <= header['bottom'] or not any(part.lower() == 'total' for part, _, _ in parts(anchor)):
                continue
            band = band_at(words, anchor)
            grand = 'grand' in labels(band)
            item = candidate(words, anchor, header, grand=grand)
            if item is None:
                continue
            if 'invalid' in item:
                result['blocked'] = True
                warning(item['invalid'], page, **({'evidence': item['evidence']} if 'evidence' in item else {}))
                continue
            (page_grands if grand else page_goods).append(item)
        for item in page_goods:
            before = [word for word in words if header['bottom'] < word['y'] < item['_word']['y']]
            if any(labels([word]) & (_ADJUSTMENTS | {'vat', 'packaging', 'tare', 'netto', 'weight', 'grand'}) for word in before):
                warning('invoice_total_non_goods_scope', page)
                result['blocked'] = True
                continue
            # At least one printed commercial amount must precede the total;
            # a footer/table with coincidental labels alone establishes nothing.
            amount_left = header['columns']['line_amount'][0]
            if not any(word['x'] + word['w'] / 2 >= amount_left and _NUMERIC.fullmatch(word['text']) for word in before):
                warning('invoice_total_commercial_rows_unavailable', page)
                continue
            goods.append(item)
        grands.extend(page_grands)
    # Repeated candidates are not silently deduplicated, including same value.
    if len(goods) > 1:
        result['blocked'] = True
        warning('invoice_total_multiple_candidates')
    if goods and any(item['code'] in {'invoice_total_page_unavailable',
            'invoice_total_header_unavailable', 'invoice_total_header_ambiguous'} for item in result['warnings']):
        result['blocked'] = True
        warning('invoice_total_document_scope_incomplete')
    if goods and len({item['currency'] for item in goods + grands}) > 1:
        result['blocked'] = True
        warning('invoice_total_multiple_currencies')
    if goods and len(goods) == 1 and not result['blocked']:
        item = goods[0]
        accepted = item['confidence'] >= 70
        if 50 <= item['confidence'] < 70:
            matching = [other for other in grands if other['confidence'] >= 70
                        and other['currency'] == item['currency'] and other['value'] == item['value']
                        and other['evidence']['start'] != item['evidence']['start']]
            if len(grands) == 1 and len(matching) == 1 and line_sum_matches(item):
                accepted = True
                item['corroborating_evidence'] = [deepcopy(matching[0]['evidence'])]
                warning('invoice_total_low_confidence_corroborated', item['evidence']['page'],
                        evidence=deepcopy(item['evidence']), corroborating_evidence=deepcopy(item['corroborating_evidence']))
        if not accepted:
            warning('invoice_total_amount_low_confidence', item['evidence']['page'])
        if accepted:
            supplied = document.get('fields', {})
            for field, value in [('total_amount', item['value']), ('currency', item['currency'])]:
                existing = supplied.get(field, {}).get('value')
                if existing is not None:
                    normalized = number_candidates(str(existing)) if field == 'total_amount' else [existing]
                    if normalized != [value]:
                        result['blocked'] = True
                        warning('invoice_total_existing_field_conflict', item['evidence']['page'], field=field)
            if not result['blocked']:
                result['fields'] = {'total_amount': {'value': item['value'], 'evidence': deepcopy(item['evidence'])},
                                    'currency': {'value': item['currency'], 'evidence': deepcopy(item['currency_evidence'])}}
    result['candidates'] = [{key: deepcopy(value) for key, value in item.items() if not key.startswith('_')}
                            for item in goods[:200]]
    if len(goods) > 200 or len(grands) > 200:
        raise ValueError('invoice_total_candidate_limit')
    return result
