"""IE515 v3.10 vehicles and E013 data relationships; not CERTEX verification.

Volume III pp. 472–473, 480–481, 511–512; numeric notation: volume I p. 10.
Shipment E013 / Y797 entries are inherited by each item in that shipment.
Item entries are scoped to that item, never a neighbouring item or document.
"""
from datetime import date
from decimal import Decimal
import re
from app.services.ex_goods_validation import FieldChecks, dated_lists, rows, value

PAGES = {'R919LT': [472], 'R920LT': [472], 'R921LT': [472],
         'R922LT': [472], 'R923LT': [472, 473], 'R963LT': [480, 481],
         'R1212LT': [511, 512]}
CODE_LISTS = {'200NOV', '435COM', '11LT', '3LT', '3CMP', '5CMP'}
ODS_PROCEDURES = {'10', '11', '21', '22', '23', '31'}
CERTEX_NOTICE = ('E013 atveju tikrinami deklaracijos laukų tarpusavio ryšiai. Licencijos galiojimą, '
                 'turėtoją ir likučius muitinė tikrina per CERTEX; ši patikra jų nepatvirtina.')


def numeric_reference(raw):
    """n..16,6 format only. Do not invent an extra value range for a string DE."""
    if not re.fullmatch(r'[+-]?[0-9]+(?:\.[0-9]+)?', raw):
        return False
    number = Decimal(raw)
    if max(0, -number.as_tuple().exponent) > 6:
        return False
    # Work on the exact digits; no context-dependent Decimal.normalize rounding.
    digits = raw.lstrip('+-').split('.')
    significant = (digits[0].lstrip('0') + (digits[1].rstrip('0') if len(digits) == 2 else ''))
    return len(significant) <= 16


def validate_special_conditions(spec, tree, existing_issues=(), unavailable_lists=()):
    if spec['id'] != 'ex-ie515-3.10':
        return [], [], {'rules': [], 'complete': False, 'notes': []}
    day = date.today().isoformat()
    codes, missing = dated_lists(CODE_LISTS, day)
    checks = FieldChecks(spec, existing_issues, set(unavailable_lists) | set(missing), PAGES)
    any_ods = False

    def classified(node, parent, tag):
        code = checks.known(node, parent, tag)
        source = checks.schema(parent + '/' + tag + '[1]').get('codelist')
        return code if source not in CODE_LISTS or code in codes.get(source, set()) else None

    def entries(node, parent, tag):
        return [{'node': n, 'path': parent + f'/{tag}[{i}]',
                 'type': classified(n, parent + f'/{tag}[{i}]', 'type')}
                for i, n in enumerate(rows(node, tag), 1)]

    def reference_fields(found, numeric=False):
        for entry in found:
            c = checks.field(entry['node'], entry['path'], 'referenceNumber', 'R1212LT', 'required',
                'E013 licencijai nurodyta Y797 registracijos nuoroda turi turėti numerį.' if not numeric else
                entry['type'] + ' nuorodoje įrašomas skaičius: iki 16 skaitmenų iš viso ir iki 6 po taško.')
            raw = value(entry['node'], 'referenceNumber')
            if numeric and raw and not numeric_reference(raw):
                checks.issue(c, entry['type'] + ' nuorodos numeris turi atitikti n..16,6 skaičiaus formatą; trupmenai naudokite tašką.')

    def quantity_alternatives(item, gp, doc=None):
        choices = ([(doc['node'], doc['path'], 'quantity')] if doc else []) + [
            (item, gp, 'netMass'), (item, gp, 'supplementaryUnits')]
        numbers = [checks.number(n, p, tag) for n, p, tag in choices]
        satisfied = any(n is not None and n > 0 for n in numbers)
        used = any(value(n, tag) for n, _, tag in choices)
        reason = ('Šios prekės E013 dokumentui reikia bent vieno: šio dokumento kiekio, prekės neto masės arba papildomų matavimo vienetų.' if doc else
                  'Siuntos E013 licencijos atveju šiai prekei reikia neto masės arba papildomų matavimo vienetų. Siuntos dokumento schemoje kiekio lauko nėra.')
        if used and not satisfied:
            reason += ' Įrašytas kiekis dar netinkamas; pasirinkimas nelaikomas patikrintu.'
        conditions = [checks.condition(p + '/' + tag + '[1]', 'R1212LT',
                       'pending' if used and not satisfied else 'alternative', reason) for _, p, tag in choices]
        if not used:
            checks.issue(conditions[0], 'Trūksta E013 kiekio duomenų. ' + reason)

    for sn, shipment in enumerate(rows(tree, 'GoodsShipment'), 1):
        sp = f'Declaration/GoodsShipment[{sn}]'
        shipment_docs = entries(shipment, sp, 'SupportingDocument')
        shipment_refs = entries(shipment, sp, 'AdditionalReference')
        shipment_ods = [d for d in shipment_docs if d['type'] == 'E013']
        any_ods |= bool(shipment_ods)
        for gi, item in enumerate(rows(shipment, 'GoodsItem'), 1):
            gp = sp + f'/GoodsItem[{gi}]'
            commodities = rows(item, 'CommodityCode')
            commodity = commodities[0] if commodities else {}
            cp = gp + '/CommodityCode[1]'
            hs = classified(commodity, cp, 'harmonisedSystemSubheadingCode')
            cn = checks.known(commodity, cp, 'combinedNomenclatureCode')
            complete_code = bool(hs and cn and re.fullmatch(r'[0-9]{6}', hs) and re.fullmatch(r'[0-9]{2}', cn))
            vehicle_required = complete_code and '200NOV' not in checks.unavailable and any(
                (hs + cn).startswith(prefix) for prefix in codes.get('200NOV', set()))
            unknown = not complete_code or '200NOV' in checks.unavailable
            vehicles = rows(item, 'Vehicle')
            c = checks.condition(gp + '/Vehicle', 'R920LT', 'pending' if unknown else 'required' if vehicle_required else 'optional',
                'Reikia galiojančio 6 skaitmenų HS kodo, 2 skaitmenų KN dalies ir žinyno 200NOV.' if unknown else
                'Šios prekės kodas patenka į 200NOV: privalomi transporto priemonės duomenys.' if vehicle_required else
                'Šios prekės kodui 200NOV taisyklė transporto priemonės duomenų nereikalauja.')
            if vehicle_required and not vehicles:
                checks.issue(c, 'Pagal šios prekės kodą pridėkite transporto priemonės duomenis.')
            if vehicles:
                c = checks.condition(gp + '/Gun', 'R919LT', 'prohibited',
                                     'Toje pačioje prekėje transporto priemonės ir ginklo duomenų grupės negali būti naudojamos kartu.')
                if rows(item, 'Gun'):
                    checks.issue(c, 'Šioje prekėje kartu įvesti transporto priemonės ir ginklo duomenys. Pasirinkite tinkamą grupę.')
            for vi, vehicle in enumerate(vehicles, 1):
                vp = gp + f'/Vehicle[{vi}]'
                year = value(vehicle, 'yearOfProduction')
                c = checks.condition(vp + '/yearOfProduction[1]', 'R921LT', 'constraint', 'Pagaminimo metus turi sudaryti tiksliai keturi skaitmenys.')
                if year and not re.fullmatch(r'[0-9]{4}', year):
                    checks.issue(c, 'Pagaminimo metus įrašykite keturiais skaitmenimis, pvz., 2020.')
                fuel = classified(vehicle, vp, 'typeOfFuel')
                rules = ['R922LT', 'R963LT'] if fuel is None or fuel in {'01', '02', '03', '04'} else ['R922LT']
                checks.field(vehicle, vp, 'capacityOfEngine', rules,
                    'pending' if fuel is None else 'required' if fuel in {'01', '02', '03', '04', '06'} else 'optional',
                    'Pirma pasirinkite galiojančią degalų rūšį iš 11LT.' if fuel is None else
                    'Degalų rūšims 01, 02, 03, 04 ir 06 reikia variklio darbinio tūrio.' if fuel in {'01', '02', '03', '04', '06'} else
                    'Šios taisyklės pasirinktai degalų rūšiai variklio darbinio tūrio nereikalauja.')
                brand = classified(vehicle, vp, 'brand')
                checks.field(vehicle, vp, 'description', 'R923LT',
                    'pending' if brand is None else 'required' if brand == '000' else 'optional',
                    'Pirma pasirinkite galiojančią transporto priemonės markę iš 3LT.' if brand is None else
                    'Pasirinkus markę KITA (000), reikia papildomo transporto priemonės aprašymo.' if brand == '000' else
                    'Pasirinktai markei ši taisyklė papildomo aprašymo nereikalauja.')

            docs = entries(item, gp, 'SupportingDocument')
            item_ods = [d for d in docs if d['type'] == 'E013']
            active = bool(shipment_ods or item_ods)
            any_ods |= active
            if not active:
                if any(d['type'] is None for d in shipment_docs + docs):
                    checks.condition(gp + '/AdditionalReference', 'R1212LT', 'pending',
                        'Patikslinkite pateikiamų dokumentų rūšis; dar nenustatyta, ar šiai prekei taikomos E013 sąlygos.')
                continue
            if shipment_ods:
                quantity_alternatives(item, gp)
            for doc in item_ods:
                quantity_alternatives(item, gp, doc)
            item_refs = entries(item, gp, 'AdditionalReference')
            effective_refs = shipment_refs + item_refs
            registration = [r for r in effective_refs if r['type'] == 'Y797']
            unresolved = any(r['type'] is None for r in effective_refs)
            c = checks.condition(gp + '/AdditionalReference', 'R1212LT', 'pending' if unresolved else 'constraint',
                'E013 atveju reikia vienos Y797 registracijos nuorodos siuntos arba šios prekės lygiu; abiejų lygių įrašai skaičiuojami kartu.' +
                (' Dar yra nuorodų, kurių rūšis nepatikslinta.' if unresolved else ''))
            if len(registration) > 1 or (not registration and not unresolved):
                checks.issue(c, f'E013 atveju reikia tiksliai vienos Y797 nuorodos siuntoje arba šioje prekėje; dabar rasta {len(registration)}.')
            reference_fields(registration)
            for code in ('Y798', 'Y799'):
                found = [r for r in item_refs if r['type'] == code]
                c = checks.condition(gp + '/AdditionalReference', 'R1212LT', 'constraint',
                    code + ' yra pasirenkama šios prekės nuoroda; galima ne daugiau kaip viena, su n..16,6 formato reikšme.')
                for duplicate in found[1:]:
                    d = checks.condition(duplicate['path'] + '/type[1]', 'R1212LT', 'constraint', c['reason'])
                    checks.issue(d, code + ' nuoroda šioje prekėje dubliuojasi; galima ne daugiau kaip viena.')
                reference_fields(found, numeric=True)
            procedures = rows(item, 'Procedure')
            procedure = procedures[0] if procedures else {}
            pp = gp + '/Procedure[1]'
            requested = checks.known(procedure, pp, 'requestedProcedure')
            c = checks.field(procedure, pp, 'requestedProcedure', 'R1212LT', 'required' if requested else 'pending',
                'E013 atveju leidžiamos tik prašomos procedūros 10, 11, 21, 22, 23, 31; galioja ir bendrieji procedūrų derinių reikalavimai.')
            if requested and requested not in ODS_PROCEDURES:
                checks.issue(c, 'E013 licencijai šioje prekėje leidžiamos tik procedūros 10, 11, 21, 22, 23, 31.')

    if any_ods:
        exporters = rows(tree, 'Exporter')
        exporter = exporters[0] if exporters else {}
        c = checks.field(exporter, 'Declaration/Exporter[1]', 'identificationNumber', 'R1212LT', 'required',
                         'E013 atveju reikia eksportuotojo EORI; pakaitinis LT999999999999999 netinka.')
        if value(exporter, 'identificationNumber').upper() == 'LT999999999999999':
            checks.issue(c, 'E013 licencijos atveju negalima naudoti pakaitinio eksportuotojo EORI LT999999999999999.')

    # Shared shipment references may be visited for several items; show each identical fact once.
    def unique(items):
        seen, result = set(), []
        for item in items:
            key = (item['path'], tuple(item['rules']), item.get('status'), item.get('reason'), item.get('message'))
            if key not in seen:
                result.append(item)
                seen.add(key)
        return result
    conditions = unique(checks.conditions)
    return unique(checks.issues), conditions, {
        'rules': list(PAGES), 'complete': False, 'unavailable_lists': missing, 'on': day,
        'notes': [CERTEX_NOTICE] if any_ods else [],
        'pending_fields': len({c['path'] for c in conditions if c['status'] == 'pending'})}
