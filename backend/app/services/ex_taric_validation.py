"""IE515 R1131LT: first excise base unit and dated 46LT export correlation.

iMDAS v3.10 III p.505 defines exact HS6 + CN2 + '00', code6='1',
code2 + optional code3. It does not specify R1028LT's country selection.
This read-only check neither calculates tax nor certifies commodity validity.
"""
from contextlib import closing
from datetime import date
import json
import re
import sqlite3

from app.services.ex_goods_validation import FieldChecks, SNAPSHOT, dated_lists, rows, value

PAGES = {'R1131LT': [505]}


def export_units(day):
    """None means unusable data; an empty lookup for one code means no matching row."""
    try:
        if not SNAPSHOT.is_file():
            return None
        with closing(sqlite3.connect(SNAPSHOT.as_uri() + '?mode=ro', uri=True)) as db:
            catalog = db.execute("SELECT kind,count FROM lists WHERE id='46LT'").fetchone()
            if not catalog or catalog[0] != 'Correlation' or not catalog[1]:
                return None
            count = db.execute("SELECT count(*) FROM entries WHERE list_id='46LT'").fetchone()[0]
            if count != catalog[1]:
                return None
            active = db.execute("SELECT attributes FROM entries WHERE list_id='46LT' AND (valid_from='' OR valid_from<=?) AND (valid_to='' OR valid_to>=?)", (day,day)).fetchall()
        if not active:
            return None
        result = {}
        for raw, in active:
            item = json.loads(raw)
            if not isinstance(item, dict):
                return None
            code, direction = item.get('code1'), item.get('code6')
            if not isinstance(code, str) or not re.fullmatch(r'[0-9]{10}', code) or direction not in ('0','1'):
                return None
            if direction != '1':
                continue
            unit, qualifier = item.get('code2'), item.get('code3','')
            if (not isinstance(unit,str) or not re.fullmatch(r'[A-Z0-9]{3}',unit)
                    or not isinstance(qualifier,str) or not re.fullmatch(r'[A-Z0-9]?',qualifier)):
                return None
            result.setdefault(code,set()).add(unit + qualifier)
        return result
    except (OSError, sqlite3.Error, ValueError, TypeError):
        return None


def validate_taric_conditions(spec, tree, existing_issues=(), unavailable_lists=()):
    if spec['id'] != 'ex-ie515-3.10':
        return [], [], {'rules': [], 'complete': False, 'notes': []}
    day = date.today().isoformat()
    try:
        codes, missing = dated_lists({'9CMP','24CMP'}, day)
    except (OSError, sqlite3.Error):
        codes, missing = {}, ['9CMP','24CMP']
    checks = FieldChecks(spec, existing_issues, set(unavailable_lists) | set(missing), PAGES)
    correlations, loaded, relevant = None, False, False
    unavailable = set(missing)

    for sn, shipment in enumerate(rows(tree,'GoodsShipment'),1):
        for gi, item in enumerate(rows(shipment,'GoodsItem'),1):
            gp = f'Declaration/GoodsShipment[{sn}]/GoodsItem[{gi}]'
            for ti, tax in enumerate(rows(item,'DutiesAndTaxes'),1):
                tp = gp + f'/DutiesAndTaxes[{ti}]'
                bases = rows(tax,'TaxBase')
                if not bases or not value(bases[0],'measurementUnitAndQualifier'):
                    continue  # R1131LT never creates a new requirement for an absent unit.
                bp = tp + '/TaxBase[1]'
                path = bp + '/measurementUnitAndQualifier[1]'
                def condition(status, reason):
                    return checks.condition(path,'R1131LT',status,reason)
                kind = checks.known(tax,tp,'taxType')
                if kind not in codes.get('9CMP',set()):
                    kind = None
                if kind is None:
                    condition('pending','Matavimo vieneto sąsajai su prekės kodu nustatyti reikia galiojančios mokesčio rūšies (9CMP). Nežinoma rūšis nelaikoma akcizo išimtimi.')
                    relevant = True
                    continue
                if kind != '100':
                    continue
                relevant = True
                unit = checks.known(bases[0],bp,'measurementUnitAndQualifier')
                if unit not in codes.get('24CMP',set()):
                    condition('pending','Pirmos akcizo bazės matavimo vieneto sąsajai patikrinti reikia galiojančio 24CMP kodo. Klaidinga ar negaliojanti reikšmė nepakeičiama automatiškai.')
                    continue
                commodities = rows(item,'CommodityCode')
                cp = gp + '/CommodityCode[1]'
                commodity = commodities[0] if len(commodities) == 1 else {}
                hs = checks.known(commodity,cp,'harmonisedSystemSubheadingCode')
                cn = checks.known(commodity,cp,'combinedNomenclatureCode')
                if not hs or not cn or not re.fullmatch(r'[0-9]{6}',hs) or not re.fullmatch(r'[0-9]{2}',cn):
                    condition('pending','Įrašykite šios prekės 6 skaitmenų SS ir 2 skaitmenų KN kodą (33 langelyje). Pagal juos tikrinamas pirmos akcizo bazės matavimo vienetas; kitos prekės kodas nenaudojamas.')
                    continue
                if not loaded:
                    correlations = None if {'46LT','snapshot'} & checks.unavailable else export_units(day)
                    loaded = True
                if correlations is None:
                    unavailable.add('46LT')
                    condition('pending','46LT prekių kodų ir matavimo vienetų sąsajų žinynas nepasiekiamas arba jo duomenys netinkami patikros datai. Vieneto atitiktis nepatvirtinta.')
                    continue
                code = hs + cn + '00'
                expected = correlations.get(code,set())
                if not expected:
                    condition('optional',f'46LT žinyne patikros dieną {day} nėra tikslaus eksporto ryšio kodui {code}. R1131LT vieneto palyginimas netaikomas; tai nepatvirtina prekės kodo galiojimo.')
                    continue
                if len(expected) != 1:
                    condition('pending',f'46LT kodui {code} pateikia kelis skirtingus eksporto vienetus. Vienareikšmė sąsaja nenustatyta; reikšmė automatiškai neparenkama.')
                    continue
                required, = expected
                if required not in codes.get('24CMP',set()):
                    condition('pending',f'46LT kodui {code} nurodo {required}, tačiau šio vieneto nėra galiojančiame 24CMP žinyne. Reikia suderintų žinyno duomenų.')
                    continue
                c = condition('constraint',f'Prekės {hs + cn} pirmos akcizo (100) bazės matavimo vienetas turi būti {required} pagal 46LT eksporto ryšį {code} (patikros data {day}).')
                if unit != required:
                    checks.issue(c,f'Įrašytas {unit}, o prekės kodui {hs + cn} pagal 46LT reikia {required}. Patikrinkite šios prekės kodą ir pirmos akcizo bazės matavimo vienetą.')

    return checks.issues, checks.conditions, {
        'rules':list(PAGES), 'complete':False, 'on':day,
        'unavailable_lists':sorted(unavailable),
        'pending_fields':len({c['path'] for c in checks.conditions if c['status']=='pending'}),
        'notes':['Pirmos akcizo bazės matavimo vienetas siejamas su tos prekės kodu pagal galiojančias 46LT eksporto eilutes. Tai nepatvirtina prekės klasifikavimo, tarifo ar mokesčio apskaičiavimo.'] if relevant else [],
    }
