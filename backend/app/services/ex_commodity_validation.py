"""IE515 v3.10 R942LT, volume III p.478: dated export commodity-code check.

Uses the existing local classifier check date, not customs validationDate.
No TPendDate branch, code selection, data mutation or submission approval.
"""
from datetime import date
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3

from app.services.ex_goods_validation import FieldChecks, rows

PAGES = {'R942LT': [478]}
SNAPSHOT = Path(__file__).resolve().parents[1] / 'customs/reference/imdas-20260925.sqlite'
SUPPLEMENTARY_PAGES = {'R1028LT': [499]}


def taric_provides_supplementary(code, correlations, destination):
    """R1028 predicate over dated rows; None is unknown, '' absent destination.

    A matching country-independent export row proves TRUE independently of
    destination. Correlation attributes missing from the official row format
    remain unknown, never a guessed measurement unit or country association.
    """
    if code is None or correlations is None:
        return None
    unknown = False
    for row in correlations:
        if not isinstance(row, dict) or not isinstance(row.get('code1'), str):
            unknown = True
            continue
        if row['code1'] != code:
            continue
        if row.get('code6') == '0':
            continue
        country = row.get('code4', '')  # Absent optional XML attribute means empty.
        if (row.get('code6') != '1' or not isinstance(country, str)
                or not isinstance(row.get('code2'), str) or not row['code2']):
            unknown = True
            continue
        if country == '' or (destination is not None and country == destination):
            return True
        if destination is None:
            unknown = True
    return None if unknown else False


def supplementary_status(provided, additional_type):
    """Use the formal R1028 list (III p.499), not its error-message text.

    Volume I p.9 distinguishes the formal rule from error messages. Z is
    listed only in the latter; it adds no requiredness under this rule.
    Optional here is not a whole-document business-validity conclusion.
    """
    if provided is None:
        return 'pending'
    if provided is False:
        return 'prohibited'
    if additional_type is None:
        return 'pending'
    return 'required' if additional_type in {'A', 'D', 'X', 'Y', 'U', 'V'} else 'optional'


def validate_supplementary_conditions(spec, tree, existing_issues=(), unavailable_lists=(), *, on=None):
    """Existing partial form contract; dated46LT, no live TARIC or TP date."""
    if spec['id'] != 'ex-ie515-3.10':
        return [], [], {'rules': [], 'complete': False, 'unavailable_lists': [], 'notes': []}
    correlations = None
    simple = {}
    missing = set()
    try:
        if not isinstance(on, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', on):
            raise ValueError
        date.fromisoformat(on)
        with closing(sqlite3.connect(SNAPSHOT.as_uri() + '?mode=ro', uri=True)) as db:
            kinds = dict(db.execute('SELECT id,kind FROM lists'))
            for name in ['419COM', '17CMP']:
                expected_kind = 'Country' if name == '419COM' else 'SimpleItem'
                simple[name] = {r[0] for r in db.execute(
                    "SELECT code FROM entries WHERE list_id=? AND (valid_from='' OR valid_from<=?) "
                    "AND (valid_to='' OR valid_to>=?)", (name, on, on))} if kinds.get(name) == expected_kind else set()
                if not simple[name]:
                    missing.add(name)
            if kinds.get('46LT') == 'Correlation' and not {'46LT', 'snapshot'} & set(unavailable_lists):
                raw_rows = db.execute("SELECT attributes FROM entries WHERE list_id='46LT' "
                    "AND (valid_from='' OR valid_from<=?) AND (valid_to='' OR valid_to>=?)", (on, on)).fetchall()
                if raw_rows:
                    correlations = []
                    for (raw,) in raw_rows:
                        try:
                            correlations.append(json.loads(raw))
                        except (TypeError, ValueError):
                            correlations.append(None)
    except (ValueError, OSError, sqlite3.Error):
        correlations = None
        simple = {}
        missing.update({'419COM', '17CMP'})
    if correlations is None:
        missing.add('46LT')
    checks = FieldChecks(spec, existing_issues, set(unavailable_lists) | missing, SUPPLEMENTARY_PAGES)

    def known_simple(node, parent, tag):
        entries = rows(node, tag)
        if len(entries) != 1:
            return None
        raw = entries[0].get('text', '')
        name = checks.schema(parent + '/' + tag + '[1]').get('codelist')
        return raw if raw == checks.known(node, parent, tag) and raw in simple.get(name, set()) else None

    def destination(node, parent):
        if not any(row.get('text', '').strip() for row in rows(node, 'countryOfDestination')):
            return ''
        return known_simple(node, parent, 'countryOfDestination')

    additional = known_simple(tree, 'Declaration', 'additionalDeclarationType')
    for sn, shipment in enumerate(rows(tree, 'GoodsShipment'), 1):
        sp = f'Declaration/GoodsShipment[{sn}]'
        shipment_destination = destination(shipment, sp)
        for gi, item in enumerate(rows(shipment, 'GoodsItem'), 1):
            gp = sp + f'/GoodsItem[{gi}]'
            groups = rows(item, 'CommodityCode')
            code = None
            if len(groups) == 1:
                cp = gp + '/CommodityCode[1]'
                hs = checks.known(groups[0], cp, 'harmonisedSystemSubheadingCode')
                cn = checks.known(groups[0], cp, 'combinedNomenclatureCode')
                if (len(rows(groups[0], 'harmonisedSystemSubheadingCode')) == 1
                        and len(rows(groups[0], 'combinedNomenclatureCode')) == 1
                        and isinstance(hs, str) and re.fullmatch(r'[0-9]{6}', hs)
                        and isinstance(cn, str) and re.fullmatch(r'[0-9]{2}', cn)
                        and rows(groups[0], 'harmonisedSystemSubheadingCode')[0].get('text', '') == hs
                        and rows(groups[0], 'combinedNomenclatureCode')[0].get('text', '') == cn):
                    code = hs + cn + '00'
            item_destination = destination(item, gp)
            # R740 forbids simultaneous levels in each source branch. Do not
            # select an arbitrary level or infer its TP-dependent other parts.
            dest = (None if item_destination != '' and shipment_destination != ''
                    else item_destination if shipment_destination == '' else shipment_destination)
            provided = taric_provides_supplementary(code, correlations, dest)
            status = supplementary_status(provided, additional)
            reason = (f'R1028 naudoja šios prekės HS+KN+00 ({code or "nenustatytas"}), '
                      f'46LT eksporto code6=1 ir paskirties šalies sąryšį patikros dieną {on}. ')
            if status == 'pending':
                reason += ('Trūksta patikrintų kodo, sąryšio, paskirties ar papildomo tipo duomenų; '
                           'nežinomi duomenys nėra neigiamas atsakymas. ')
            else:
                reason += ('TARIC šiame sąryšyje papildomų vienetų nepateikia: laukas nepildomas. ' if status == 'prohibited' else
                           'TARIC pateikia papildomus vienetus ir šiam tipui jų reikia. ' if status == 'required' else
                           'TARIC pateikia papildomus vienetus, bet ši taisyklė šiam patikrintam tipui jų nereikalauja. ')
            if status == 'required' and any(r.get('text', '').strip() for r in rows(item, 'supplementaryUnits')) and checks.number(item, gp, 'supplementaryUnits') is None:
                checks.condition(gp + '/supplementaryUnits[1]', 'R1028LT', 'pending', reason + 'Įvestas kiekis dar netinkamo formato; jo formato pastabos atskirai.')
            else:
                checks.field(item, gp, 'supplementaryUnits', 'R1028LT', status, reason)
    return checks.issues, checks.conditions, {
        'rules': list(SUPPLEMENTARY_PAGES), 'complete': False, 'on': on,
        'unavailable_lists': sorted(missing),
        'pending_fields': len({c['path'] for c in checks.conditions if c['status'] == 'pending'}), 'notes': []}


def validate_commodity_conditions(spec, tree, existing_issues=(), unavailable_lists=(), *, on=None):
    if spec['id'] != 'ex-ie515-3.10':
        return [], [], {'rules': [], 'complete': False, 'unavailable_lists': [], 'notes': []}
    checks = FieldChecks(spec, existing_issues, unavailable_lists, PAGES)
    available = False
    db = None
    missing = []
    cache = {}
    # The caller supplies the date already used by classifier_checks. Never
    # substitute a missing date with the message's timestamp or a guessed TP date.
    try:
        if not isinstance(on, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', on):
            raise ValueError
        date.fromisoformat(on)
        if SNAPSHOT.is_file() and '16LT' not in checks.unavailable and 'snapshot' not in checks.unavailable:
            db = sqlite3.connect(SNAPSHOT.as_uri() + '?mode=ro', uri=True)
            meta = db.execute("SELECT kind FROM lists WHERE id='16LT'").fetchone()
            available = bool(meta and meta[0] == 'CommodityCode' and db.execute(
                "SELECT 1 FROM entries WHERE list_id='16LT' AND (valid_from='' OR valid_from<=?) "
                "AND (valid_to='' OR valid_to>=?) LIMIT 1", (on, on)).fetchone())
    except (ValueError, sqlite3.Error):
        available = False
    if not available:
        missing.append('16LT')

    def eligible(code):
        if code in cache:
            return cache[code]
        uncertain = False
        try:
            found = db.execute(
                "SELECT attributes FROM entries WHERE list_id='16LT' AND code=? "
                "AND (valid_from='' OR valid_from<=?) AND (valid_to='' OR valid_to>=?)",
                (code, on, on)).fetchall()
            for (raw,) in found:
                try:
                    attributes = json.loads(raw)
                    if (not isinstance(attributes, dict) or attributes.get('code') != code
                            or attributes.get('export') not in ('0', '1')
                            or not isinstance(attributes.get('suffix'), str)
                            or not attributes['suffix']):
                        uncertain = True
                        continue
                    if attributes['export'] == '1' and attributes['suffix'] == '80':
                        cache[code] = True
                        return True
                except (TypeError, ValueError):
                    uncertain = True
        except sqlite3.Error:
            uncertain = True
        cache[code] = None if uncertain else False
        return cache[code]

    try:
        for sn, shipment in enumerate(rows(tree, 'GoodsShipment'), 1):
            for gi, item in enumerate(rows(shipment, 'GoodsItem'), 1):
                cp = f'Declaration/GoodsShipment[{sn}]/GoodsItem[{gi}]/CommodityCode'
                groups = rows(item, 'CommodityCode')
                if len(groups) != 1:
                    checks.condition(cp, 'R942LT', 'pending',
                        'Kodo tinkamumui patikrinti reikia vienos užpildytos prekės kodo grupės. '
                        'Grupės privalomumas tikrinamas atskirai pagal schemą.')
                    continue
                cp += '[1]'
                group = groups[0]
                hs = checks.known(group, cp, 'harmonisedSystemSubheadingCode')
                cn = checks.known(group, cp, 'combinedNomenclatureCode')
                if hs is None or cn is None or len(hs) != 6 or len(cn) != 2:
                    tag = 'harmonisedSystemSubheadingCode' if hs is None or len(hs) != 6 else 'combinedNomenclatureCode'
                    checks.condition(cp + '/' + tag + '[1]', 'R942LT', 'pending',
                        'Reikia tinkamai užpildyto 6 simbolių HS kodo ir 2 simbolių KN dalies. '
                        'Trūkstamos arba kitomis patikromis netinkamos reikšmės nelaikomos patikrintu kodu.')
                    continue
                code = hs + cn + '00'
                accepted = eligible(code) if available else None
                reason = (f'HS ir KN dalys su TARIC dalimi 00 sudaro {code}; patikros dieną {on} '
                          '16LT turi būti galiojanti to kodo eilutė su export=1 ir suffix=80.')
                if accepted is None:
                    reason += ' Tinkamumas nenustatytas: trūksta patikros datos, 16LT šaltinio arba jo kodo atributų.'
                condition = checks.condition(cp + '/harmonisedSystemSubheadingCode[1]', 'R942LT',
                                             'pending' if accepted is None else 'constraint', reason)
                if accepted is False:
                    checks.issue(condition, f'Prekės kodas {code} neatitinka eksporto žinyno 16LT reikalavimų '
                                 f'patikros dieną {on}: reikia galiojančio kodo su export=1 ir suffix=80.')
    finally:
        if db is not None:
            db.close()
    return checks.issues, checks.conditions, {
        'rules': list(PAGES), 'complete': False, 'on': on, 'unavailable_lists': missing,
        'pending_fields': len({c['path'] for c in checks.conditions if c['status'] == 'pending'}),
        'notes': ['R942LT naudoja turimą vietinį 16LT ir esamą classifier_checks patikros datą. '
                  'Tai nepatvirtina naujausio žinyno ar muitinės validationDate ir visų verslo taisyklių.']}
