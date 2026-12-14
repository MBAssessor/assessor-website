"""IE515 document checks: volume III pp. 455–456, 475–476, 502–504.

R932LT covers only its unconditional X/Y branch. No TPendDate is inferred.
R1043LT checks item-level C651/C658 formats, not external ARC/UBR validity.
Nothing is sorted, renumbered, filled automatically, or changed in the draft.
"""
from datetime import date
import re
from app.services.ex_goods_validation import FieldChecks, dated_lists, rows

PAGES = {'R749LT': [455], 'R750LT': [456], 'R932LT': [475], 'R933LT': [475, 476], 'R1043LT': [503, 504],
         'R1037LT': [502], 'R1042LT': [503], 'R1126LT': [504]}
ORDERED = {'SupportingDocument', 'AdditionalReference', 'TransportDocument'}
EMCS = {'C651', 'C658'}
REFERENCES = {'C651': r'[0-9]{2}[A-Z]{2}[A-Z0-9]{16}[0-9]', 'C658': r'[0-9A-Z]{9,10}'}


def validate_document_conditions(spec, tree, existing_issues=(), unavailable_lists=()):
    if spec['id'] != 'ex-ie515-3.10':
        return [], [], {'rules': [], 'complete': False, 'notes': []}
    day = date.today().isoformat()
    codes, missing = dated_lists({'3CMP', '4CMP', '5CMP', '17CMP', '444COM'}, day)
    checks = FieldChecks(spec, existing_issues, set(unavailable_lists) | set(missing), PAGES)

    def known_code(node, path, tag):
        raw = checks.known(node, path, tag)
        schema = checks.schema(path + '/' + tag + '[1]')
        return raw if raw and raw in codes.get(schema['codelist'], set()) else None

    def transport_entries(parent, path):
        result = []
        for index, doc in enumerate(rows(parent, 'TransportDocument'), 1):
            pp = path + f'/TransportDocument[{index}]'
            code = known_code(doc, pp, 'type')
            reference = checks.known(doc, pp, 'referenceNumber')
            # Missing/invalid key parts cannot prove a document is shared.
            result.append({'path': pp, 'index': index,
                           'key': (code, reference) if code and reference else None})
        return result

    def transport_placement(shipment, sp):
        common = []
        for ci, consignment in enumerate(rows(shipment, 'Consignment'), 1):
            common.extend(transport_entries(consignment, sp + f'/Consignment[{ci}]'))
        items = [transport_entries(item, sp + f'/GoodsItem[{gi}]')
                 for gi, item in enumerate(rows(shipment, 'GoodsItem'), 1)]
        item_keys = [{entry['key'] for entry in entries if entry['key'] is not None} for entries in items]
        item_unknown = [any(entry['key'] is None for entry in entries) for entries in items]
        common_keys = {}
        for entry in common:
            if entry['key'] is not None:
                common_keys.setdefault(entry['key'], entry)
        common_unknown = any(entry['key'] is None for entry in common)
        # "All goods items" also includes a declaration containing just one item.
        shared = set.intersection(*item_keys) if item_keys else set()
        for entry in common:
            if entry['key'] is None:
                checks.condition(entry['path'] + '/referenceNumber[1]', 'R1037LT', 'pending',
                    'Transporto dokumentų sąsajoms patikrinti reikia galiojančios rūšies ir užpildyto numerio bendruose krovinio duomenyse.')
        for entries in items:
            for entry in entries:
                key = entry['key']
                if key is None:
                    checks.condition(entry['path'] + '/referenceNumber[1]', 'R1037LT', 'pending',
                        'Transporto dokumentų sąsajoms patikrinti reikia galiojančios rūšies ir užpildyto šios prekės dokumento numerio.')
                    continue
                in_common = common_keys.get(key)
                # Do not claim a clean comparison when another unfinished entry
                # could still be this same document. Confirmed errors take priority.
                possible_shared = all(key in keys or unknown for keys, unknown in zip(item_keys, item_unknown))
                pending = not in_common and key not in shared and (common_unknown or possible_shared)
                c = checks.condition(entry['path'] + '/referenceNumber[1]', 'R1037LT',
                    'pending' if pending else 'constraint',
                    'Bendruose krovinio duomenyse nurodytas transporto dokumentas taikomas visoms prekėms ir prie prekių nekartojamas. Visoms prekėms vienodas dokumentas pildomas krovinio lygmeniu.' +
                    (' Dar yra nepatikslintų dokumentų, todėl palyginimas nebaigtas.' if pending else ''))
                if in_common:
                    checks.issue(c, f'Transporto dokumentas {key[0]} / {key[1]} jau yra bendrų krovinio dokumentų {in_common["index"]} eilutėje. Prie šios prekės jo kartoti nereikia.')
                elif key in shared:
                    checks.issue(c, f'Transporto dokumentas {key[0]} / {key[1]} nurodytas prie visų {len(items)} deklaracijos prekių. Nurodykite jį bendruose krovinio duomenyse ir pašalinkite jo pasikartojimus iš prekių sąrašų.')

    def order(documents, parent, tag):
        first_national = None
        unknown_before = False
        for index, doc in enumerate(documents, 1):
            path = parent + f'/{tag}[{index}]'
            code = known_code(doc, path, 'type')
            if code and not re.fullmatch(r'[A-Za-z0-9].{3}', code):
                code = None
            national = bool(code and code[0] in '0123456789')
            pending = code is None or (not national and first_national is None and unknown_before)
            c = checks.condition(path + '/type[1]', 'R750LT', 'pending' if pending else 'constraint',
                'Šiame dokumentų sąraše ES rūšių kodai, prasidedantys raide, turi eiti prieš nacionalinius kodus, prasidedančius skaitmeniu.' +
                (' Eiliškumui nustatyti dar reikia galiojančių rūšių kodų ir jų žinyno.' if pending else ''))
            if code and not national and first_national is not None:
                checks.issue(c, f'ES dokumentas {code} įrašytas po nacionalinio dokumento {first_national[1]} ({first_national[0]} eilutė). Nacionaliniai dokumentai turi būti šio sąrašo pabaigoje.')
            if national and first_national is None:
                first_national = (index, code)
            unknown_before |= code is None

    # Walk actual schema locations: transport documents also occur in Consignment.
    def walk(schema, node, path):
        for child_schema in schema['children']:
            children = rows(node, child_schema['tag'])
            if child_schema['tag'] in ORDERED:
                order(children, path, child_schema['tag'])
            if child_schema['children']:
                for index, child in enumerate(children, 1):
                    walk(child_schema, child, path + '/' + child_schema['tag'] + f'[{index}]')
    walk(spec['tree'], tree, 'Declaration')

    additional = known_code(tree, 'Declaration', 'additionalDeclarationType')
    if additional is None:
        checks.condition('Declaration/additionalDeclarationType[1]', 'R932LT', 'pending',
            'Nurodykite galiojantį papildomą deklaracijos tipą: X ir Y atveju siuntoje privalomas vienas NMRN ankstesnis dokumentas.')

    for sn, shipment in enumerate(rows(tree, 'GoodsShipment'), 1):
        sp = f'Declaration/GoodsShipment[{sn}]'
        documents = rows(shipment, 'PreviousDocument')
        # The official pre-transition prohibition cannot be decided from today's
        # date alone. Report only actually used groups, without guessing TPendDate
        # or treating an unknown additional type as a confirmed A–F selection.
        if additional is None or additional in {'A', 'B', 'C', 'D', 'E', 'F'}:
            restricted = [(shipment, sp, tag) for tag in
                          ('AdditionalInformation', 'SupportingDocument', 'AdditionalReference')]
            restricted += [(consignment, sp + f'/Consignment[{ci}]', 'TransportDocument')
                           for ci, consignment in enumerate(rows(shipment, 'Consignment'), 1)]
            for parent, path, tag in restricted:
                if rows(parent, tag):
                    checks.condition(path + '/' + tag, 'R749LT', 'pending',
                        'Papildomiems tipams A–F šios siuntos lygmens grupės naudojimas priklauso nuo oficialios muitinės pereinamojo laikotarpio pabaigos datos (TPendDate). '
                        'Data ir jos taikymas nepatvirtinti, todėl draudimas automatiškai netaikomas.' +
                        (' Pirma taip pat nurodykite galiojantį papildomą deklaracijos tipą.' if additional is None else ''))
        transport_placement(shipment, sp)
        for pi, doc in enumerate(documents, 1):
            pp = sp + f'/PreviousDocument[{pi}]'
            code = known_code(doc, pp, 'type')
            c = checks.condition(pp + '/type[1]', 'R1126LT',
                'pending' if code is None else 'prohibited' if code in EMCS else 'constraint',
                'C651 ir C658 ankstesni dokumentai pildomi tik prie atitinkamos prekės; siuntos lygiu jie nepildomi.' +
                (' Pirma patikslinkite dokumento rūšį ir jos žinyną.' if code is None else ''))
            if code in EMCS:
                checks.issue(c, f'{code} akcizų dokumentas įrašytas siuntos lygiu. Nurodykite jį atitinkamos prekės ankstesnių dokumentų sąraše.')
        if additional in {'X', 'Y'}:
            kinds = [known_code(doc, sp + f'/PreviousDocument[{i}]', 'type')
                     for i, doc in enumerate(documents, 1)]
            found = [i for i, code in enumerate(kinds, 1) if code == 'NMRN']
            unknown = any(code is None for code in kinds) or bool({'444COM', 'snapshot'} & checks.unavailable)
            c = checks.condition(sp + '/PreviousDocument', 'R932LT',
                'pending' if unknown else 'required' if not found else 'constraint',
                'Papildomiems tipams X ir Y siuntos ankstesnių dokumentų sąraše turi būti tik vienas NMRN, nurodantis supaprastintą deklaraciją. Prekės lygmens dokumentas šio reikalavimo neatstoja.' +
                (' Tikslų NMRN skaičių bus galima nustatyti patikslinus rūšių kodus ir jų žinyną.' if unknown else ''))
            if not found and not unknown:
                checks.issue(c, 'Siuntoje pridėkite ankstesnį dokumentą, kurio rūšis NMRN, ir nurodykite supaprastintos deklaracijos MRN.')
            # Two known NMRNs already violate the limit even if another row is unknown.
            for index in found[1:]:
                c = checks.condition(sp + f'/PreviousDocument[{index}]/type[1]', 'R932LT', 'constraint',
                    'Papildomiems tipams X ir Y siuntoje gali būti tik vienas NMRN ankstesnis dokumentas.')
                checks.issue(c, f'Siuntos {found[0]} eilutėje jau nurodytas NMRN. Šis papildomas NMRN viršija vieno dokumento ribą, net jei jo numeris kitoks.')
        elif additional is not None and documents:
            checks.condition(sp + '/PreviousDocument', 'R932LT', 'pending',
                'Šio papildomo tipo siuntos ankstesnių dokumentų naudojimas priklauso nuo muitinės pereinamojo laikotarpio datos. Ši taisyklės šaka automatiškai nevertinama.')

        for gi, item in enumerate(rows(shipment, 'GoodsItem'), 1):
            gp = sp + f'/GoodsItem[{gi}]'
            first_emcs = None
            for pi, doc in enumerate(rows(item, 'PreviousDocument'), 1):
                pp = gp + f'/PreviousDocument[{pi}]'
                code = known_code(doc, pp, 'type')
                if code is None:
                    checks.condition(pp + '/type[1]', 'R1042LT', 'pending',
                        'Vienai prekei galima nurodyti ne daugiau kaip vieną C651 arba C658 ankstesnį dokumentą. Patikslinkite šio dokumento rūšį, kad būtų galima nustatyti jų skaičių.')
                    checks.condition(pp + '/goodsItemIdentifier[1]', ['R933LT', 'R1043LT'], 'pending',
                        'Prekės numerio ir dokumento formato reikalavimui nustatyti reikia galiojančio ankstesnio dokumento rūšies kodo.')
                    continue
                if code not in EMCS:
                    continue
                c = checks.condition(pp + '/type[1]', 'R1042LT', 'constraint',
                    'Vienai prekei galima nurodyti ne daugiau kaip vieną C651 arba C658 dokumentą. Abi rūšys skaičiuojamos kartu, net jei skiriasi numeriai.')
                if first_emcs is not None:
                    checks.issue(c, f'Šios prekės {first_emcs[0]} eilutėje jau nurodytas {first_emcs[1]} dokumentas. Šis papildomas {code} viršija vieno akcizų dokumento vienai prekei ribą.')
                else:
                    first_emcs = (pi, code)
                checks.field(doc, pp, 'goodsItemIdentifier', 'R933LT', 'required',
                    f'{code} dokumentui nurodykite prekės numerį ankstesniame akcizų dokumente (UBR). Jis nėra dabartinės deklaracijos prekės eilės numeris.')
                for tag in ['referenceNumber', 'goodsItemIdentifier']:
                    raw = next((field.get('text', '') for field in rows(doc, tag)), '')
                    pattern = REFERENCES[code] if tag == 'referenceNumber' else r'[1-9][0-9]{0,2}'
                    reason = (f'{code} numeris turi atitikti ' +
                              ('21 simbolio ARC formatą: 2 skaitmenys, 2 didžiosios lotyniškos raidės, 16 didžiųjų lotyniškų raidžių arba skaitmenų ir paskutinis skaitmuo.' if code == 'C651' else
                               '9 arba 10 didžiųjų lotyniškų raidžių ir skaitmenų formatą.')) if tag == 'referenceNumber' else \
                             'C651 ir C658 prekės numeris ankstesniame dokumente (UBR) turi būti nuo 1 iki 999, be pradinio nulio, ženklo ar trupmenos.'
                    c = checks.condition(pp + '/' + tag + '[1]', 'R1043LT', 'constraint', reason)
                    if raw.strip() and not re.fullmatch(pattern, raw):
                        checks.issue(c, reason)

    return checks.issues, checks.conditions, {
        'rules': list(PAGES), 'complete': False, 'on': day, 'unavailable_lists': missing,
        'pending_fields': len({c['path'] for c in checks.conditions if c['status'] == 'pending'}),
        'notes': ['Tikrinama dokumentų tvarka, X/Y siuntos NMRN būtinybė bei kiekis, C651/C658 vieta, kiekis ir numerių formatas bei bendrų ir prekės transporto dokumentų ryšiai. '
                  'R749LT siuntos grupių ir kitų papildomų tipų R932LT dokumentų naudojimas pagal pereinamojo laikotarpio datą lieka nenustatytas; akcizų dokumentų galiojimas išorinėje muitinės sistemoje dar nepatikrintas.']}
