"""R1026 country-list membership does not establish the separate EU clause.

No country is classified as EU/non-EU here. That requires an authoritative
dated source and its application contract, neither supplied by 505COM.
"""
import hashlib

from app.services.ex_goods_validation import rows

RULE = 'R1026LT'
RULE_SHA256 = 'cf19a801984260db62be8065c94fd0c2040494f9809d4c32d19f1d5fe2faefac'
REASON = ('Šalies kodo narystė 505COM nepatvirtina atskiro R1026 ES kriterijaus. '
          'Autoritetingas datuotas šios sąlygos šaltinis ir taikymo sutartis nenustatyti; '
          'ES kriterijus neįvertintas.')
NOTE = ('R1026LT: esama datuota 505COM kodo patikra išlieka, tačiau ES kriterijus '
        'lieka pending. Šalies kodas, vietinis laikrodis ar kitas šalių žinynas '
        'automatiškai nesuteikia ES / ne ES sprendimo ar pateikimo parengties.')


def _one(parent, tag):
    found = rows(parent, tag) if isinstance(parent, dict) else []
    return found[0] if len(found) == 1 else None


def _node(node, path, minimum, page, rules, de=None, facets=None):
    return (isinstance(node, dict) and node.get('path') == path
            and type(node.get('min')) is int and node['min'] == minimum
            and type(node.get('max')) is int and node['max'] == 1
            and node.get('system') is False and node.get('rules') == rules
            and node.get('source_page') == page
            and (page is None or type(node.get('source_page')) is int)
            and node.get('de') == de and node.get('facets') == facets)


def _binding(spec, party, page, de):
    root = spec.get('tree')
    actor = _one(root, party)
    address = _one(actor, 'Address')
    country = _one(address, 'country')
    definition = spec.get('rules', {}).get(RULE) if isinstance(spec.get('rules'), dict) else None
    try:
        exact = isinstance(definition, str) and hashlib.sha256(definition.encode('utf-8')).hexdigest() == RULE_SHA256
    except UnicodeError:
        exact = False
    prefix = 'IE515.Declaration.' + party
    return (exact and spec.get('record_type') == 'EX'
            and _node(root, 'IE515.Declaration', 1, 124, [])
            and _node(actor, prefix, 1, 126, [])
            and _node(address, prefix + '.Address', 0, None, [])
            and _node(country, prefix + '.Address.country', 1, page, [RULE],
                      de, {'base': 'string', 'length': '2'})
            and country.get('codelist') == '505COM' and country.get('children') == [])


def validate_eu_context_conditions(spec, tree, existing_issues=(), unavailable_lists=()):
    """Describe an unresolved EU clause for supplied country occurrences only."""
    if not isinstance(spec, dict) or spec.get('id') != 'ex-ie515-3.10':
        return [], [], {'rules': [], 'complete': False, 'notes': []}
    conditions = []
    for party, page, de in (('Exporter', 126, '13 01 018 020'),
                             ('Declarant', 127, '13 05 018 020')):
        bound = _binding(spec, party, page, de)
        for p, actor in enumerate(rows(tree, party), 1):
            for a, address in enumerate(rows(actor, 'Address'), 1):
                for c, country in enumerate(rows(address, 'country'), 1):
                    raw = country.get('text')
                    if raw is None or raw == '':
                        continue
                    trusted = bound and p == a == c == 1 and not country.get('children')
                    conditions.append({
                        'path': f'Declaration/{party}[{p}]/Address[{a}]/country[{c}]',
                        'label': 'Šalis' if trusted else 'country',
                        'de': de if trusted else None, 'rules': [RULE], 'status': 'pending',
                        'reason': REASON if trusted else
                            'Vietinis R1026 taisyklės / schemos ryšys pasikeitęs; ES kriterijus neįvertintas.',
                        'source_pages': [page] if trusted else []})
    return [], conditions, {'rules': [RULE], 'complete': False, 'notes': [NOTE]}
