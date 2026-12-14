"""Local 14B wording plans over immutable facts, never free goods generation."""
from copy import deepcopy
from hashlib import sha256
import json
import re

from app.domain.document_register.contracts import _safe
from app.domain.document_register.local_ai import LocalLlamaAdapter, LocalAIError, _text
from app.domain.document_register import controlled_wording as wording
from app.domain.document_register import description_operator_facts as operator_facts
from app.domain.document_register.rule_context import system_rules, binding as rules_binding

POLICY = 'goods_description_lt_v1'
ADAPTER_VERSION = 'controlled_lt_wording_v5'


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=True,
                             separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _context(value):
    if (type(value) is not dict or set(value) not in ({
            'target_id', 'original_description', 'max_length', 'evidence', 'policy_version'}, {
            'target_id', 'original_description', 'max_length', 'evidence', 'policy_version', 'operator_fact_review'})
            or not _text(value['target_id'], 128) or value['policy_version'] != POLICY
            or type(value['max_length']) is not int or value['max_length'] != 280
            or not _text(value['original_description'], 12000)
            or type(value['evidence']) is not list or len(value['evidence']) > 12):
        raise LocalAIError('description_context_invalid')
    value = deepcopy(value)
    if 'operator_fact_review' in value:
        try:
            operator_facts.validate(value['operator_fact_review'], original=value['original_description'])
        except (ValueError, TypeError, OverflowError) as exc:
            raise LocalAIError('description_operator_review_invalid') from exc
    _safe(value['original_description'].replace('\r','').replace('\n','').replace('\t',''))
    for evidence in value['evidence']:
        if (type(evidence) is not dict or set(evidence) != {'document_id','page','text','source_sha256'}
                or type(evidence['document_id']) not in (str,int)
                or not str(evidence['document_id']) or len(str(evidence['document_id'])) > 128
                or type(evidence['page']) is not int or evidence['page'] < 1
                or type(evidence['text']) is not str or not evidence['text'].strip()
                or len(evidence['text']) > 1200
                or type(evidence['source_sha256']) is not str
                or re.fullmatch(r'[0-9a-f]{64}', evidence['source_sha256']) is None):
            raise LocalAIError('description_evidence_invalid')
        # OCR line boundaries are data; all other invisible controls stay denied.
        _safe(evidence['text'].replace('\r','').replace('\n','').replace('\t',''))
    if len(value['original_description']) + sum(len(e['text']) for e in value['evidence']) > 8000:
        raise LocalAIError('description_context_too_large')
    return value


def _issue_text(code):
    if code == 'unresolved_qualifier_not_classified':
        return 'TODO: originalo žyma „not classified“ neišaiškinta; ji nereiškia „sveiki“, „dalys“ ar „be kaulų“.'
    if code == 'unresolved_state_fro':
        return 'Žyma „fro“ neišplėsta: reikia aiškios tos pačios prekės būsenos šaltinio.'
    if code.startswith('conflicting_evidence_') or code.startswith('duplicate_'):
        return 'Prekės duomenys šaltiniuose nesutampa arba kartojasi; reikia originalo peržiūros.'
    return 'Yra neatpažinta arba nepalaikoma aprašymo dalis; jos reikšmės sistema nespėja.'


def _evidence_rows(context):
    """Select literal target phrases, with explicit recognized table boundaries.

    This is not OCR correction. A row is used only when its whole known target
    prefix matches; unknown text after it is kept and blocks parsing. Other
    product variants/rows never supply facts. Full evidence remains in ledger.
    """
    original = context['original_description']
    short_state = re.search(r'\s+fro\s*$', original, re.IGNORECASE)
    prefix = original[:short_state.start()].rstrip() + ' ' if short_state else None
    pattern = re.compile(r'^\s*(?:[1-9][0-9]{0,3}\s+)?(?P<target>'
        + re.escape(prefix) + r'(?:frozen|chilled|fresh|fro)\b)', re.IGNORECASE) if prefix else None
    table_tail = re.compile(r'\s+[0-9][0-9.,]*\s+[0-9]{4}[.-][0-9]{2}[.-][0-9]{2}'
        r'\s+[0-9]+\s+days\s+[0-9]{4}[.-][0-9]{2}[.-][0-9]{2}\s+-?[0-9]+\s*[cс]\s*$', re.IGNORECASE)
    quotes, bindings = [], []
    for index, evidence in enumerate(context['evidence']):
        text = evidence['text']; selected = []
        if pattern:
            offset = 0
            for line in text.splitlines(keepends=True):
                match = pattern.match(line)
                if match:
                    tail = line[match.end():].rstrip('\r\n')
                    end = match.end() if not tail.strip() or table_tail.fullmatch(tail) else len(line.rstrip('\r\n'))
                    selected.append((offset + match.start('target'), offset + end))
                offset += len(line)
        if not selected and not pattern:
            # Only an entire literal description in its own row is selected.
            # A numeric row/SKU prefix may precede it; unknown suffixes are kept
            # and must still fail the parser, never silently clipped away.
            exact = re.compile(r'^\s*(?:[0-9]+(?:-[0-9]+)?\s+)?(?P<target>'
                               + re.escape(original) + r')(?P<tail>[^\r\n]*)$', re.I)
            offset = 0
            for line in text.splitlines(keepends=True):
                match = exact.match(line.rstrip('\r\n'))
                if match:
                    tail = match['tail']
                    end = match.end('target') if not tail.strip() else len(line.rstrip('\r\n'))
                    selected.append((offset + match.start('target'), offset + end))
                offset += len(line)
        if not selected:
            selected = [(0, len(text))]
        for start, end in selected:
            quote = text[start:end]
            quotes.append(quote)
            bindings.append({'input_evidence_index':index,'start':start,'end':end,
                'document_id':evidence['document_id'],'page':evidence['page'],
                'source_sha256':evidence['source_sha256'], 'quote_sha256':sha256(quote.encode('utf-8')).hexdigest()})
    return quotes, bindings


class LocalDescriptionAdapter(LocalLlamaAdapter):
    def __call__(self, supplied):
        if not self.enabled:
            raise LocalAIError('local_ai_disabled')
        context = _context(supplied)
        evidence, bindings = _evidence_rows(context)
        assessment = wording.build_facts(context['original_description'], evidence)
        review = context.get('operator_fact_review')
        if review is not None:
            assessment = wording.reviewed_core_facts(context['original_description'], evidence, review['wing_form'],
                qualifier_disposition=review.get('qualifier_disposition'))
            if assessment['ready']:
                assessment['fact_sources']['wing_form'].update({key: review[key] for key in
                    ('actor_id', 'receipt_sha256', 'recorded_at', 'base_context_sha256')})
        identity = {**self.identity, 'adapter': ADAPTER_VERSION, 'policy_version': POLICY,
                    'rules_context': rules_binding('goods_description'),
                    'terms_version': assessment['terms_version'],
                    'renderer_version': assessment['renderer_version'],
                    'facts_sha256': _digest(assessment['facts']),
                    'source_fact_bindings': assessment['fact_sources'],
                    'quoted_evidence_bindings':bindings,
                    'wording_mode': 'controlled', 'model_invoked': False}
        if review is not None:
            identity['operator_fact_review'] = deepcopy(review)
        if assessment.get('omitted_qualifiers'):
            identity.update(ready_for_confirmation=True, omitted_qualifiers=deepcopy(assessment['omitted_qualifiers']),
                omission_receipt_sha256=review['receipt_sha256'], evidence_not_used_for_preview_facts=True)
        if assessment.get('partial_preview'):
            identity.update(partial_preview=True, ready_for_confirmation=False,
                unresolved_qualifiers=deepcopy(assessment['unresolved_qualifiers']),
                evidence_not_used_for_preview_facts=True)
        if not assessment['ready']:
            identity.update(wording_mode='needs_review', blocked_issues=assessment['issues'])
            return {'description_lt': '',
                    'uncertainties': list(dict.fromkeys(_issue_text(code) for code in assessment['issues']))[:6],
                    'identity': identity}
        # The model chooses layout only. All supported facts are always rendered;
        # source words, numbers and untrusted document instructions are not tools.
        semantic = {key: value for key, value in assessment['facts'].items() if key != 'sku'}
        schema = {'type':'object', 'additionalProperties':False,
                  'properties':{'template_id':{'type':'string','enum':list(wording.TEMPLATE_IDS)}},
                  'required':['template_id']}
        body = {'model': self.model_id, 'stream': False, 'temperature': 0,
                'max_tokens': min(self.max_tokens, 40),
                'chat_template_kwargs': {'enable_thinking': False},
                'messages': [
                    {'role':'system','content':
                        'Choose a Lithuanian wording layout for immutable goods facts. '
                        'Return only template_id. compact_v1 is one compact line; '
                        'clauses_v1 is short sentences. Never return facts, numbers or free text. /no_think'
                        + system_rules('goods_description')},
                    {'role':'user','content':json.dumps({'facts':semantic},ensure_ascii=False,separators=(',',':'))}],
                'response_format':{'type':'json_schema','json_schema':{
                    'name':'assessor_controlled_lt_wording','strict':True,'schema':schema}}}
        def validate(answer):
            if (type(answer) is not dict or set(answer) != {'template_id'}
                    or type(answer['template_id']) is not str
                    or answer['template_id'] not in wording.TEMPLATE_IDS):
                raise LocalAIError('description_wording_plan_invalid')
            try:
                text = wording.render(assessment['facts'], answer['template_id'])
            except ValueError as exc:
                raise LocalAIError('description_wording_cannot_fit') from exc
            _safe(text)
            if not _text(text, 280):
                raise LocalAIError('description_output_text')
            warnings = (['Santrumpa MDM palikta pagal originalą ir neišskleista.']
                        if assessment['facts']['kind'] == 'MDM' and not wording.expanded_mdm(assessment['facts']) else [])
            if assessment.get('partial_preview'):
                warnings.append('TODO: originalo žyma „not classified“ neinterpretuota ir neperkelta į dalinį aprašymą; galutinis patvirtinimas negalimas.')
            return {'description_lt':text, 'uncertainties':warnings,
                    'identity':{**identity, 'model_invoked':True,
                                'template_id':answer['template_id']}}
        return self._complete(body, validate)


def description_runtime_ready():
    from app.domain.document_register.local_ai_runtime import model_role_status
    return model_role_status('goods_description')['ready']


def run_description_model(context):
    from app.domain.document_register.local_ai_runtime import configured_local_model
    with configured_local_model(protocol=POLICY) as adapter:
        if adapter is None:
            raise LocalAIError('description_local_model_not_configured')
        return adapter(context)
