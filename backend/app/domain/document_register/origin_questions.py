"""Pure, source-bound client-question drafts for a missing goods origin.

The caller authenticates the current reconciliation and review context. This
module neither establishes export status nor writes or sends a question.
"""
from hashlib import sha256
import json
import re
import unicodedata
from datetime import date


MAX_QUESTIONS = 120
MAX_QUESTION_CHARS = 2000
_SHA = re.compile(r'[0-9a-f]{64}\Z', re.ASCII)


def _fail():
    raise ValueError('export_origin_question_context_invalid')


def _text(value, maximum=1000):
    if (type(value) is not str or not value.strip() or len(value) > maximum
            or any(unicodedata.category(char) in {'Cc', 'Cf', 'Cs'} for char in value)):
        _fail()
    return value


def _digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                             separators=(',', ':')).encode('utf-8')).hexdigest()


def _unique(rows, key):
    if type(rows) is not list:
        _fail()
    result = {}
    for row in rows:
        if type(row) is not dict:
            _fail()
        identity = _text(row.get(key), 128)
        if identity in result and result[identity] != row:
            _fail()
        result[identity] = row
    return result


def prepare_origin_questions(response, registry_documents, *, export_context='unconfirmed'):
    """Return deterministic question proposals without altering any input.

    An unconfirmed export context permits only a conditional draft. A country
    stated in an unrelated document or supplier address is never a fallback.
    """
    if type(response) is not dict or export_context not in {'verified_export', 'unconfirmed'}:
        _fail()
    scope = _text(response.get('scope_id'), 128)
    for field in ('source_fingerprint', 'proposal_fingerprint'):
        if type(response.get(field)) is not str or not _SHA.fullmatch(response[field]):
            _fail()
    documents = _unique(response.get('original_documents'), 'logical_document_id')
    original_lines = _unique(response.get('original_lines'), 'line_id')
    goods = _unique(response.get('goods'), 'invoice_line_id')
    if type(registry_documents) is not list or type(response.get('tasks')) is not list:
        _fail()
    registry = {}
    for document in registry_documents:
        if type(document) is not dict:
            _fail()
        identity = _text(document.get('logical_id', document.get('logical_document_id')), 128)
        if identity in registry and registry[identity] != document:
            _fail()
        registry[identity] = document

    questions = []
    for line_id, row in sorted(goods.items()):
        if type(row.get('fields')) is not dict:
            _fail()
        origin = row['fields'].get('origin')
        if origin is None:
            continue
        if type(origin) is not dict:
            _fail()
        # Conflicts and a null observation are not evidence of an absent fact.
        if (origin.get('state') != 'not_found' or origin.get('value') is not None
                or origin.get('observations') != []):
            continue
        logical_id = _text(row.get('logical_document_id'), 128)
        document, original = documents.get(logical_id), original_lines.get(line_id)
        if (document is None or document.get('document_kind') != 'invoice'
                or original is None or original.get('logical_document_id') != logical_id):
            _fail()
        document_id, start, end = (document.get(key) for key in ('document_id', 'page_start', 'page_end'))
        if (type(document_id) is not int or document_id <= 0 or type(start) is not int
                or type(end) is not int or not 1 <= start <= end <= 20):
            _fail()
        review = registry.get(logical_id)
        if (review is None or review.get('document_id') != document_id
                or review.get('page_start') != start or review.get('page_end') != end
                or review.get('confirmed') is not True):
            _fail()
        numbers = set()
        if review.get('document_number') is not None:
            numbers.add(_text(review['document_number'], 300))
        references = document.get('references', [])
        if type(references) is not list:
            _fail()
        for reference in references:
            if type(reference) is not dict:
                _fail()
            if reference.get('kind') == 'invoice':
                value = reference.get('value')
                if type(value) is not dict:
                    _fail()
                if value.get('number') is not None:
                    numbers.add(_text(value['number'], 300))
        # Never choose between conflicting invoice identities.
        invoice_number = next(iter(numbers)) if len(numbers) == 1 else None
        description_field = row['fields'].get('description', {})
        if type(description_field) is not dict:
            _fail()
        description = description_field.get('value') if description_field.get('state') == 'proposed' else None
        if description is not None:
            description = _text(description, 1000)
        line_fields = original.get('fields', {})
        if type(line_fields) is not dict:
            _fail()
        source_description = line_fields.get('description', {})
        if type(source_description) is not dict:
            _fail()
        source_evidence = source_description.get('evidence', {})
        if type(source_evidence) is not dict:
            _fail()
        page = source_evidence.get('page')
        if page is not None and (type(page) is not int or not start <= page <= end):
            _fail()
        task_ids = set()
        for task in response['tasks']:
            if type(task) is not dict:
                _fail()
            if task.get('subject_id') == line_id and task.get('code') == 'goods_fields_need_review':
                if 'origin' in task.get('fields', []):
                    task_ids.add(_text(task.get('task_id'), 128))
        if len(task_ids) > 1:
            _fail()
        identity = {'scope_id': scope, 'source_fingerprint': response['source_fingerprint'],
                    'proposal_fingerprint': response['proposal_fingerprint'],
                    'invoice_line_id': line_id, 'logical_document_id': logical_id}
        certificate_context = []
        for certificate_id, certificate in sorted(registry.items()):
            if certificate.get('document_kind') != 'origin_certificate':
                continue
            context = {'logical_document_id': certificate_id,
                       'confirmed': certificate.get('confirmed') is True}
            for key in ('document_date', 'document_date_role'):
                value = certificate.get(key)
                if value is not None:
                    context[key] = _text(value, 30)
            if context.get('document_date') is not None:
                try:
                    if date.fromisoformat(context['document_date']).isoformat() != context['document_date']:
                        _fail()
                except ValueError:
                    _fail()
            certificate_context.append(context)
        if len(certificate_context) > MAX_QUESTIONS:
            raise ValueError('export_origin_question_limit')
        if certificate_context:
            identity['origin_document_context'] = certificate_context
            if review.get('issue_date') is not None:
                invoice_date = _text(review['issue_date'], 10)
                try:
                    if date.fromisoformat(invoice_date).isoformat() != invoice_date:
                        _fail()
                except ValueError:
                    _fail()
                identity['invoice_issue_date'] = invoice_date
        invoice = f'INV „{invoice_number}“' if invoice_number else 'INV (numeris nenustatytas — patikrinti originale)'
        item = f' Prekės aprašymas dokumente: „{description}“.' if description else ' Prekės aprašymą būtina sutikrinti originale.'
        question = (f'Prašome nurodyti šios prekės kilmės šalį ir pateikti ją pagrindžiančią informaciją. '
                    f'{invoice}, originalo puslapiai {start}–{end}.{item} Dokumentuose šios prekės kilmės nuskaityti nepavyko. '
                    'Prašome nurodyti būtent prekės kilmę, o ne pardavėjo, siuntėjo ar pakrovimo šalį.')
        if certificate_context:
            question = (f'Prašome patvirtinti šios prekės kilmės pagrindimą ir pateikto kilmės sertifikato ryšį su šia siunta. '
                        f'{invoice}, originalo puslapiai {start}–{end}.{item} '
                        'Registre yra kilmės sertifikatas, tačiau jo ryšys su šia preke ir aktualumas dar nepatvirtinti.')
            invoice_date = review.get('issue_date')
            for context in certificate_context:
                loading = context.get('document_date')
                if context['confirmed'] and context.get('document_date_role') == 'loading' and loading:
                    question += f' Kilmės sertifikate nurodyta pakrovimo data {loading}.'
                    if invoice_date and loading != invoice_date:
                        question += f' INV išdavimo data {invoice_date}; prašome paaiškinti datų skirtumą arba pateikti patikslintą dokumentą.'
        if export_context == 'unconfirmed':
            question += ' Klausimo projektas eksporto atvejui; eksporto kontekstą dar reikia patvirtinti.'
        if len(question) > MAX_QUESTION_CHARS:
            raise ValueError('export_origin_question_text_limit')
        questions.append({'question_id': _digest(identity), **identity,
            'task_id': next(iter(task_ids)) if task_ids else None,
            'document_id': document_id, 'page': page, 'page_start': start, 'page_end': end,
            'invoice_number': invoice_number, 'invoice_number_state': 'known' if len(numbers) == 1 else 'ambiguous' if numbers else 'not_found',
            'description_quote': description,
            'question_kind': 'origin_document_review' if certificate_context else 'missing_origin',
            'question': question, 'field': 'origin', 'origin': None,
            'requires_export_confirmation': export_context == 'unconfirmed',
            'status': 'prepared_for_review', 'can_send': False})
        if len(questions) > MAX_QUESTIONS:
            raise ValueError('export_origin_question_limit')
    return {'contract_version': 1, 'scope': 'export_origin_questions',
            'export_context': export_context, 'questions': questions,
            'can_send': False, 'changed': False}
