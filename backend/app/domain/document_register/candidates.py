"""Bounded deterministic proposals from server-validated OCR page evidence.

Offsets are Python Unicode code-point offsets into the *unchanged* full text.
This module never establishes ownership, scan status or trusted business data.
The caller must validate the original/review SHA and attach source identity.
"""
from datetime import date
import re

ANALYZER_VERSION = "label_rules_v11"


def _rx(pattern):
    return re.compile(pattern, re.IGNORECASE | re.MULTILINE)


_HEADINGS = (
    ("statement", _rx(r"^[ \t]*(?:PAŽYMA\b|СПРАВКА\b|ATTESTATION\b)")),
    ("letter", _rx(r"^[ \t]*(?:RAŠTAS\b|LETTER\b|ПИСЬМО\b)")),
    ("awb", _rx(r"^[ \t]*(?:AIR[ \t]+WAYBILL\b|AIR[ \t]+CONSIGNMENT[ \t]+NOTE\b|AWB[ \t]*(?:$|[:#])|ORO[ \t]+VAŽTARAŠTIS\b)")),
    ("cmr", _rx(r"^[ \t]*(?:CMR[ \t]*$|INTERNATIONAL CONSIGNMENT NOTE\b|МЕЖДУНАРОДНАЯ ТОВАРНО.ТРАНСПОРТНАЯ НАКЛАДНАЯ\b)|\bINTERNATIONAL WAYBILL\b")),
    ("proforma_invoice", _rx(r"^[ \t]*(?:PRO[ -]?FORMA(?:[ \t]+INVOICE)?\b|IŠANKSTINĖ[ \t]+SĄSKAITA(?:[ \t]+FAKTŪRA)?\b|СЧ[ЕЁ]Т[ -]ПРОФОРМА\b|ПРОФОРМА\b)")),
    ("invoice", _rx(r"^[ \t]*(?:(?:COMMERCIAL\s+)?INVOICE\b|INV(?=\s*(?:$|[:№#]))|SĄSKAITA(?:\s+FAKTŪRA)?\b|СЧ[ЕЁ]Т[ -]ФАКТУРА\b|ИНВОЙС\b)")),
    ("packing_list", _rx(r"^[ \t]*(?:PACKING LIST\b|ĮPAKAVIMO LAPAS\b|УПАКОВОЧНЫЙ ЛИСТ\b|ПАКУВАЛЬНИЙ ЛИСТ\b)")),
    ("quality_certificate", _rx(r"^[ \t]*(?:QUALITY CERTIFICATE\b|CERTIFICATE OF QUALITY\b|KOKYBĖS SERTIFIKATAS\b|СЕРТИФИКАТ КАЧЕСТВА\b)")),
    ("origin_certificate", _rx(r"^[ \t]*(?:CERTIFICATE OF ORIGIN\b|KILMĖS SERTIFIKATAS\b|СЕРТИФИКАТ ПРОИСХОЖДЕНИЯ\b)")),
    ("veterinary_certificate", _rx(r"^[ \t]*(?:(?:(?:EXPORT|TRANSIT)\s+)?VETERINARY (?:HEALTH )?CERTIFICATE\b|(?:EKSPORTO\s+|TRANZITO\s+)?VETERINARINIS SERTIFIKATAS\b|(?:ЭКСПОРТНЫЙ\s+|ТРАНЗИТНЫЙ\s+)?ВЕТЕРИНАРНЫЙ СЕРТИФИКАТ\b)|\bVETERINARY (?:HEALTH )?CERTIFICATE FOR (?:PRODUCTS|POULTRY)\b")),
)
_CONTINUATION = _rx(r"^[ \t]*(?:CONTINUED|TĘSINYS|ПРОДОЛЖЕНИЕ)\b|\b(?:PAGE|PUSLAPIS|СТРАНИЦА)\s+(\d{1,2})\s*(?:OF|IŠ|ИЗ|/)\s*(\d{1,2})\b")
_INVOICE_CONTINUATION_FROM = _rx(r'^[ \t]*CONTINUE(?:D)?[ \t]+FROM[ \t]+PAGE[ \t]+(?P<from_page>[1-9][0-9]?)\b')
_PURPOSE = {
    "export": _rx(r"\b(?:EXPORT|EXPORTED FROM|EKSPORTO|EKSPORTUOJAM\w*|ЭКСПОРТНЫЙ|ДЛЯ ЭКСПОРТА)\b"),
    "transit": _rx(r"\b(?:TRANSIT|TRANZITO|ТРАНЗИТНЫЙ|ДЛЯ ТРАНЗИТА)\b"),
}
_NUMBER = _rx(r"(?:\b(?:DOCUMENT|CERTIFICATE|INVOICE|CMR|PACKING LIST)\s+(?:NO\.?|NUMBER)|\b(?:DOKUMENTO|SERTIFIKATO|SĄSKAITOS)\s+(?:NR\.?|NUMERIS)|\b(?:НОМЕР|СЕРТИФИКАТ|ИНВОЙС|СЧ[ЕЁ]Т-ФАКТУРА)\s*(?:№|НОМЕР)|^[ \t]*(?:NO\.?|NR\.?|№))\s*[:#]?\s*(?P<value>[\w][\w./\-]{0,79})(?=$|\s|[,;])")
_DATE = _rx(r"(?:\bDATE OF ISSUE|\bISSUE DATE|\bISSUED ON|\bIŠDAVIMO DATA|\bДАТА ВЫДАЧИ(?:[ \t]+ДОКУМЕНТА)?)\s*[:\-]?\s*(?P<value>\d{4}[-./]\d{1,2}[-./]\d{1,2}|\d{1,2}[-./]\d{1,2}[-./]\d{4})(?!\d)")
_ISSUER = _rx(r"(?:^|\n)[ \t]*(?:ISSUED BY|ISSUER|IŠDAVĖJAS|ВЫДАН КЕМ|ОРГАН ВЫДАЧИ)\s*:\s*(?P<value>[^\r\n]{1,200})")
# A missing value must not consume the next line's heading or field label.
_NUMBER = _rx(_NUMBER.pattern.replace(r"\s", "[ \\t]"))
_DATE = _rx(_DATE.pattern.replace(r"\s", "[ \\t]"))
_ISSUER = _rx(_ISSUER.pattern.replace(r"\s", "[ \\t]") + r"(?=\r?$)")
_NUMBER = _rx(_NUMBER.pattern.replace(r'NO\.?|NR\.?|№',r'NO(?:\.|(?=[ \t:#]))|NR(?:\.|(?=[ \t:#]))|№'))
_OWN_NUMBERS = {
    'proforma_invoice': _rx(r'^[ \t]*(?:PRO[ -]?FORMA(?:[ \t]+INVOICE)?|IŠANKSTINĖ[ \t]+SĄSKAITA(?:[ \t]+FAKTŪRA)?|СЧ[ЕЁ]Т[ -]ПРОФОРМА|ПРОФОРМА)[ \t]+(?:NO(?:\.|(?=[ \t:]))|NUMBER(?=[ \t:])|NR(?:\.|(?=[ \t:]))|№)[ \t:]*(?P<value>[A-Z0-9][\w./-]{0,79})(?![\w./-])'),
    'invoice': _rx(r'^[ \t]*INVOICE[ \t]+(?P<value>[A-Z]{1,8}[ \t]+(?:No|Nr)\.?[ \t:]*[0-9][\w./-]{0,60})(?![\w./-])'),
    'packing_list': _rx(r'^[ \t]*(?:УПАКОВОЧНЫЙ ЛИСТ|PACKING LIST)[ \t]+(?:N[oо]|[НH][оo]|№)\.?[ \t:]*(?P<value>[0-9][\w./-]{0,60})(?![\w./-])'),
    'veterinary_certificate': _rx(r'(?<!\w)(?P<value>[A-Z]{2}[ \t]*[0-9]{6,10}[ \t]*/[ \t]*[A-Z]{2,6}[0-9]{6,12})(?!\w)'),
}
# Contextual dates remain proposals. In particular, a loading/expiry/payment
# date is never used as a document issue date merely because it is nearby.
_DATE_TOKEN = r'(?:[0-9]{4}(?:[-./]|[ \t]+)[0-9]{1,2}(?:[-./]|[ \t]+)[0-9]{1,2}|[0-9]{1,2}[-./][0-9]{1,2}[-./][0-9]{4})(?![0-9])'
_HEADER_DATE = _rx(r'^[ \t]*DATE[ \t]*:[ \t]*(?P<value>' + _DATE_TOKEN + r')')
_INLINE_HEADER_DATE = _rx(r'\bDATE[ \t]*:[ \t]*(?P<value>' + _DATE_TOKEN + r')')
_CMR_EXECUTION_DATE = _rx(r'^[ \t]*21[ \t.,:|]+[^\r\n]{0,100}?(?<![0-9])(?P<value>' + _DATE_TOKEN + r')')
_SIGNED_DATE = _rx(r'\b(?:TAR[Iİ]H[ \t]*/[ \t]*DATE[ \t]*/[ \t]*DATA|DATE|DATA)[ \t]*:?[ \t]*(?P<value>' + _DATE_TOKEN + r')')
_OTHER_DATE_ROLE = _rx(r'\b(?:LOADING|EXPIRY|EXPIRATION|PAYMENT|PRODUCTION|DEPARTURE|BATCH|DELIVERY)[ \t]+DATE\b|\b(?:ДАТА ЗАГРУЗКИ|ДАТА ПРОИЗВОДСТВА|ГОДЕН ДО)\b')
_INVOICE_HEADLINE_LIMIT = 6000
_FINANCIAL_CONTEXT_LIMIT = 8000
_INVOICE_REFERENCE_LINE = _rx(r'^[ \t]*INVOICE[ \t]+(?:NO(?:\.|(?=[ \t:]))|NUMBER(?=[ \t:])|NR(?:\.|(?=[ \t:])))'
                            r'[ \t:]*[A-Z0-9][^\r\n]*$')
_CURRENCY_LINE = _rx(r'^[ \t]*CURRENCY(?:[ \t]*:[ \t]*|[ \t]+)[A-Z]{3}[ \t]*\r?$')
_TOTAL_LINE = _rx(r'^[ \t]*(?:TOTAL[ \t]+(?:AMOUNT|VALUE)|GRAND[ \t]+TOTAL|AMOUNT[ \t]+DUE)'
                  r'(?:[ \t]*[,(:]?[ \t]*[A-Z]{3}\)?)?[ \t]*:?[ \t]*'
                  r'[0-9][0-9., \u00a0]{0,40}(?:[ \t]*[A-Z]{3})?[ \t]*\r?$')
_QUALITY_REFERENCE_LINE = _rx(r'^[ \t]*(?:QUALITY CERTIFICATE|CERTIFICATE OF QUALITY)[ \t]+'
    r'(?:NO\.?|NUMBER|NR\.?|№)[ \t:]*[A-Z0-9][\w./ -]{0,79}[ \t]*$')
_QUALITY_OWN_CONTENT = _rx(r'\b(?:WE[ \t]+CERTIFY|CERTIFIES?[ \t]+THAT|QUALITY[ \t]+(?:REQUIREMENTS|SPECIFICATIONS)'
    r'|(?:FAT|MOISTURE|PROTEIN)[ \t]+CONTENT|MICROBIOLOGICAL|ORGANOLEPTIC)\b')
# Origin certificate letterheads are proposals, never an inferred participant
# role. Require a legal-entity line, an address and contact details before the
# certificate's own title; an explicitly labelled issuer has priority.
_LEGAL_LETTERHEAD = _rx(r'^[ \t]*(?P<value>(?:JOINT[ \t]+STOCK[ \t]+COMPANY|PUBLIC[ \t]+LIMITED[ \t]+COMPANY'
    r'|UŽDAROJI[ \t]+AKCINĖ[ \t]+BENDROVĖ|AKCINĖ[ \t]+BENDROVĖ|UAB|AB'
    r'|АКЦИОНЕРНОЕ[ \t]+ОБЩЕСТВО|АО|ЗАО|ООО)[ \t]+[^\r\n:]{3,160})[ \t]*\r?$')
_PARTICIPANT_LABEL = _rx(r'^[ \t]*(?:RECIPIENT|CONSIGNEE|BUYER|MANUFACTURER|PRODUCER|SUPPLIER|SHIPPER|CARRIER'
    r'|GAVĖJAS|PIRKĖJAS|GAMINTOJAS|SIUNTĖJAS|VEŽĖJAS|ГРУЗОПОЛУЧАТЕЛЬ|ПОЛУЧАТЕЛЬ|ПОКУПАТЕЛЬ'
    r'|ПРОИЗВОДИТЕЛЬ|ИЗГОТОВИТЕЛЬ|ГРУЗООТПРАВИТЕЛЬ|ПЕРЕВОЗЧИК)\b')
_CONTACT_EMAIL = _rx(r'^[ \t]*(?:E-?MAIL|EL\.?[ \t]*PAŠTAS)[ \t]*:[ \t]*[^\s@]+@[^\s@]+')
_CONTACT_PHONE = _rx(r'^[ \t]*(?:TEL\.?|TELEPHONE|TELEFONAS|ТЕЛ\.?)[ \t]*:[ \t]*\+?[0-9][0-9 ()-]{4,30}')
_LOADING_LABEL = _rx(r'^[ \t]*(?P<label>LOADING[ \t]+DATE|DATE[ \t]+OF[ \t]+LOADING|PAKROVIMO[ \t]+DATA|ДАТА[ \t]+ЗАГРУЗКИ)[ \t]*:?[ \t]*')
_ISSUE_LABEL = _rx(r'\b(?:DATE[ \t]+OF[ \t]+ISSUE|ISSUE[ \t]+DATE|ISSUED[ \t]+ON|IŠDAVIMO[ \t]+DATA|ДАТА[ \t]+ВЫДАЧИ)\b')
_FULL_DATE = _rx(r'(?<![\w./-])(?P<value>' + _DATE_TOKEN + r')(?![\w./-])')


def _foreign_reference(body, start, kind):
    prefix = body[body.rfind('\n', 0, start) + 1:start]
    if _rx(r'\b(?:ACCOMPANYING|REFERENCED|ATTACHED|SUPPORTING|REFERENCE TO)\b').search(prefix):
        return True
    labels = {
        'proforma_invoice': r'\b(?:PRO[ -]?FORMA|IŠANKSTINĖ[ \t]+SĄSKAITA|ПРОФОРМА)\b',
        'invoice': r'\b(?:INVOICE|SĄSKAITOS|ИНВОЙС|СЧ[ЕЁ]Т-ФАКТУРА)\b',
        'cmr': r'\bCMR\b',
        'packing_list': r'\b(?:PACKING LIST|УПАКОВОЧНЫЙ ЛИСТ)\b',
        'quality_certificate': r'\b(?:QUALITY|КАЧЕСТВА)\b',
        'origin_certificate': r'\b(?:ORIGIN|ПРОИСХОЖДЕНИЯ)\b',
        'veterinary_certificate': r'\b(?:VETERINARY|ВЕТЕРИНАРНЫЙ)\b',
    }
    return any(value != kind and not (kind == 'proforma_invoice' and value == 'invoice')
               and _rx(pattern).search(prefix) for value, pattern in labels.items())


def _line(body, start):
    begin = body.rfind('\n', 0, start) + 1
    end = body.find('\n', start)
    return body[begin:end if end != -1 else len(body)].rstrip('\r')


def _invoice_financial_context(body):
    region = body[:_FINANCIAL_CONTEXT_LIMIT]
    table = any(len(line) <= 600 and _rx(r'\b(?:QTY|QUANTITY)\b').search(line)
        and _rx(r'\bPRICE\b').search(line) and _rx(r'\b(?:AMOUNT|VALUE)\b').search(line)
        for line in region.splitlines()[:200])
    return sum((bool(_CURRENCY_LINE.search(region)), bool(_TOTAL_LINE.search(region)), table)) >= 2


def _own_invoice_headline(body, match):
    number = _OWN_NUMBERS['invoice'].match(body, match.start())
    return bool(number or _rx(r'^[ \t]*(?:COMMERCIAL[ \t]+)?INVOICE[ \t]*$').fullmatch(_line(body, match.start())))


def _quality_has_own_context(body, match, invoices):
    # Do not attribute the invoice's later Date/financial table to a referenced
    # certificate. Independent quality-form content still preserves ambiguity.
    end = min([len(body), match.end() + 600] + [invoice.start() for invoice in invoices if invoice.start() > match.start()])
    if _QUALITY_OWN_CONTENT.search(body[match.end():end]):
        return True
    before = body[max(0, match.start() - 300):match.start()]
    after = body[match.end():end]
    for region in (before, after):
        for date_match in _HEADER_DATE.finditer(region):
            preceding = region[:date_match.start()].rstrip('\r\n').rsplit('\n', 1)[-1]
            if not _OTHER_DATE_ROLE.search(preceding + ' ' + date_match.group(0)):
                return True
    return False


def _page_headings(body):
    finance = _invoice_financial_context(body)
    headings = []
    for kind, pattern in _HEADINGS:
        limit = _INVOICE_HEADLINE_LIMIT if kind == 'invoice' else 2000 if kind == 'veterinary_certificate' else 800
        for match in pattern.finditer(body, 0, limit):
            if kind == 'invoice':
                if _INVOICE_REFERENCE_LINE.fullmatch(_line(body, match.start())):
                    continue
                if match.start() >= 800 and not (finance and _own_invoice_headline(body, match)):
                    continue
            if kind == 'veterinary_certificate' and _foreign_reference(body, match.start(), kind):
                continue
            headings.append((kind, match))
    invoices = [match for kind, match in headings if kind == 'invoice' and finance and _own_invoice_headline(body, match)]
    if invoices:
        headings = [(kind, match) for kind, match in headings if not (
            kind == 'quality_certificate' and _QUALITY_REFERENCE_LINE.fullmatch(_line(body, match.start()))
            and not _quality_has_own_context(body, match, invoices))]
    return headings


def _invoice_continuation(body, page, previous, previous_assigned):
    """Narrow own-number continuation; no financial totals are required twice.

    The second page may have only a continued item table. A numbered reference
    to an accompanying certificate is not its own certificate form. Independent
    certificate content, another heading/number or a page gap blocks this path.
    """
    if (previous is None or previous['document_kind'] != 'invoice'
            or previous_assigned != page['page']-1 or len(body) > _INVOICE_HEADLINE_LIMIT):
        return None
    marks = list(_INVOICE_CONTINUATION_FROM.finditer(body, 0, _INVOICE_HEADLINE_LIMIT))
    own = list(_OWN_NUMBERS['invoice'].finditer(body, 0, _INVOICE_HEADLINE_LIMIT))
    if len(marks) != 1 or not own:
        return None
    position = page['page']-previous['page_start']+1
    if not 1 <= int(marks[0].group('from_page')) < position:
        return None
    key = lambda value: re.sub(r'[ \t]+', ' ', value.strip()).casefold()
    previous_numbers = {key(field['normalized_value']) for field in previous['field_candidates']
                        if field['field_name'] == 'document_number' and field['normalized_value']}
    current_numbers = {key(match.group('value')) for match in own}
    if len(previous_numbers) != 1 or current_numbers != previous_numbers:
        return None
    # The ordinary page classifier has narrower heading windows. An independent
    # certificate later on a continued page must still block this special merge.
    possible = [(kind, match) for kind, pattern in _HEADINGS if kind != 'invoice'
                for match in pattern.finditer(body, 0, _INVOICE_HEADLINE_LIMIT)]
    for kind, heading in possible:
        if kind == 'invoice':
            continue
        if (kind != 'quality_certificate'
                or not _QUALITY_REFERENCE_LINE.fullmatch(_line(body, heading.start()))
                or _quality_has_own_context(body, heading, own)):
            return None
    return own[0], marks[0]


def _context_dates(body, kind, heading=None):
    if kind == 'cmr':
        for match in list(_CMR_EXECUTION_DATE.finditer(body))[:10]:
            if not _OTHER_DATE_ROLE.search(match.group(0)) and not _foreign_reference(body, match.start('value'), kind):
                yield match, 'cmr_execution_date_requires_review'
    elif kind in {'invoice', 'proforma_invoice', 'quality_certificate'}:
        heading = heading or next((match for value, match in _page_headings(body) if value == kind), None)
        if not heading:
            return
        date_pattern = _INLINE_HEADER_DATE if kind == 'quality_certificate' else _HEADER_DATE
        start = heading.end() if kind in {'invoice', 'proforma_invoice'} else 0
        end = min(len(body), heading.end() + 600) if kind in {'invoice', 'proforma_invoice'} else len(body)
        for match in list(date_pattern.finditer(body, start, end))[:10]:
            previous_line = body[:match.start()].rstrip('\r\n').rsplit('\n', 1)[-1]
            if _OTHER_DATE_ROLE.search(previous_line + ' ' + match.group(0)):
                continue
            if _foreign_reference(body, match.start(), kind):
                continue
            if kind == 'quality_certificate':
                # A form's header date precedes its own title, not its batch table.
                own_header = match.end() <= heading.start()
            else:
                preceding = body[heading.end():match.start()]
                own_header = (heading.end() <= match.start() <= heading.end() + 600
                    and not _OTHER_DATE_ROLE.search(preceding)
                    and not _rx(r'^[ \t]*(?:ITEM|LINE|DESCRIPTION|GOODS)\b').search(preceding))
            if own_header:
                yield match, 'document_header_date_requires_review'
    elif kind == 'veterinary_certificate':
        for match in list(_SIGNED_DATE.finditer(body))[:10]:
            start = body.rfind('\n', 0, match.start()) + 1
            end = body.find('\n', match.end())
            line = body[start:end if end != -1 else len(body)]
            if (not _OTHER_DATE_ROLE.search(line)
                    and not _foreign_reference(body, match.start(), kind)
                    and _rx(r'\b(?:VIETA|PLACE|SIGNATURE|PARAŠAS|İMZA|IMZA|NIMZA)\b|TAR[Iİ]H[ \t]*/[ \t]*DATE[ \t]*/[ \t]*DATA').search(line)):
                yield match, 'signed_document_date_requires_review'


def _cmr_layout_dates(body, page, validated_layout):
    """Only the validated portrait CMR 2/3/4/6/21/25 grid is supported.

    Flattened OCR may place box24 before box21 and lose the execution label.
    Six independently recognized grid anchors establish this narrow form
    family. Box21's date is in its left two-thirds row; box4 and the right
    receiver/date column cannot supply it. Other forms remain unsupported.
    The caller supplies only layout_tables.validate_layout's checked index.
    """
    if (type(validated_layout) is not dict
            or set(validated_layout) != {'words_by_page', 'page_sizes'}):
        return []
    words = validated_layout['words_by_page'].get(page['page'])
    size = validated_layout['page_sizes'].get(page['page'])
    if not words or not size or not .65 <= size['width']/size['height'] <= .78:
        return []
    width, height = size['width'], size['height']
    anchors = {}
    bands = {'2': (.08,.22), '3': (.18,.31), '4': (.26,.40),
             '6': (.40,.60), '21': (.65,.82), '25': (.82,.95)}
    for number, (low, high) in bands.items():
        found = [word for word in words if word['text'].strip('.,:') == number
                 and word['confidence'] >= 80 and .03*width <= word['left'] <= .13*width
                 and low*height <= word['top'] <= high*height]
        if len(found) != 1:
            return []
        anchors[number] = found[0]
    if (max(w['left'] for w in anchors.values())-min(w['left'] for w in anchors.values()) > .04*width
            or [w['top'] for w in anchors.values()] != sorted(w['top'] for w in anchors.values())
            or max(w['height'] for w in anchors.values()) > 2*min(w['height'] for w in anchors.values())):
        return []
    execution = anchors['21']
    top, bottom = execution['top']-.25*execution['height'], execution['top']+1.3*execution['height']
    left, right = .35*width, .64*width
    result = []
    for match in _FULL_DATE.finditer(body):
        start, end = (page['start']+value for value in match.span('value'))
        selected = [word for word in words if start <= word['start'] and word['end'] <= end]
        if not selected or selected[0]['start'] != start or selected[-1]['end'] != end:
            continue
        if any(word['confidence'] < 80 or word['left'] < left or word['left']+word['width'] > right
               or word['top'] < top or word['top']+word['height'] > bottom for word in selected):
            continue
        if any(b['left'] < a['left']+a['width'] or b['left']-(a['left']+a['width']) > execution['height']*3
               for a,b in zip(selected,selected[1:])):
            continue
        def evidence(word):
            return {key: word[key] for key in ('text','page','start','end','left','top','width','height','confidence')}
        result.append((match, {'profile': 'cmr_portrait_grid_2_3_4_6_21_25_v1',
            'coordinate_space': 'ocr_oriented_pixels', 'date_role': 'execution',
            'page_size': dict(size), 'anchors': {number:evidence(word) for number,word in anchors.items()},
            'date_region': {'left':left,'right':right,'top':top,'bottom':bottom},
            'date_words': [evidence(word) for word in selected]}))
    # Corrections/overprints with multiple dates require review, not a choice.
    return result if len(result) == 1 else []


def _validate(text, pages):
    if type(text) is not str or len(text) > 100_000 or type(pages) is not list or not 1 <= len(pages) <= 20:
        raise ValueError("invalid_register_review")
    end = -1
    for number, page in enumerate(pages, 1):
        if (type(page) is not dict or type(page.get("page")) is not int or page["page"] != number
                or type(page.get("start")) is not int or type(page.get("end")) is not int
                or page["start"] != end + 1 or not page["start"] <= page["end"] <= len(text)
                or type(page.get("uncertain")) is not bool or type(page.get("text_available")) is not bool
                or type(page.get("method")) is not str
                or page.get("method") not in {"pdf_text", "tesseract_local"}):
            raise ValueError("invalid_register_page")
        if number > 1 and text[end:page["start"]] != "\n":
            raise ValueError("invalid_register_separator")
        if bool(text[page["start"]:page["end"]].strip()) != page["text_available"]:
            raise ValueError("invalid_register_page_availability")
        end = page["end"]
    if end != len(text):
        raise ValueError("invalid_register_coverage")


def _date_value(raw, *, day_first=False):
    parts = re.split(r"[-./ \t]+", raw)
    try:
        if len(parts[0]) == 4:
            return date(*map(int, parts)).isoformat(), []
        day, month, year = map(int, parts)
        parsed = date(year, month, day)
        if not day_first and day <= 12 and month <= 12 and day != month:
            return None, ["ambiguous_date_order"]
        return parsed.isoformat(), []
    except ValueError:
        return None, ["invalid_date"]


def _labeled_date_value(raw, label):
    # Explicit Lithuanian/Russian labels establish local day-month-year order.
    # An English or detached date stays ambiguous; the current clock, another
    # case, filename and model preference are never used to select its order.
    local_label = _rx(r'\b(?:IŠDAVIMO DATA|PAKROVIMO DATA|ДАТА ВЫДАЧИ|ДАТА ЗАГРУЗКИ)\b').search(label)
    return _date_value(raw, day_first=bool(local_label))


def _origin_letterheads(body, heading):
    if heading is None:
        return []
    matches = []
    for match in list(_LEGAL_LETTERHEAD.finditer(body, 0, min(heading.start(), 800)))[:10]:
        previous = [line for line in body[:match.start()].splitlines() if line.strip()]
        if any(_PARTICIPANT_LABEL.search(line) for line in previous[-2:]):
            continue
        following = body[match.end():min(heading.start(), match.end() + 350)]
        lines = [line.strip() for line in following.splitlines() if line.strip()]
        if not lines or _PARTICIPANT_LABEL.search(lines[0]):
            continue
        # An address line plus both contact labels distinguish a letterhead
        # from an isolated party name elsewhere in the document.
        address = re.search(r'\d', lines[0]) and not re.match(r'(?i)^(?:TEL|EMAIL|E-MAIL)\b', lines[0])
        if address and _CONTACT_EMAIL.search(following) and _CONTACT_PHONE.search(following):
            matches.append(match)
    return matches


def _origin_loading_dates(body, heading):
    if heading is None:
        return []
    region_end = min(len(body), heading.end() + 1000)
    labels = list(_LOADING_LABEL.finditer(body, 0, region_end))[:10]
    dates = list(_FULL_DATE.finditer(body, 0, region_end))[:30]
    result = []
    for label in labels:
        adjacent = [match for match in dates if 0 <= match.start() - label.end() <= 80
            and not body[label.end():match.start()].strip()
            and body[label.end():match.start()].count('\n') <= 2]
        if len(adjacent) == 1:
            result.append((adjacent[0], label, False))
    if result:
        return result
    # Some OCR puts field labels and values in separate columns. A unique
    # printed date and unique loading label can be shown for human review,
    # but their spatial association is explicitly unverified. Multiple dates,
    # another date-role label or distant text must not be guessed through.
    if len(labels) == 1 and len(dates) == 1:
        label, value = labels[0], dates[0]
        between = body[label.end():value.start()]
        if (0 <= value.start() - label.end() <= 1000
                and not _OTHER_DATE_ROLE.search(between)
                and not _ISSUE_LABEL.search(between)):
            return [(value, label, True)]
    return []


def _fields(page_text, page, kind=None, heading=None, validated_layout=None):
    result = []
    heading = heading or next((match for value, match in _page_headings(page_text) if value == kind), None)
    for name, pattern in (("document_number", _NUMBER), ("issue_date", _DATE), ("issuer", _ISSUER)):
        # For an accepted own invoice header, issue/identity fields belong to
        # that bounded header, not an earlier certificate or payment reference.
        start = heading.start() if kind in {'invoice', 'proforma_invoice'} and heading is not None else 0
        end = min(len(page_text), heading.end() + 600) if kind in {'invoice', 'proforma_invoice'} and heading is not None else len(page_text)
        matches = list(pattern.finditer(page_text, start, end))
        for match in matches[:20]:
            start, end = match.span("value")
            raw = page_text[start:end]
            if name == 'issue_date' and kind is not None and _foreign_reference(page_text, match.start(), kind):
                continue
            if name == 'document_number' and kind is not None:
                prefix = page_text[page_text.rfind('\n', 0, match.start()) + 1:match.start()]
                if kind != 'proforma_invoice' and _rx(r'\b(?:PRO[ -]?FORMA|IŠANKSTINĖ[ \t]+SĄSKAITA|ПРОФОРМА)\b').search(prefix):
                    continue
                label=match.group(0).casefold()
                foreign=(('invoice','sąskaitos','инвойс','счёт','счет') if kind not in {'invoice','proforma_invoice'} else ())
                foreign += (('cmr',) if kind != 'cmr' else ())
                foreign += (('packing list',) if kind != 'packing_list' else ())
                foreign += (('certificate','sertifikato','сертификат') if kind in {'cmr','invoice','proforma_invoice','packing_list'} else ())
                if any(label.startswith(value) for value in foreign):
                    continue
            # Multilingual forms often put another field label/country prefix
            # after No. This is not an identified document number.
            if name == 'document_number' and (raw.casefold() in {
                    'name', 'date', 'address', 'certificate', 'invoice', 'no', 'nr',
                    'numeris', 'pavadinimas', 'номер', 'дата', 'lt'}
                    or len(raw) == 1 and raw.isalpha()):
                continue
            normalized, problems = _labeled_date_value(raw, match.group(0)[:match.start('value')-match.start()]) if name == "issue_date" else (raw.strip(), [])
            if len(matches) > 1:
                problems.append("multiple_labeled_values")
            if len(matches) > 20:
                problems.append("candidate_limit_reached")
            if page["uncertain"]:
                problems.append("ocr_uncertain")
            result.append({"field_name": name, "raw_value": raw,
                           "normalized_value": normalized, "page": page["page"],
                           "start": page["start"] + start, "end": page["start"] + end,
                           "method": ANALYZER_VERSION, "uncertainties": problems})
    if kind in _OWN_NUMBERS:
        start = heading.start() if kind == 'invoice' and heading is not None else 0
        end = min(len(page_text), start + 300) if kind == 'invoice' and heading is not None else 2000
        for match in list(_OWN_NUMBERS[kind].finditer(page_text, start, end))[:10]:
            start,end=match.span('value');raw=match.group('value')
            if _foreign_reference(page_text, start, kind):
                continue
            if any(field['field_name']=='document_number' and field['start']==page['start']+start for field in result):continue
            result.append({'field_name':'document_number','raw_value':raw,'normalized_value':raw,
                'page':page['page'],'start':page['start']+start,'end':page['start']+end,
                'method':ANALYZER_VERSION,'uncertainties':['document_number_format_requires_review']+(['ocr_uncertain'] if page['uncertain'] else [])})
    for match, context in _context_dates(page_text, kind, heading):
        start, end = match.span('value')
        if any(field['field_name'] == 'issue_date' and field['start'] == page['start'] + start
               and field['end'] == page['start'] + end for field in result):
            continue
        raw = page_text[start:end]
        normalized, problems = _date_value(raw)
        result.append({'field_name': 'issue_date', 'raw_value': raw, 'normalized_value': normalized,
            'page': page['page'], 'start': page['start'] + start, 'end': page['start'] + end,
            'method': ANALYZER_VERSION, 'uncertainties': problems + [context] +
                (['ocr_uncertain'] if page['uncertain'] else [])})
    if kind == 'cmr':
        for match, layout_evidence in _cmr_layout_dates(page_text, page, validated_layout):
            start, end = match.span('value')
            existing = next((field for field in result if field['field_name']=='issue_date'
                and field['start']==page['start']+start and field['end']==page['start']+end), None)
            if existing:
                existing['layout_evidence'] = layout_evidence
                existing['uncertainties'].append('cmr_execution_layout_requires_review')
                continue
            raw = match.group('value')
            normalized, problems = _date_value(raw)
            result.append({'field_name':'issue_date','raw_value':raw,'normalized_value':normalized,
                'page':page['page'],'start':page['start']+start,'end':page['start']+end,
                'method':ANALYZER_VERSION,'layout_evidence':layout_evidence,
                'uncertainties':problems+['cmr_execution_date_requires_review','cmr_execution_layout_requires_review']+
                    (['ocr_uncertain'] if page['uncertain'] else [])})
    if kind == 'origin_certificate':
        if not any(field['field_name'] == 'issuer' for field in result):
            letterheads = _origin_letterheads(page_text, heading)
            for match in letterheads:
                start, end = match.span('value'); raw = page_text[start:end]
                result.append({'field_name': 'issuer', 'raw_value': raw, 'normalized_value': raw.strip(),
                    'page': page['page'], 'start': page['start'] + start, 'end': page['start'] + end,
                    'method': ANALYZER_VERSION, 'uncertainties': ['letterhead_issuer_requires_review'] +
                    (['multiple_labeled_values'] if len(letterheads) > 1 else []) +
                    (['ocr_uncertain'] if page['uncertain'] else [])})
        for match, label, layout_unverified in _origin_loading_dates(page_text, heading):
            start, end = match.span('value'); raw = page_text[start:end]
            normalized, problems = _labeled_date_value(raw, label.group('label')) if not layout_unverified else _date_value(raw)
            role_start, role_end = label.span('label')
            result.append({'field_name': 'document_date', 'date_role': 'loading',
                'raw_value': raw, 'normalized_value': normalized,
                'page': page['page'], 'start': page['start'] + start, 'end': page['start'] + end,
                'date_role_evidence': {'page': page['page'], 'start': page['start'] + role_start,
                    'end': page['start'] + role_end, 'raw_value': page_text[role_start:role_end]},
                'method': ANALYZER_VERSION, 'uncertainties': problems + ['loading_date_requires_review'] +
                (['layout_unverified'] if layout_unverified else []) +
                (['ocr_uncertain'] if page['uncertain'] else [])})
    return result


def analyze_review(text: str, pages: list[dict], *, validated_layout=None) -> dict:
    """Return proposed segments only; unproven pages stay explicitly unassigned.

    A continuation must be adjacent and explicitly marked. Country names alone
    never establish veterinary export/transit purpose. An independent repeated
    heading starts a new proposal instead of silently merging documents.
    """
    _validate(text, pages)
    documents, unassigned, declared_totals = [], [], {}
    previous_assigned = 0
    for page in pages:
        body = text[page["start"]:page["end"]]
        heading_region = body[:800]
        headings = _page_headings(body)
        previous = documents[-1] if documents else None
        invoice_continuation = _invoice_continuation(body, page, previous, previous_assigned)
        if invoice_continuation:
            headings = [('invoice', invoice_continuation[0])]
        kinds = {kind for kind, _ in headings}
        own_invoice_numbers = {match.group('value').casefold() for value, heading in headings if value == 'invoice'
            for match in [_OWN_NUMBERS['invoice'].match(body, heading.start())] if match is not None}
        independent_conflict = len(own_invoice_numbers) > 1
        counter_region=re.sub(r'(?im)^[ \t]*(?:Стр\.|Crp\.|Ctp\.)[ \t]*(\d{1,2})[ \t]*(?:из|us|iš)[ \t]*(\d{1,2})\b',r'Page \1 of \2',heading_region)
        continuation_matches=list(_CONTINUATION.finditer(counter_region))
        # A leading "Continued" must not hide a later explicit page counter.
        continuation=next((match for match in continuation_matches if match.group(1)),
                          continuation_matches[0] if continuation_matches else None)
        continuation_number = None
        continuation_total = None
        if continuation and continuation.group(1):
            continuation_number, continuation_total = map(int, continuation.groups())
            if not 1 < continuation_number <= continuation_total <= 20:
                continuation = None
        if invoice_continuation:
            continuation = True
            continuation_number = continuation_total = None
        uncertain_counter = None
        if (not continuation and previous and previous['document_kind'] == 'packing_list'
                and previous_assigned == page['page'] - 1 and not kinds):
            # An OCR-damaged separator is not an asserted total. Only propose a
            # continuation when both pages independently carry the same issue
            # date, and preserve the exact counter for mandatory human review.
            damaged = _rx(r'\A[ \t]*(?:Стр\.|Crp\.|Ctp\.)[ \t]+(?P<position>[2-9])[ \t]+(?:3[2-9]|0[3з][ \t]+(?P<total>[2-9]))[ \t]*(?=\r?$)').search(heading_region)
            old_dates = {f['normalized_value'] for f in previous['field_candidates']
                         if f['field_name'] == 'issue_date' and f['normalized_value']}
            new_dates = {f['normalized_value'] for f in _fields(body, page, 'packing_list')
                         if f['field_name'] == 'issue_date' and f['normalized_value']}
            if (damaged and (damaged.group('total') is None or
                    declared_totals.get(previous['candidate_id']) == int(damaged.group('total')))
                    and int(damaged.group('position')) == page['page'] - previous['page_start'] + 1
                    and old_dates and old_dates == new_dates):
                continuation = True
                uncertain_counter = damaged
        if (not continuation and previous and previous['document_kind']=='veterinary_certificate'
                and previous_assigned==page['page']-1 and not kinds
                and _rx(r'^4[.,:][ \t]*Tinkamumo maistui patvirtinimas|\bCertificate on suitability of products in food\b|\b(?:II|TI|IL)[.,]?[ \t]*Health information\b').search(body[:1600])):
            continuation = True
        fields = _fields(body, page, next(iter(kinds)) if len(kinds)==1 else previous['document_kind'] if continuation and previous else None,
                         heading=invoice_continuation[0] if invoice_continuation else None, validated_layout=validated_layout)
        explicit_continuation = bool(continuation and previous and previous_assigned == page["page"] - 1
                                     and not independent_conflict and (not kinds or kinds == {previous["document_kind"]}))
        if explicit_continuation and previous:
            bound=declared_totals.get(previous['candidate_id'])
            position=page['page']-previous['page_start']+1
            if bound is not None and (position>bound or continuation_total is not None and continuation_total!=bound):
                explicit_continuation=False
        if explicit_continuation and continuation_number is not None:
            explicit_continuation = continuation_number == page["page"] - previous["page_start"] + 1
        if explicit_continuation:
            if continuation_total is not None:
                declared_totals[previous['candidate_id']]=continuation_total
            old_numbers = {f["normalized_value"] for f in previous["field_candidates"] if f["field_name"] == "document_number"}
            new_numbers = {f["normalized_value"] for f in fields if f["field_name"] == "document_number"}
            if old_numbers and new_numbers and old_numbers != new_numbers:
                explicit_continuation = False
            if previous["document_kind"] == "veterinary_certificate":
                page_purposes = {value for value, pattern in _PURPOSE.items() if pattern.search(heading_region)}
                if page_purposes and page_purposes != {previous["purpose"]}:
                    explicit_continuation = False
        if explicit_continuation:
            previous["page_end"] = page["page"]
            if invoice_continuation:
                for evidence in invoice_continuation:
                    previous['kind_evidence'].append({'page': page['page'],
                        'start': page['start'] + evidence.start(), 'end': page['start'] + evidence.end(),
                        'raw_value': evidence.group(0)})
            if uncertain_counter:
                previous['uncertainties'].append('ocr_page_counter_requires_review')
                previous['kind_evidence'].append({'page': page['page'],
                    'start': page['start'] + uncertain_counter.start(),
                    'end': page['start'] + uncertain_counter.end(),
                    'raw_value': uncertain_counter.group(0)})
            previous["field_candidates"].extend(fields)
            previous["uncertainties"].append("continuation_requires_review")
            if page["uncertain"]:
                previous["uncertainties"].append("ocr_uncertain")
            previous["uncertainties"] = sorted(set(previous["uncertainties"]))
            previous_assigned = page["page"]
            continue
        if not page["text_available"] or len(kinds) != 1 or independent_conflict:
            reason = "text_unavailable" if not page["text_available"] else "conflicting_headings" if kinds or independent_conflict else "document_kind_unknown"
            unassigned.append({"page": page["page"], "reason": reason})
            continue
        kind = next(iter(kinds))
        if kind=='cmr':
            header=_rx(r'\A[ \t]*(?P<value>[A-Z]{1,8}[0-9]{3,16})[ \t]*(?:\r?\n|$)').search(body)
            if header:
                start,end=header.span('value')
                fields.insert(0,{'field_name':'document_number','raw_value':header.group('value'),
                    'normalized_value':header.group('value'),'page':page['page'],
                    'start':page['start']+start,'end':page['start']+end,'method':ANALYZER_VERSION,
                    'uncertainties':['unlabeled_reference_requires_review']+(['ocr_uncertain'] if page['uncertain'] else [])})
        purpose = "unknown"
        problems = ["boundaries_require_review"]
        if len(headings) > 1:
            problems.append("multiple_headings_same_page")
        if continuation:
            problems.append("unresolved_continuation")
        if page["uncertain"]:
            problems.append("ocr_uncertain")
        if kind == "veterinary_certificate":
            purposes = [value for value, pattern in _PURPOSE.items() if pattern.search(heading_region)]
            if len(purposes) == 1:
                purpose = purposes[0]
            else:
                problems.append("purpose_conflict" if purposes else "purpose_unknown")
        evidence = [{"page": page["page"], "start": page["start"] + match.start(),
                     "end": page["start"] + match.end(), "raw_value": match.group(0)}
                    for _, match in headings]
        documents.append({"candidate_id": f"page_{page['page']}", "page_start": page["page"],
                          "page_end": page["page"], "document_kind": kind, "purpose": purpose,
                          "status": "proposed", "uncertainties": sorted(set(problems)),
                          "kind_evidence": evidence, "field_candidates": fields})
        if continuation_number==1 and continuation_total is not None and 1<=continuation_total<=20:
            declared_totals[documents[-1]['candidate_id']]=continuation_total
        if kind == 'packing_list' and continuation_number is None:
            # OCR may read the first-page "1 из 2" as "1132". This is
            # only a tentative bound, backed by an own number and issue date;
            # the next adjacent page must independently match its total/date.
            damaged_first = _rx(r'\A[ \t]*(?:Стр\.|Crp\.|Ctp\.)[ \t]*1[1Il][3з](?P<total>[2-9])[ \t]*(?=\r?$)').search(heading_region)
            if (damaged_first and any(f['field_name'] == 'document_number' and f['normalized_value'] for f in fields)
                    and any(f['field_name'] == 'issue_date' and f['normalized_value'] for f in fields)):
                declared_totals[documents[-1]['candidate_id']] = int(damaged_first.group('total'))
                documents[-1]['uncertainties'].append('ocr_page_counter_requires_review')
                documents[-1]['kind_evidence'].append({'page': page['page'],
                    'start': page['start'] + damaged_first.start(), 'end': page['start'] + damaged_first.end(),
                    'raw_value': damaged_first.group(0)})
        previous_assigned = page["page"]
    for document in documents:
        fields = document["field_candidates"]
        for name in ("document_number", "issue_date", "issuer", "document_date"):
            candidates = [field for field in fields if field["field_name"] == name]
            if len({field["raw_value"] for field in candidates}) > 1:
                for field in candidates:
                    field["uncertainties"] = sorted(set(field["uncertainties"] + ["multiple_labeled_values"]))
    from app.domain.document_register.rule_context import binding
    return {"version": 1, "analyzer_version": ANALYZER_VERSION, "status": "proposed",
            'rules_context': binding('document_assessment'),
            "documents": documents, "unassigned_pages": unassigned}
