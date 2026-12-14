"""IE515 excise document / national additional code relationships.

iMDAS-CLIENT-IS-EN v3.10 volume III pp. 504–505, R1127LT/R1128LT.
Only dated, structurally valid classifier values establish a dependency.
No code is selected for the user, and no draft data is changed.
"""
from datetime import date
from app.services.ex_goods_validation import FieldChecks, dated_lists, rows

PAGES = {'R1127LT': [504, 505], 'R1128LT': [505]}
EMCS = {'C651', 'C658'}
EXCLUDED = {'X999', 'Y999'}


def validate_excise_conditions(spec, tree, existing_issues=(), unavailable_lists=()):
    if spec['id'] != 'ex-ie515-3.10':
        return [], [], {'rules': [], 'complete': False, 'notes': []}
    day = date.today().isoformat()
    codes, missing = dated_lists({'1CMP', '444COM'}, day)
    checks = FieldChecks(spec, existing_issues, set(unavailable_lists) | set(missing), PAGES)
    relevant = False

    def classified(node, parent, tag):
        code = checks.known(node, parent, tag)
        source = checks.schema(parent + '/' + tag + '[1]')['codelist']
        return code if code and code in codes.get(source, set()) else None

    for sn, shipment in enumerate(rows(tree, 'GoodsShipment'), 1):
        for gi, item in enumerate(rows(shipment, 'GoodsItem'), 1):
            gp = f'Declaration/GoodsShipment[{sn}]/GoodsItem[{gi}]'
            document_types = [classified(doc, gp + f'/PreviousDocument[{di}]', 'type')
                              for di, doc in enumerate(rows(item, 'PreviousDocument'), 1)]
            has_emcs = any(code in EMCS for code in document_types)
            documents_unknown = None in document_types or bool({'444COM', 'snapshot'} & checks.unavailable)
            commodities = rows(item, 'CommodityCode')
            collection = gp + '/CommodityCode[1]/NationalAdditionalCode' if commodities else gp + '/CommodityCode'
            entries = []
            for ci, commodity in enumerate(commodities, 1):
                cp = gp + f'/CommodityCode[{ci}]'
                for ni, node in enumerate(rows(commodity, 'NationalAdditionalCode'), 1):
                    np = cp + f'/NationalAdditionalCode[{ni}]'
                    entries.append({'path': np + '/nationalAdditionalCode[1]', 'index': ni,
                                    'code': classified(node, np, 'nationalAdditionalCode')})
            eligible = [entry for entry in entries if entry['code'] and entry['code'][0] in 'XY'
                        and entry['code'] not in EXCLUDED]
            unknown_codes = any(entry['code'] is None for entry in entries) or bool({'1CMP', 'snapshot'} & checks.unavailable)

            if has_emcs:
                relevant = True
                status = 'constraint' if len(eligible) > 1 else 'pending' if unknown_codes else 'constraint' if eligible else 'required'
                reason = ('Šios prekės C651/C658 dokumentui reikia vieno nacionalinio papildomo kodo, prasidedančio X arba Y. '
                          'X999 ir Y999 netinka. Kitos prekės kodas šio reikalavimo neatstoja.')
                if unknown_codes:
                    reason += ' Dar yra nepatikslintų kodų arba nepasiekiamas jų žinynas; tikslus tinkamų kodų skaičius nenustatytas.'
                condition = checks.condition(collection, 'R1127LT', status, reason)
                if not eligible and not unknown_codes:
                    checks.issue(condition, 'Prie šios prekės kodo pridėkite vieną galiojantį nacionalinį papildomą X/Y kodą, išskyrus X999 ir Y999, pagal deklaruojamą prekę.')
                for entry in eligible[1:]:
                    condition = checks.condition(entry['path'], 'R1127LT', 'constraint', reason)
                    first = eligible[0]
                    checks.issue(condition, f'Šios prekės nacionalinių papildomų kodų {first["index"]} eilutėje jau yra {first["code"]}. '
                                 f'C651/C658 atveju leidžiamas tik vienas toks X/Y kodas; papildomas {entry["code"]} viršija šią ribą.')
                for entry in entries:
                    if entry['code'] in EXCLUDED:
                        condition = checks.condition(entry['path'], 'R1127LT', 'prohibited',
                            'Kai prie šios prekės nurodytas C651 arba C658 dokumentas, X999 ir Y999 kodai negali būti naudojami.')
                        checks.issue(condition, f'{entry["code"]} negali būti naudojamas kartu su šios prekės C651/C658 dokumentu.')
                    elif entry['code'] is None:
                        checks.condition(entry['path'], 'R1127LT', 'pending',
                            'Patikslinkite nacionalinį papildomą kodą ir jo žinyną, kad būtų galima patikrinti šios prekės C651/C658 sąlygą.')
            elif documents_unknown:
                checks.condition(collection, 'R1127LT', 'pending',
                    'Nacionalinio papildomo X/Y kodo poreikiui nustatyti reikia galiojančių šios prekės ankstesnių dokumentų rūšių ir jų žinyno.')

            if eligible:
                relevant = True
                status = 'constraint' if has_emcs else 'pending' if documents_unknown else 'required'
                reason = ('Šios prekės nacionaliniam papildomam X/Y kodui, išskyrus X999 ir Y999, reikia C651 arba C658 ankstesnio dokumento prie tos pačios prekės. '
                          'Siuntos ar kitos prekės dokumentas šio reikalavimo neatstoja.')
                if status == 'pending':
                    reason += ' Patikslinkite ankstesnių dokumentų rūšis ir jų žinyną.'
                condition = checks.condition(gp + '/PreviousDocument', 'R1128LT', status, reason)
                if status == 'required':
                    checks.issue(condition, 'Prie šios prekės pridėkite C651 arba C658 ankstesnį dokumentą: nurodytam nacionaliniam papildomam X/Y kodui jo trūksta.')
                for entry in eligible:
                    checks.condition(entry['path'], 'R1128LT', status, reason)
            for entry in entries:
                if entry['code'] is None:
                    checks.condition(entry['path'], 'R1128LT', 'pending',
                        'Pirma patikslinkite nacionalinį papildomą kodą ir jo žinyną; nežinomas kodas nepatvirtina, ar šiai prekei reikia C651/C658 dokumento.')

    return checks.issues, checks.conditions, {
        'rules': list(PAGES), 'complete': False, 'on': day, 'unavailable_lists': missing,
        'pending_fields': len({c['path'] for c in checks.conditions if c['status'] == 'pending'}),
        'notes': ['Tikrinami tos pačios prekės C651/C658 dokumentų ir nacionalinių papildomų X/Y kodų ryšiai. '
                  'Tinkamą kodą pagal prekę parenka deklaraciją pildantis naudotojas; dokumento galiojimas muitinėje šia patikra nepatvirtinamas.'] if relevant else []}
