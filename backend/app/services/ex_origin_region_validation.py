"""R970LT: per-item LT origin / dated7LT requirement; read-only draft diagnostics."""

from datetime import date
import re
import sqlite3
from app.services.ex_goods_validation import FieldChecks, dated_lists, rows
REGION_PAGES = {"R970LT": [482]}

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
