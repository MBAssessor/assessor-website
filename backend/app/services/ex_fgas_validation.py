"""IE515 v3.10 FGAS field relationships: R1221LT, volume III pp. 512–513.

Shipment trigger references apply to its goods. Quantities Y121/Y163 belong
to each goods item, never to the shipment or another item. No CERTEX calls.
"""
from datetime import date
from app.services.ex_goods_validation import FieldChecks, dated_lists, rows, value
from app.services.ex_special_validation import numeric_reference

PAGES = {'R1221LT': [512, 513]}
TRIGGERS = {'Y123', 'Y154', 'Y161', 'Y168'}
CO2_REQUIRED = {'Y123', 'Y161', 'Y168'}
PROCEDURES = {'10', '21', '22', '23'}
NOTICE = ('FGAS atveju tikrinami įvestų nuorodų, kiekių, procedūros ir dalyvių laukų ryšiai. '
          'Registracijos galiojimo ir išorinių CERTEX duomenų ši patikra nepatvirtina.')


def validate_fgas_conditions(spec, tree, existing_issues=(), unavailable_lists=()):
    if spec['id'] != 'ex-ie515-3.10':
        return [], [], {'rules': [], 'complete': False, 'notes': []}
    day = date.today().isoformat()
    codes, missing = dated_lists({'5CMP'}, day)
    checks = FieldChecks(spec, existing_issues, set(unavailable_lists) | set(missing), PAGES)
    any_fgas = False

    def condition(path, status, reason):
        return checks.condition(path, 'R1221LT', status, reason)

    def references(node, parent):
        result = []
        for index, ref in enumerate(rows(node, 'AdditionalReference'), 1):
            path = parent + f'/AdditionalReference[{index}]'
            code = checks.known(ref, path, 'type')
            result.append({'node': ref, 'path': path,
                           'type': code if code in codes.get('5CMP', set()) else None})
        return result

    def reference_number(ref, numeric=False):
        reason = (ref['type'] + ' nuorodoje įrašomas skaičius: iki 16 skaitmenų iš viso ir iki 6 po taško.'
                  if numeric else 'Y123 nuorodai būtinas FGAS registracijos numeris.')
        c = checks.field(ref['node'], ref['path'], 'referenceNumber', 'R1221LT', 'required', reason)
        raw = value(ref['node'], 'referenceNumber')
        if numeric and raw and not numeric_reference(raw):
            checks.issue(c, ref['type'] + ' nuorodos numeris turi atitikti n..16,6 skaičiaus formatą; trupmenai naudokite tašką.')

    def quantity_reference(refs, parent, code, required, unresolved):
        found = [r for r in refs if r['type'] == code]
        reason = (('Y121 – dujų kiekis CO₂ ekvivalento tonomis. Su Y123, Y161 ar Y168 būtina viena šios prekės Y121 nuoroda; vien Y154 atveju ji pasirenkama.')
                  if code == 'Y121' else 'Y163 – fluorintų dujų neto masė. Šiai prekei galima viena Y163 nuoroda.')
        if unresolved:
            reason += ' Yra nepatikslintų nuorodų rūšių; jų taikymas dar nenustatytas.'
        c = condition(parent + '/AdditionalReference', 'pending' if unresolved else 'constraint', reason)
        if required and not found and not unresolved:
            checks.issue(c, 'Šiai FGAS prekei trūksta Y121 nuorodos su CO₂ ekvivalento kiekiu. Pridėkite ją šios prekės papildomose nuorodose.')
        for duplicate in found[1:]:
            d = condition(duplicate['path'] + '/type[1]', 'constraint', reason)
            checks.issue(d, code + ' nuoroda šioje prekėje dubliuojasi; galima ne daugiau kaip viena.')
        for ref in found:
            reference_number(ref, numeric=True)

    def has_data(node):
        return bool(node.get('text', '').strip()) or any(has_data(c) for c in node.get('children', []))

    for sn, shipment in enumerate(rows(tree, 'GoodsShipment'), 1):
        sp = f'Declaration/GoodsShipment[{sn}]'
        header_refs = references(shipment, sp)
        header_triggers = [r for r in header_refs if r['type'] in TRIGGERS]
        any_fgas |= bool(header_triggers)
        for ref in header_triggers:
            if ref['type'] == 'Y123':
                reference_number(ref)
        for gi, item in enumerate(rows(shipment, 'GoodsItem'), 1):
            gp = sp + f'/GoodsItem[{gi}]'
            item_refs = references(item, gp)
            effective = header_refs + item_refs
            triggers = [r for r in effective if r['type'] in TRIGGERS]
            unknown = any(r['type'] is None for r in effective)
            if not triggers:
                if unknown:
                    condition(gp + '/AdditionalReference', 'pending',
                              'Patikslinkite papildomų nuorodų rūšis; dar nenustatyta, ar šiai prekei taikomos FGAS sąlygos.')
                continue
            any_fgas = True
            for ref in item_refs:
                if ref['type'] == 'Y123':
                    reference_number(ref)
            required = any(r['type'] in CO2_REQUIRED for r in triggers)
            quantity_reference(item_refs, gp, 'Y121', required, unknown)
            quantity_reference(item_refs, gp, 'Y163', False, any(r['type'] is None for r in item_refs))

            procedures = rows(item, 'Procedure')
            procedure = procedures[0] if procedures else {}
            pp = gp + '/Procedure[1]'
            requested = checks.known(procedure, pp, 'requestedProcedure')
            c = checks.field(procedure, pp, 'requestedProcedure', 'R1221LT', 'required' if requested else 'pending',
                'FGAS atveju leidžiamos prašomos procedūros 10, 21, 22, 23; galioja ir bendrieji procedūrų derinių reikalavimai.')
            if requested and requested not in PROCEDURES:
                checks.issue(c, 'Šiai FGAS prekei leidžiamos tik prašomos procedūros 10, 21, 22, 23.')

            consignees = rows(item, 'Consignee')
            targets = [gp + '/Consignee']
            for ci, consignment in enumerate(rows(shipment, 'Consignment'), 1):
                consignees += rows(consignment, 'Consignee')
                targets.append(sp + f'/Consignment[{ci}]/Consignee')
            empty = bool(consignees) and not any(has_data(n) for n in consignees)
            reason = 'FGAS atveju gavėją nurodykite šios siuntos krovinio arba šios prekės lygiu; kitos prekės gavėjas netinka.'
            if empty:
                reason += ' Pridėta gavėjo grupė tuščia – užpildykite gavėjo duomenis.'
            alternatives = [condition(path, 'pending' if empty else 'alternative', reason) for path in targets]
            if not consignees:
                checks.issue(alternatives[0], 'Trūksta FGAS gavėjo. ' + reason)

    if any_fgas:
        exporters = rows(tree, 'Exporter')
        if not exporters:
            c = condition('Declaration/Exporter', 'required', 'FGAS atveju reikia eksportuotojo su EORI.')
            checks.issue(c, 'Pridėkite eksportuotoją ir nurodykite jo EORI.')
        for index, exporter in enumerate(exporters, 1):
            c = checks.field(exporter, f'Declaration/Exporter[{index}]', 'identificationNumber', 'R1221LT', 'required',
                             'FGAS atveju reikia eksportuotojo EORI; pakaitinis LT999999999999999 netinka.')
            if value(exporter, 'identificationNumber').upper() == 'LT999999999999999':
                checks.issue(c, 'FGAS atveju negalima naudoti pakaitinio eksportuotojo EORI LT999999999999999.')
    return checks.issues, checks.conditions, {
        'rules': list(PAGES), 'complete': False, 'on': day, 'unavailable_lists': missing,
        'notes': [NOTICE] if any_fgas else [],
        'pending_fields': len({c['path'] for c in checks.conditions if c['status'] == 'pending'})}
