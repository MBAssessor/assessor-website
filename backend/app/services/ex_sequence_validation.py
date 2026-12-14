"""IE515 R589LT: each marked collection starts at 1 and increments by 1.

The v3.10 volume III rule begins on p. 426 and continues on p. 427.
Check each actual parent instance independently, retaining its saved row order.
This partial diagnostic never sorts, renumbers, mutates or approves submission.
"""
import re

from app.services.ex_goods_validation import FieldChecks, rows, value

PAGES = {'R589LT': [426, 427]}


def validate_sequence_conditions(spec, tree, existing_issues=(), unavailable_lists=()):
    if spec['id'] != 'ex-ie515-3.10':
        return [], [], {'rules': [], 'complete': False, 'notes': []}
    checks = FieldChecks(spec, existing_issues, (), PAGES)

    def collection(schema, entries, parent):
        field = next((c for c in schema['children'] if c['tag'] == 'sequenceNumber'
                      and 'R589LT' in c['rules'] and not c['system']), None)
        if field is None or schema['max'] <= 1:
            return
        seen = {}
        for index, entry in enumerate(entries, 1):
            path = parent + f"/{schema['tag']}[{index}]/sequenceNumber[1]"
            raw = value(entry, 'sequenceNumber')
            # Use XSD integer value equality (+01 == 1), not string equality.
            # Strip leading zeroes before int() so oversized lexical inputs
            # cannot exceed Python's conversion limit or masquerade as gaps.
            digits = raw.lstrip('+-').lstrip('0') or '0'
            known = (len(rows(entry, 'sequenceNumber')) == 1
                     and re.fullmatch(r'[+-]?[0-9]+', raw) is not None
                     and len(digits) <= int(field.get('facets', {}).get('totalDigits', '5'))
                     and path not in checks.invalid
                     and path.removesuffix('[1]') not in checks.invalid)
            reason = ('Kiekvieno atskiro šios grupės sąrašo eilės numeriai turi būti '
                      'unikalūs ir nuoseklūs nuo 1, didėjant po 1 pagal įrašų tvarką. '
                      f'Šios eilutės numeris turi būti {index}.')
            condition = checks.condition(path, 'R589LT', 'constraint' if known else 'pending',
                reason if known else 'Numeracijai patikrinti reikia užpildyto, schemą atitinkančio sveikojo eilės numerio. ' + reason)
            if not known:
                continue
            number = int(('-' if raw.startswith('-') else '') + digits)
            duplicate = seen.get(number)
            if number != index:
                message = f'Eilės numeris {raw} neatitinka šios eilutės numerio {index}.'
                if duplicate is not None:
                    message += f' Jis kartojasi su šio sąrašo {duplicate} eilute.'
                checks.issue(condition, message + ' Numeriai ir įrašų tvarka automatiškai nekeičiami.')
            elif duplicate is not None:
                checks.issue(condition, f'Eilės numeris {raw} kartojasi su šio sąrašo {duplicate} eilute. Numeriai automatiškai nekeičiami.')
            seen.setdefault(number, index)

    def walk(schema, node, path):
        for child_schema in schema['children']:
            if child_schema['system']:
                continue
            children = rows(node, child_schema['tag'])
            if child_schema['children']:
                collection(child_schema, children, path)
                for index, child in enumerate(children, 1):
                    walk(child_schema, child, path + f"/{child_schema['tag']}[{index}]")
    walk(spec['tree'], tree, 'Declaration')
    return checks.issues, checks.conditions, {
        'rules': list(PAGES), 'complete': False, 'notes': [],
        'pending_fields': len({c['path'] for c in checks.conditions if c['status'] == 'pending'})}
