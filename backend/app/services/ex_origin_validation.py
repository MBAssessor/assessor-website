"""R906LT, iMDAS v3.10 III p.468: source predicate and partial field reporting.

The algorithm does not infer activation from a local date or TPendDate.
The public pipeline leaves applicability unconfirmed. Direct unit tests may
explicitly assume applicability; that assumption is not a deployment fact.
"""
from datetime import date
import re
import sqlite3

from app.services.ex_goods_validation import FieldChecks, dated_lists, rows

PAGES = {'R906LT': [468]}
LISTS = {'426COM', '446COM', '8CMP', '419COM'}
REGION_PAGES = {'R970LT': [482]}


def region_required(country):
    """R970 predicate for one validated country; unknown is not non-LT."""
    return None if country is None else country == 'LT'


def validate_region_conditions(spec, tree, existing_issues=(), unavailable_lists=(), *, on=None):
    """R970LT: LT origin requires this item's region and dated 7LT membership.

    The lookup day is the existing classifier snapshot day, not a customs
    validation date or an R906 activation assumption. No foreign geography
    or requirement/prohibition for non-LT origin is inferred.
    """
    if spec['id'] != 'ex-ie515-3.10':
        return [], [], {'rules': [], 'complete': False, 'unavailable_lists': [], 'notes': []}
    try:
        if not isinstance(on, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', on):
            raise ValueError
        date.fromisoformat(on)
        codes, missing = dated_lists({'419COM', '7LT'}, on)
    except (ValueError, OSError, sqlite3.Error):
        codes, missing = {}, ['419COM', '7LT']
    checks = FieldChecks(spec, existing_issues, set(unavailable_lists) | set(missing), REGION_PAGES)
    for sn, shipment in enumerate(rows(tree, 'GoodsShipment'), 1):
        for gi, item in enumerate(rows(shipment, 'GoodsItem'), 1):
            gp = f'Declaration/GoodsShipment[{sn}]/GoodsItem[{gi}]'
            countries = rows(item, 'countryOfOrigin')
            country = None
            if len(countries) == 1:
                raw = countries[0].get('text', '')
                if (checks.known(item, gp, 'countryOfOrigin') == raw and len(raw) == 2
                        and raw in codes.get('419COM', set())):
                    country = raw
            required = region_required(country)
            path = gp + '/regionOfDispatch[1]'
            reason = 'Kai tos pačios prekės kilmės šalis LT, regionas privalomas ir turi būti iš galiojančio 7LT žinyno. '
            if required is None:
                checks.condition(path, 'R970LT', 'pending', reason + 'Šios prekės kilmės šalis dar nežinoma arba nepatikrinta.')
            elif required is False:
                checks.condition(path, 'R970LT', 'optional', reason + 'Patikrinta šios prekės kilmės šalis nėra LT; ši taisyklė regiono nereikalauja ir nedraudžia.')
            else:
                regions = rows(item, 'regionOfDispatch')
                used = any(row.get('text', '').strip() for row in regions)
                raw = regions[0].get('text', '') if len(regions) == 1 else ''
                if not used:
                    c = checks.condition(path, 'R970LT', 'required', reason)
                    checks.issue(c, 'Privaloma užpildyti šios LT kilmės prekės regioną iš 7LT žinyno.')
                elif (len(regions) != 1 or not re.fullmatch(r'[!-~]{1,9}', raw)
                      or path in checks.invalid or path.removesuffix('[1]') in checks.invalid):
                    checks.condition(path, 'R970LT', 'pending', reason + 'Regiono formatas dar netinkamas; jo formato pastabos vertinamos atskirai.')
                elif '7LT' in checks.unavailable or 'snapshot' in checks.unavailable:
                    checks.condition(path, 'R970LT', 'pending', reason + '7LT reikšmių šiai paieškos datai negalima patikrinti.')
                else:
                    c = checks.condition(path, 'R970LT', 'required', reason)
                    if raw not in codes.get('7LT', set()):
                        checks.issue(c, 'Šios LT kilmės prekės regionas turi būti galiojanti 7LT reikšmė.')
    return checks.issues, checks.conditions, {
        'rules': list(REGION_PAGES), 'complete': False, 'unavailable_lists': missing,
        'pending_fields': len({c['path'] for c in checks.conditions if c['status'] == 'pending'}), 'notes': []}


def origin_required(declaration_type, procedure, additional_codes, region_declared):
    """True/False/None from validated inputs for ONE item; None means unknown.

    An independent known TRUE wins over unknown inputs. Missing required type
    or procedure cannot produce a usable FALSE even if another term disproves
    a particular conjunction. An absent optional collection is an empty list;
    an invalid member is None, not a non-E code.
    """
    def both(a, b):
        return False if a is False or b is False else True if a is True and b is True else None

    def either(values):
        return True if any(v is True for v in values) else None if any(v is None for v in values) else False

    def is_in(v, choices):
        return None if v is None else v in choices

    e = either([None if code is None else code.startswith('E') for code in additional_codes])
    result = either([both(is_in(declaration_type, {'EX'}), is_in(procedure, {'21', '22'})),
                     both(is_in(declaration_type, {'CO'}), is_in(procedure, {'76', '77'})),
                     e, region_declared])
    return None if result is not True and (declaration_type is None or procedure is None) else result


def validate_origin_conditions(spec, tree, existing_issues=(), unavailable_lists=(), *, on=None, rule_applies=None):
    """Use existing report shape. rule_applies=True is an explicit internal test
    assumption; public form-check never supplies it or exposes an activation
    field. Unknown applicability always reports pending without a rejection.
    """
    if spec['id'] != 'ex-ie515-3.10':
        return [], [], {'rules': [], 'complete': False, 'unavailable_lists': [], 'notes': []}
    try:
        if not isinstance(on, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', on):
            raise ValueError
        date.fromisoformat(on)
        codes, missing = dated_lists(LISTS, on)
    except (ValueError, OSError, sqlite3.Error):
        codes, missing = {}, sorted(LISTS)
    checks = FieldChecks(spec, existing_issues, set(unavailable_lists) | set(missing), PAGES)

    def known_code(node, parent, tag):
        entries = rows(node, tag)
        if len(entries) != 1:
            return None
        raw = entries[0].get('text', '')
        schema = checks.schema(parent + '/' + tag + '[1]')
        facets = schema.get('facets', {})
        known = checks.known(node, parent, tag)
        if known is None or raw != known or raw not in codes.get(schema['codelist'], set()):
            return None
        if 'length' in facets and len(raw) != int(facets['length']):
            return None
        if 'maxLength' in facets and len(raw) > int(facets['maxLength']):
            return None
        return raw

    declaration_type = known_code(tree, 'Declaration', 'declarationType')
    for sn, shipment in enumerate(rows(tree, 'GoodsShipment'), 1):
        for gi, item in enumerate(rows(shipment, 'GoodsItem'), 1):
            gp = f'Declaration/GoodsShipment[{sn}]/GoodsItem[{gi}]'
            procedures = rows(item, 'Procedure')
            procedure = known_code(procedures[0], gp + '/Procedure[1]', 'requestedProcedure') if len(procedures) == 1 else None
            additional = [known_code(row, gp + f'/AdditionalProcedure[{i}]', 'additionalProcedure')
                          for i, row in enumerate(rows(item, 'AdditionalProcedure'), 1)]
            regions = rows(item, 'regionOfDispatch')
            region = False if not regions else None
            if len(regions) == 1:
                raw = regions[0].get('text', '')
                path = gp + '/regionOfDispatch[1]'
                if (re.fullmatch(r'[!-~]{1,9}', raw) and path not in checks.invalid
                        and path.removesuffix('[1]') not in checks.invalid):
                    region = True
            required = origin_required(declaration_type, procedure, additional, region)
            reason = ('Tos pačios prekės kilmės šalies reikia, kai EX ir procedūra21/22, CO ir procedūra76/77, '
                      'yra galiojantis E* papildomos procedūros kodas arba deklaruotas tinkamas regionas. ')
            reason += ('Šios prekės predikatas nustatytas: true. ' if required is True else
                       'Šios prekės predikatas nustatytas: false. ' if required is False else
                       'Šios prekės predikatas nežinomas: trūksta tinkamų trigerio duomenų arba žinyno. ')
            if rule_applies is not True:
                checks.condition(gp + '/countryOfOrigin[1]', 'R906LT', 'pending', reason +
                    'Oficialus taisyklės aktyvinimo ir tikslinės aplinkos taikymo pagrindas nepatvirtintas. '
                    'Vietos data ir TPendDate jo neatstoja; privalomumo klaida netaikoma.')
            elif required is None:
                checks.condition(gp + '/countryOfOrigin[1]', 'R906LT', 'pending', reason)
            elif required is False:
                checks.condition(gp + '/countryOfOrigin[1]', 'R906LT', 'optional', reason)
            else:
                countries = rows(item, 'countryOfOrigin')
                used = any(row.get('text', '').strip() for row in countries)
                valid_country = known_code(item, gp, 'countryOfOrigin')
                if used and valid_country is None:
                    checks.condition(gp + '/countryOfOrigin[1]', 'R906LT', 'pending', reason +
                        'Nurodyta šalis dar netinkama arba nepatikrinta. Jos formato/kodyno pastabos vertinamos atskirai.')
                else:
                    condition = checks.condition(gp + '/countryOfOrigin[1]', 'R906LT', 'required', reason)
                    if not used:
                        checks.issue(condition, 'Privaloma užpildyti šios prekės kilmės šalį. ' + reason)
    return checks.issues, checks.conditions, {
        'rules': list(PAGES), 'complete': False, 'unavailable_lists': missing,
        'pending_fields': len({c['path'] for c in checks.conditions if c['status'] == 'pending'}),
        'notes': ['R906LT predikato algoritmas įgyvendintas; viešame form-check aktyvus taikymas '
                  'lieka pending, kol oficialus aktyvinimo/aplinkos pagrindas nepatvirtintas. '
                  'Tai ne TPendDate ar pilnos verslo validacijos patvirtinimas.']}
