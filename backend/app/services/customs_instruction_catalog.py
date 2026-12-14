"""Shared, non-authorising instruction navigation for every customs form.

The imported legal index is not an executable legal rule. Existing profile
validators remain authoritative for implemented checks; uncovered conditions
stay pending. No database, model invocation, save, signature or transport here.
"""
from copy import deepcopy
from datetime import date
from hashlib import sha256
from pathlib import Path
import json
import re

BASE = Path(__file__).resolve().parents[1] / 'customs'
INDEX = BASE / 'reference/instruction-index-20261102.json'
INDEX_SHA256 = '20563de8ae9cf0ff1f3fe8771407273aa1943b1f7233f043e0f8b75ba158f4f8'

# Candidate routing is navigation, never proof that the chosen procedure or
# authorisation applies. No generic record_type -> dataset inference is used.
DATASETS = {
    'H1': ('importas', 'Importas / reimportas', '01 07 40 42 43 44 45 46 48 61 63 68'),
    'H2': ('importas', 'Muitinis sandėliavimas', '71'),
    'H3': ('importas', 'Laikinasis įvežimas', '53'),
    'H4': ('importas', 'Laikinasis įvežimas perdirbti', '51'),
    'H5': ('importas', 'Specialiosios fiskalinės teritorijos', '40 42 61 63 95 96'),
    'H6': ('importas', 'Pašto siuntos', '01 07 40'),
    'H7': ('importas', 'Mažos vertės siuntos', '40'),
    'I1': ('importas', 'Supaprastintas importas', '01 07 40 42 43 44 45 46 48 51 53 61 63 68 71 95 96'),
    'I2': ('importas', 'Prekių pateikimas importui', ''),
    'B1': ('eksportas', 'Eksportas / reeksportas', '10 11 23 31'),
    'B2': ('eksportas', 'Laikinasis išvežimas perdirbti', '21 22'),
    'B3': ('eksportas', 'Sąjungos prekių sandėliavimas prieš eksportą', '76 77'),
    'B4': ('eksportas', 'Išsiuntimas į specialiąsias fiskalines teritorijas', '10'),
    'C1': ('eksportas', 'Supaprastintas eksportas', ''),
    'C2': ('eksportas', 'Prekių pateikimas eksportui', ''),
    'D1': ('tranzitas', 'Standartinis tranzitas', ''),
    'D2': ('tranzitas', 'Mažiau tranzito duomenų', ''),
    'D3': ('tranzitas', 'Elektroninis transporto dokumentas (ETD)', ''),
    'D4': ('tranzitas', 'Prekių pateikimas tranzitui', ''),
    'TIR': ('tranzitas', 'TIR knygelės duomenys', ''),
    'G4': ('saugojimas', 'Laikinasis saugojimas', ''),
    'G5': ('saugojimas', 'Atvykimas po laikinojo saugojimo gabenimo', ''),
}
PROFILE_DATASETS = {
    'ex-ie515-3.10': ['B1', 'B2', 'B3', 'B4', 'C1'],
    'im-ie415-3.10': ['H1', 'H2', 'H3', 'H4', 'H5', 'I1'],
    'im-ieh615-3.10': ['H6'], 'im-ieh715-3.10': ['H7'],
    'lsd-iets15-3.10': ['G4'], 'tr-cc015c-4.00': ['D1'],
    'tir-cc015c-4.00': ['TIR'], 'etd015-4.00': ['D3'],
    'ie415v-3.10': ['H1', 'H2', 'H3', 'H4', 'H5'], 'ie433-3.10': ['I2'],
}
SOURCES = {
    'identification': ['confirmed_declaration_context', 'dated_procedure_codelist'],
    'documents': ['confirmed_document_register', 'original_document', 'authorisation_registry'],
    'traders': ['invoice_party_roles', 'confirmed_organisation_registry', 'operator_profile'],
    'valuation': ['invoice', 'confirmed_valuation_inputs', 'dated_exchange_rate'],
    'dates': ['authoritative_customs_event', 'confirmed_presentation_event'],
    'locations': ['transport_document', 'client_email', 'confirmed_location_registry'],
    'offices': ['client_order', 'transport_document', 'dated_office_codelist'],
    'goods': ['invoice', 'packing_list', 'certificate', 'confirmed_goods_registry'],
    'transport': ['transport_document', 'carrier_email', 'vehicle_registration'],
    'statistics': ['confirmed_transaction', 'confirmed_valuation_inputs'],
    'guarantee': ['confirmed_guarantee_registry', 'authorisation_registry'],
    'security': ['transport_document', 'carrier_email', 'confirmed_security_context'],
    'unmapped': [],
}
ROW_TOPICS = {
    'importas': ['identification', 'documents', 'traders', 'valuation', 'dates',
                 'locations', 'offices', 'goods', 'transport', 'statistics'],
    'eksportas': ['identification', 'documents', 'traders', 'valuation', 'dates',
                 'locations', 'offices', 'goods', 'transport', 'statistics', 'security'],
    'tranzitas': ['identification', 'documents', 'traders', 'dates', 'locations',
                 'offices', 'goods', 'transport', 'guarantee', 'security'],
    'saugojimas': ['identification', 'documents', 'documents', 'documents', 'traders',
                  'locations', 'offices', 'goods'],
}


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                             separators=(',', ':')).encode()).hexdigest()


def load_index():
    raw = INDEX.read_bytes()
    if sha256(raw).hexdigest() != INDEX_SHA256:
        raise ValueError('instruction_index_integrity_mismatch')
    value = json.loads(raw)
    if value.get('official_texts_verified') is not False:
        raise ValueError('instruction_index_authority_changed_without_review')
    return value


def summary():
    index = load_index()
    return {'contract_version': 1, 'index_date': index['index_date'],
            'index_sha256': INDEX_SHA256, 'source_sha256': index['source_sha256'],
            'datasets': [{'id': key, 'section': v[0], 'label': v[1],
                          'requested_procedure_candidates': v[2].split(),
                          'bound_profiles': [p for p, ds in PROFILE_DATASETS.items() if key in ds],
                          'legal_verification': 'TODO'} for key, v in DATASETS.items()],
            'official_sources': deepcopy(index['sections']['saltiniai']['rows'][1:]),
            'official_links': index['official_links'],
            'official_texts_verified': False, 'all_official_rules_implemented': False,
            'ready_for_submission': False, 'automatic_save': False,
            'update_policy': 'detect_then_review_test_and_release; never_auto_replace_rules'}


def topic(node, path):
    de = re.sub(r'\D', '', node.get('de') or '')[:2]
    if de == '99': return 'statistics'
    if de in {'11', '12', '13', '14', '15', '16', '17', '18', '19'}:
        return dict(zip(('11', '12', '13', '14', '15', '16', '17', '18', '19'),
                        ('identification', 'documents', 'traders', 'valuation', 'dates',
                         'locations', 'offices', 'goods', 'transport')))[de]
    # NTKS lacks DE annotations. Only explicit XML ancestor names guide search;
    # this deliberately does not label a similar-looking field legally equal.
    names = set(re.sub(r'\[\d+\]', '', path).split('/'))
    for group, tags in (
        ('guarantee', {'Guarantee', 'GuaranteeReference'}),
        ('offices', {'CustomsOfficeOfDeparture', 'CustomsOfficeOfDestinationDeclared', 'CustomsOfficeOfTransitDeclared'}),
        ('traders', {'Consignor', 'Consignee', 'Representative', 'HolderOfTheTransitProcedure', 'Carrier'}),
        ('documents', {'SupportingDocument', 'TransportDocument', 'PreviousDocument', 'Authorisation'}),
        ('transport', {'DepartureTransportMeans', 'ActiveBorderTransportMeans', 'TransportEquipment'}),
        ('goods', {'Commodity', 'GoodsMeasure', 'Packaging'}),
    ):
        if names & tags: return group
    return 'unmapped'


def build_catalog(spec):
    try:
        index = load_index()
    except (OSError, ValueError):
        return {'contract_version': 1, 'profile_id': spec['id'], 'index_sha256': INDEX_SHA256,
                'dataset_candidates': [], 'groups': [], 'fields': [], 'field_count': 0,
                'mapping_status': 'catalog_unavailable', 'official_texts_verified': False,
                'all_official_rules_implemented': False, 'ready_for_submission': False,
                'automatic_save': False, 'notice': 'Instrukcijų etalonas nepasiekiamas arba pakeistas. Reikia peržiūros; esamos formos patikros ir juodraščio išsaugojimas išlieka.'}
    candidates = PROFILE_DATASETS.get(spec['id'], [])
    sections = list(dict.fromkeys(DATASETS[d][0] for d in candidates))
    groups = []
    for section in sections:
        rows = index['sections'][section]['rows'][1:]
        if len(rows) != len(ROW_TOPICS[section]):
            raise ValueError('instruction_topic_table_changed')
        for row, group in zip(rows, ROW_TOPICS[section]):
            groups.append({'section': section, 'topic': group, 'label': row[0],
                           'instruction_excerpt': row[1:],
                           'authority': 'navigation_only', 'legal_verification': 'TODO'})
    fields = []
    def walk(node, parent=''):
        path = parent+'/'+node['tag'] if parent else node['tag']
        if not node['children']:
            group = topic(node, path)
            fields.append({'path': path, 'label': node['label'], 'de': node.get('de'),
                           'topic': group, 'source_kinds': SOURCES[group],
                           'source_plan_status': 'search_guidance' if group != 'unmapped' else 'TODO',
                           'schema_min': node['min'], 'system_managed': bool(node.get('system')),
                           'codelist': node.get('codelist'), 'facets': deepcopy(node.get('facets', {})),
                           'rule_ids': deepcopy(node.get('rules', [])),
                           'requirement': 'not_determined_by_navigation',
                           'automatic_transfer_implemented': False})
        for child in node['children']: walk(child, path)
    walk(spec['tree'])
    return {'contract_version': 1, 'profile_id': spec['id'], 'index_sha256': INDEX_SHA256,
            'direction': spec.get('direction'),
            'profile_sha256': digest(spec), 'index_date': index['index_date'],
            'dataset_candidates': candidates, 'groups': groups, 'fields': fields,
            'field_count': len(fields), 'mapping_status': 'candidate_selection_required' if candidates else 'TODO_profile_dataset_binding',
            'official_texts_verified': False, 'all_official_rules_implemented': False,
            'ready_for_submission': False, 'automatic_save': False,
            'notice': 'Pildymo rodyklė ir šaltinių paieškos gairės. Tai nėra visų teisinių sąlygų vykdymo ar muitinės priėmimo patvirtinimas.'}


def evaluate(spec, tree, inspection, *, dataset=None, declaration_date=None,
             requested_procedure=None, previous_procedure=None):
    catalog = build_catalog(spec)
    if catalog['mapping_status'] == 'catalog_unavailable':
        return {**catalog, 'context_status': 'catalog_unavailable', 'tasks': [], 'task_count': 0,
                'existing_issue_count': inspection.get('issue_count', 0), 'truncated': False,
                'model_invoked': False}
    if dataset is not None and dataset not in catalog['dataset_candidates']:
        raise ValueError('instruction_dataset_not_bound_to_profile')
    if declaration_date is not None:
        date.fromisoformat(declaration_date)
    for value in (requested_procedure, previous_procedure):
        if value is not None and (not isinstance(value, str) or not re.fullmatch(r'\d{2}', value)):
            raise ValueError('instruction_procedure_must_be_two_digits')
    conflicts = []
    actual_requested = set()
    stack = [tree]
    visited = 0
    while stack:
        node = stack.pop()
        visited += 1
        if visited > 20000: raise ValueError('instruction_tree_too_large')
        if not isinstance(node, dict): continue
        children = node.get('children', [])
        if not isinstance(children, list): continue
        if node.get('tag') == 'Procedure':
            actual_requested.update(c.get('text', '') for c in children
                                    if isinstance(c, dict) and c.get('tag') == 'requestedProcedure'
                                    and isinstance(c.get('text'), str) and c['text'])
        stack.extend(children)
    if requested_procedure and actual_requested and actual_requested != {requested_procedure}:
        conflicts.append('provided_procedure_differs_from_form')
    if requested_procedure in {'00', '54', '78'}:
        conflicts.append('requested_procedure_uses_previous_only_code')
    if dataset and requested_procedure and DATASETS[dataset][2] and requested_procedure not in DATASETS[dataset][2].split():
        conflicts.append('requested_procedure_not_in_index_candidates')
    if dataset and DATASETS[dataset][2] and any(c not in DATASETS[dataset][2].split() for c in actual_requested):
        conflicts.append('form_procedure_not_in_dataset_candidates')
    lookup = {f['path']: f for f in catalog['fields']}
    conditions = inspection.get('field_conditions', [])
    tasks, seen = [], set()
    for item in list(inspection.get('issues', [])) + [c for c in conditions if c.get('status') == 'pending']:
        path = item['path']
        key = (path, item.get('message') or item.get('reason'))
        if key in seen: continue
        seen.add(key)
        field = lookup.get(re.sub(r'\[\d+\]', '', path), {})
        tasks.append({'path': path, 'label': item.get('label', field.get('label', path)),
                      'reason': item.get('message') or item.get('reason'),
                      'source_kinds': field.get('source_kinds', []),
                      'action': 'await_authoritative_customs_event' if spec.get('direction') == 'incoming' else 'search_sources_then_prepare_question', 'sent': False,
                      'source_verified': False, 'unknown_is_zero': False})
    return {'contract_version': 1, 'profile_id': spec['id'], 'index_sha256': INDEX_SHA256,
            'dataset': dataset, 'dataset_candidates': catalog['dataset_candidates'],
            'declaration_date': declaration_date,
            'context_status': 'selection_conflict' if conflicts else 'legal_verification_pending' if dataset and declaration_date else 'context_required',
            'context_conflicts': conflicts, 'tasks': tasks[:500], 'task_count': len(tasks),
            'truncated': len(tasks) > 500, 'existing_issue_count': inspection.get('issue_count', 0),
            'official_texts_verified': False, 'all_official_rules_implemented': False,
            'ready_for_submission': False, 'automatic_save': False,
            'ai_policy': {'allowed': ['find_evidence', 'compare_sources', 'draft_question'],
                          'prohibited': ['guess_unknown', 'declare_legal_requirement_from_index',
                                         'overwrite_operator_decision', 'sign', 'send'],
                          'model_invoked': False},
            'notice': 'Esamos patikros nepakeistos; rodyklės teisinės redakcijos ir likusios sąlygos dar tikrintinos.'}
