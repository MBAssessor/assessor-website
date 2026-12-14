"""IE515 R1233LT: duplicate identities within each XML collection (III p. 517).

Sequence numbers, quantities and unrelated fields do not define these identities.
The canonical tree is never deduplicated, renumbered or otherwise changed.
"""
from datetime import date
import re
from app.services.ex_goods_validation import FieldChecks, dated_lists, rows, value

PAGES = {'R1233LT': [517]}
KEYS = {
    'Authorisation': ('type', 'referenceNumber'),
    # R1233LT calls this goodsItemNumber. The IE515 data element 12 01 007 000
    # is named goodsItemIdentifier in the table (III p. 143) and XML schema.
    'PreviousDocument': ('type', 'referenceNumber', 'goodsItemIdentifier', 'typeOfPackages', 'measurementUnitAndQualifier'),
    'AdditionalInformation': ('code', 'text'),
    'SupportingDocument': ('type', 'referenceNumber', 'documentLineItemNumber'),
    'AdditionalReference': ('type', 'referenceNumber'),
    'TransportDocument': ('type', 'referenceNumber'),
}
DESCRIPTIONS = {
    'Authorisation': 'leidimo rūšis ir numeris',
    'PreviousDocument': 'dokumento rūšis, numeris, nurodomos prekės numeris, pakuotės rūšis ir matavimo vienetas',
    'AdditionalInformation': 'papildomos informacijos kodas ir paaiškinimas',
    'SupportingDocument': 'dokumento rūšis, numeris ir dokumento prekės eilutės numeris',
    'AdditionalReference': 'papildomos nuorodos rūšis ir numeris',
    'TransportDocument': 'transporto dokumento rūšis ir numeris',
}


def validate_duplicate_conditions(spec, tree, existing_issues=(), unavailable_lists=()):
    if spec['id'] != 'ex-ie515-3.10':
        return [], [], {'rules': [], 'complete': False, 'notes': []}
    day = date.today().isoformat()
    # The list differs between header and item Authorisation (412COM/486COM).
    identifiers = set()
    def collect(schema):
        if schema['tag'] in KEYS:
            identifiers.update(c['codelist'] for c in schema['children']
                               if c['tag'] in KEYS[schema['tag']] and c.get('codelist'))
        for child in schema['children']:
            collect(child)
    collect(spec['tree'])
    codes, missing = dated_lists(identifiers, day)
    checks = FieldChecks(spec, existing_issues, set(unavailable_lists) | set(missing), PAGES)

    def key_part(doc, parent, schema):
        tag = schema['tag']
        raw = value(doc, tag)
        # Empty optional key components are real absence, not an unknown value.
        if not raw and not schema['min']:
            return '', True
        if not raw or checks.known(doc, parent, tag) is None:
            return None, False
        if schema.get('codelist') and raw not in codes.get(schema['codelist'], set()):
            return None, False
        facets = schema.get('facets', {})
        if facets.get('base') in {'integer', 'int', 'nonNegativeInteger', 'positiveInteger'}:
            if not re.fullmatch(r'[+-]?[0-9]+', raw):
                return None, False
            digits = raw.lstrip('+-').lstrip('0') or '0'
            if len(digits) > int(facets.get('totalDigits', '10')):
                return None, False
            number = int(('-' if raw.startswith('-') else '') + digits)
            if ('minExclusive' in facets and number <= int(facets['minExclusive'])) or \
               ('minInclusive' in facets and number < int(facets['minInclusive'])):
                return None, False
            # XSD integer value equality: 01 and +1 are the same key value.
            return str(number), True
        return raw, True

    def collection(schema, documents, parent):
        tag = schema['tag']
        fields = {c['tag']: c for c in schema['children']}
        # Header PreviousDocument has only type + number; absent XML fields
        # are not invented, and no key is compared across collection levels.
        identity = [field for field in KEYS[tag] if field in fields]
        seen = {}
        anchor = 'code' if tag == 'AdditionalInformation' else 'referenceNumber'
        description = ('dokumento rūšis ir numeris' if tag == 'PreviousDocument' and 'goodsItemIdentifier' not in fields
                       else DESCRIPTIONS[tag])
        reason = 'Šiame sąraše negali kartotis ' + description + '. Įrašo eilės numeris pasikartojimo nepanaikina.'
        for index, doc in enumerate(documents, 1):
            path = parent + f'/{tag}[{index}]'
            parts, invalid = [], []
            for field in identity:
                part, known = key_part(doc, path, fields[field])
                parts.append(part)
                if not known:
                    invalid.append(field)
            if invalid:
                checks.condition(path + '/' + invalid[0] + '[1]', 'R1233LT', 'pending',
                    'Pasikartojimui nustatyti patikslinkite įrašo tapatybę nusakančius laukus ir jų kodus. ' + reason)
                continue
            key = tuple(parts)
            condition = checks.condition(path + '/' + anchor + '[1]', 'R1233LT', 'constraint', reason)
            if key in seen:
                checks.issue(condition, f'Šis įrašas kartojasi su šio sąrašo {seen[key]} eilute: sutampa {description}. Patikrinkite abu įrašus; duomenys automatiškai nešalinami.')
            else:
                seen[key] = index

    def walk(schema, node, path):
        for child_schema in schema['children']:
            children = rows(node, child_schema['tag'])
            if child_schema['tag'] in KEYS and children:
                collection(child_schema, children, path)
            for index, child in enumerate(children, 1):
                if child_schema['children']:
                    walk(child_schema, child, path + '/' + child_schema['tag'] + f'[{index}]')
    walk(spec['tree'], tree, 'Declaration')
    return checks.issues, checks.conditions, {
        'rules': list(PAGES), 'complete': False, 'on': day, 'unavailable_lists': missing,
        'notes': [], 'pending_fields': len({c['path'] for c in checks.conditions if c['status'] == 'pending'})}
