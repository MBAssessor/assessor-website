"""Server-owned, versioned rules shared by proposals and local model roles.

This is collection guidance, not a replacement for dated customs validators.
Documents, email, model output and request JSON cannot override this catalogue.
No DB access, network, automatic confirmation, signing or sending.
"""
from copy import deepcopy
from hashlib import sha256
import json

from app.domain.document_register.ex1_source_plans import PLANS, POLICY_VERSION, PROFILE

VERSION = 'document_rules_v1'
DOCUMENT_RULES = {
    'number_absence': {
        'rule': 'Use exactly B/N only after absence of the document own number is established from the original. Missing or unreadable OCR is unknown, never proof of absence. A referenced certificate or stamp number is not the document own number.',
        'enforced_by': 'contracts.validate_number_absence',
    },
    'date_role': {
        'rule': 'Keep issue, loading and validity dates separate. An explicit loading date is document_date with role loading; it is not issue_date or XML dateOfValidity. Missing issuance date stays unknown.',
        'enforced_by': 'candidates._fields; contracts.validate_document_date; supporting_documents',
    },
    'source_identity': {
        'rule': 'Every proposal needs the same original, SHA, page and exact citation. Preserve originals and accepted decisions. Do not copy facts from another case. Conflicting sources remain TODO with both citations.',
        'enforced_by': 'preview; reviews; attachment_automation',
    },
    'page_boundaries': {
        'rule': 'Join only evidenced adjacent continuation pages of the same document in original order. Conflicting own numbers prevent joining; keep conflicting dates visible and do not select or confirm either date. Never drop or duplicate a page.',
        'enforced_by': 'candidates.analyze_review; contracts.validate_review_documents',
    },
    'authority': {
        'rule': 'Apply known rules without asking the operator to restate the rule. Ask only for a missing fact, original review or genuine conflict. Proposals never grant confirmation, CLEAN status, legal completeness, signing or permission to send.',
        'enforced_by': 'reviews; attachment_jobs; submission_policy',
    },
}
ROLE_PLANS = {
    'document_assessment': ('document_reference', 'document_validity', 'carrier', 'customs_offices', 'origin'),
    'goods_description': ('description', 'commodity', 'origin', 'supplementary_units'),
}


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                             ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def catalog():
    """All existing EX1 search plans, including their limits; no legal upgrade."""
    value = {'version': VERSION, 'profile': PROFILE, 'source_policy_version': POLICY_VERSION,
             'authority': 'application_collection_guidance',
             'all_official_rules_implemented': False,
             'document_rules': deepcopy(DOCUMENT_RULES), 'source_plans': deepcopy(PLANS)}
    return {**value, 'sha256': _digest(value)}


def for_role(role):
    """Bounded relevant subset; unknown roles fail rather than get generic rules."""
    if role not in ROLE_PLANS:
        raise ValueError('document_rule_role_unknown')
    full = catalog()
    value = {'version': VERSION, 'catalog_sha256': full['sha256'], 'role': role,
             'authority': full['authority'], 'all_official_rules_implemented': False,
             'document_rules': deepcopy(DOCUMENT_RULES),
             'source_plans': {key: deepcopy(PLANS[key]) for key in ROLE_PLANS[role]}}
    return {**value, 'sha256': _digest(value)}


def system_rules(role, *, document_types=None):
    # Trusted instructions live in the system message, separate from untrusted
    # source excerpts. Models must not echo digests or turn guidance into law.
    rules = for_role(role)
    plans = rules['source_plans']
    if role == 'document_assessment' and document_types is not None:
        if (type(document_types) is not list or not 1 <= len(document_types) <= 60
                or any(type(value) is not str or not 1 <= len(value) <= 128 for value in document_types)):
            raise ValueError('document_rule_scope_invalid')
        selected = {'document_reference', 'document_validity'}
        if set(document_types) & {'cmr', 'awb', 'transport_document'}:
            selected.update(('carrier', 'customs_offices'))
        if 'origin_certificate' in document_types:
            selected.add('origin')
        plans = {key: value for key, value in plans.items() if key in selected}
    # The 4B runtime has a bounded context. Omit duplicated labels, false
    # readiness flags and UI metadata, never the constraints or source priority.
    wire = {**binding(role), 'authority': rules['authority'],
            'document_rules': {key: value['rule'] for key, value in rules['document_rules'].items()},
            'source_plans': {key: {name: plan[name] for name in
                ('source_kinds', 'constraints', 'local_policies', 'transfer_mode', 'paper_boxes', 'unknown_action', 'conflict_action')}
                for key, plan in plans.items()}}
    return '\nServer-owned collection rules (do not reproduce metadata):\n' + json.dumps(
        wire, ensure_ascii=False, separators=(',', ':'))


def binding(role):
    rules = for_role(role)
    return {key: rules[key] for key in ('version', 'catalog_sha256', 'role', 'sha256')}
