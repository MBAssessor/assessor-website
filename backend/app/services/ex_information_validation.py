"""IE515 AdditionalInformation checks, volume III pp. 425, 427–428, 456, 517.

R580LT/R596LT cover AdditionalInformation.text and GoodsItem.descriptionOfGoods.
They also cover name/phoneNumber at exactly three IE515 ContactPerson bindings
(pp.127,128,138); the catalog's R596 description omission is not inferred elsewhere.
TPendDate-dependent placement/length rules are not inferred. Never rewrite text,
sort entries, renumber them, or treat this partial check as customs acceptance.
"""
from datetime import date
import re
from itertools import groupby
from app.services.ex_goods_validation import FieldChecks, dated_lists, rows

PAGES = {'R580LT': [425], 'R596LT': [427, 428], 'R751LT': [456], 'R1234LT': [517],
         'R733LT': [449, 450], 'R735LT': [450]}
EXTRA_CHARACTERS = frozenset('ĄąČčĘęĖėĮįŠšŲųŪūŽž„”€—')
NUMBER = re.compile(r'[+-]?[0-9]+(?:\.[0-9]+)?')
SPACE_NAMES = {'\t': 'tabuliacija', '\n': 'eilutės lūžis', '\r': 'eilutės grįžimo simbolis',
               '\u00a0': 'nepertraukiamas tarpas'}
CONTACT_TEXT_COVERAGE_NOTE = 'Tikrinami papildomos informacijos eiliškumas, paaiškinimų, prekių aprašymo ir trijų IE515 kontaktų vardų bei telefono numerių R580/R596 teksto apribojimai ir L9D33 skaičiaus formatas. Tai dar neapima visų kitų laisvo teksto laukų, laikotarpio ribų ar nuo pereinamojo laikotarpio priklausančių reikalavimų. Atskirai tikrinami šeši originaliais ryšiais patvirtinti prekybininkų name laukai pagal R580LT/R596LT, neaktyvinant R613 ar R733. Atskirai tikrinami dešimt tiesiogiai patvirtintų dokumentų referenceNumber ir issuingAuthorityName tekstų pagal R580LT/R596LT; reikšmės0 leidžiamumas, TP ir privalomumas atskiri. Atskirai tikrinami du originaliais ryšiais patvirtinti DeliveryTerms location/text laukai pagal R580LT/R596LT; esamos R746 sąlygos išsaugotos, R745 nepridedama. Atskirai tikrinamas originalus TransportEquipment.Seal.identifier pagal R580LT/R596LT, išlaikant kiekvienos įrangos ir plombos indeksus bei esamus R766/R767/R589 rezultatus. Atskirai tikrinamas tiesiogiai originalu patvirtintas GoodsItem.Packaging.shippingMarks R580LT/R596LT turinys; esamos R926/R927 ir R589 sąlygos išsaugotos, R925 datos riba neaktyvinama. Atskirai tikrinamas originalus Declaration.DeferredPayments.deferredPayment R580LT/R596LT turinys; esami R967 grupės draudimas ir R589 eiliškumas nekeičiami. Atskirai tikrinami penki tiesiogiai originalu patvirtinti GoodsItem.Vehicle model/colour/vinNumber/engineNumber/description R580LT/R596LT tekstai; esamos transporto priemonės sąlygos išsaugotos, VIN algoritmas nepridedamas. Atskirai tikrinami šeši originalo p.151–152 Gun category/type/model/calibre/description ir SerialNumber.number R580LT/R596LT tekstai; R589 ir R919 išsaugoti, klasifikavimo, licencijavimo ar numerių unikalumo politika nepridedama.'
ADDRESS_TP_COVERAGE_NOTE = (
    'Keturių originaliais IE515 ryšiais patvirtintų adresų streetAndNumber R733LT ir postcode R735LT '
    'pereinamojo laikotarpio ilgio taikymas lieka pending. Reikia patvirtinto validavimo datos šaltinio '
    'ir šiai taisyklių redakcijai bei aplinkai taikomos TPendDate; 35/9 ribos automatiškai netaikomos. '
    'Atskirai tikrinami23 originaliais ryšiais patvirtinti Address/PostcodeAddress teksto laukai pagal R580LT/R596LT; '
    'jų simbolių taisyklės TPendDate šakų neaktyvina.')


def raw_value(node, tag):
    return next((c.get('text', '') for c in rows(node, tag)), '')


def character_label(ch):
    if ch in SPACE_NAMES:
        return SPACE_NAMES[ch]
    return '„' + ch + '“' if ch.isprintable() else 'valdymo simbolis U+' + format(ord(ch), '04X')


def validate_information_conditions(spec, tree, existing_issues=(), unavailable_lists=()):
    if spec['id'] != 'ex-ie515-3.10':
        return [], [], {'rules': [], 'complete': False, 'notes': []}
    day = date.today().isoformat()
    codes, missing = dated_lists({'6CMP'}, day)
    checks = FieldChecks(spec, existing_issues, set(unavailable_lists) | set(missing), PAGES)

    def description(item, path):
        raw = raw_value(item, 'descriptionOfGoods')
        if not raw:
            return  # Missing/empty required input is handled by the schema check.
        # This is the explicit whitespace set of the ORIGINAL XSD \S edge
        # constraint, not a conversion of XSD regex into Python regex. Unicode
        # characters outside the documented alphabet are R596's separate check.
        xml_space = ' \t\r\n'
        if raw.strip(xml_space) and (raw[0] in xml_space or raw[-1] in xml_space):
            c = checks.condition(path + '/descriptionOfGoods[1]', 'R580LT', 'constraint',
                'Prekės aprašymas negali prasidėti ar baigtis tarpu, tabuliacija ar eilutės lūžiu.')
            checks.issue(c, 'Aprašymo pradžioje ir pabaigoje pašalinkite tarpus ir kitus baltuosius simbolius.')
        c = checks.condition(path + '/descriptionOfGoods[1]', 'R596LT', 'constraint',
            'Leidžiami instrukcijoje išvardyti lotyniški ir lietuviški simboliai, tarpas ir skyrybos ženklai. '
            'Tas pats simbolis, išskyrus skaitmenis 0–9, negali kartotis daugiau kaip 7 kartus iš eilės.')
        forbidden = sorted({ch for ch in raw if not (' ' <= ch <= '~' or ch in EXTRA_CHARACTERS)})
        repeated = any(sum(1 for _ in run) > 7 and not '0' <= ch <= '9'
                       for ch, run in groupby(raw))
        if forbidden:
            checks.issue(c, 'Prekės aprašyme yra neleidžiamų simbolių: ' +
                         ', '.join(character_label(ch) for ch in forbidden) + '.')
        if repeated:
            checks.issue(c, 'Tas pats aprašymo simbolis kartojasi daugiau kaip 7 kartus iš eilės. '
                         'Išimtis taikoma tik skaitmenims 0–9.')

    def collection(parent_node, parent_path):
        first_national = None
        unknown_before = False
        for index, node in enumerate(rows(parent_node, 'AdditionalInformation'), 1):
            path = parent_path + f'/AdditionalInformation[{index}]'
            code = checks.known(node, path, 'code')
            if not code or code not in codes.get('6CMP', set()) or not re.fullmatch(r'[A-Za-z0-9].{4}', code):
                code = None
            national = bool(code and code[0].isalpha())
            order_pending = code is None or (not national and first_national is None and unknown_before)
            c = checks.condition(path + '/code[1]', 'R751LT', 'pending' if order_pending else 'constraint',
                'Papildomos informacijos sąraše ES kodai, prasidedantys skaitmeniu, rašomi prieš nacionalinius kodus, prasidedančius raide.' +
                (' Eiliškumui nustatyti dar reikia galiojančių kodų ir 6CMP žinyno.' if order_pending else ''))
            if code and not national and first_national is not None:
                checks.issue(c, f'ES kodas {code} įrašytas po nacionalinio kodo {first_national[1]} ({first_national[0]} eilutė). Nacionaliniai įrašai turi būti šio sąrašo pabaigoje.')
            if national and first_national is None:
                first_national = (index, code)
            unknown_before |= code is None

            raw = raw_value(node, 'text')
            # An empty optional field is an unfinished/unused canonical input.
            # Whitespace typed into that input is data and must not be trimmed away.
            if raw:
                c = checks.condition(path + '/text[1]', 'R580LT', 'constraint',
                    'Paaiškinimas negali būti vien tarpai arba prasidėti ar baigtis tarpu ar kitu baltuoju simboliu.')
                if not raw.strip() or raw != raw.strip():
                    checks.issue(c, 'Paaiškinimo pradžioje ir pabaigoje pašalinkite tarpus; vien tarpų nepakanka.')
                c = checks.condition(path + '/text[1]', 'R596LT', 'constraint',
                    'Leidžiami lotyniški ir lietuviški simboliai bei instrukcijos skyrybos ženklai. Tas pats simbolis, išskyrus skaitmenį, negali kartotis daugiau kaip 7 kartus iš eilės.')
                forbidden = sorted({ch for ch in raw if not (' ' <= ch <= '~' or ch in EXTRA_CHARACTERS)})
                repeated = any(not match.group(1).isascii() or not match.group(1).isdigit()
                               for match in re.finditer(r'(.)\1{7,}', raw))
                if forbidden:
                    checks.issue(c, 'Paaiškinime yra neleidžiamų simbolių: ' + ', '.join(character_label(ch) for ch in forbidden) + '. Naudokite muitinės leidžiamus simbolius.')
                if repeated:
                    checks.issue(c, 'Tas pats paaiškinimo simbolis kartojasi daugiau kaip 7 kartus iš eilės. Išimtis taikoma tik skaitmenims.')

            if code is None or code == 'L9D33':
                c = checks.field(node, path, 'text', 'R1234LT', 'pending' if code is None else 'required',
                    'Mėnesių skaičiaus reikalavimui nustatyti reikia galiojančio papildomos informacijos kodo.' if code is None else
                    'L9D33 paaiškinime nurodomas tik procedūros įvykdymo laikotarpio mėnesių skaičius, be žodžių ar vienetų; trupmenai naudojamas taškas.')
                # The rule specifies a number but no integer-only format or range.
                # R580LT independently reports whitespace at either edge.
                if code == 'L9D33' and raw.strip() and not NUMBER.fullmatch(raw.strip()):
                    checks.issue(c, 'L9D33 paaiškinime įrašykite tik mėnesių skaičių (pvz., 12), be „mėn.“ ar kito teksto.')

    def contact_text():
        # Six direct table bindings, not inferred from the catalog description
        # or inherited by email/same-name fields elsewhere. Reuse the exact
        # existing alphabet/character reporting; no Unicode normalisation.
        bound = {'Declaration/Declarant/ContactPerson',
                 'Declaration/Representative/ContactPerson',
                 'Declaration/GoodsShipment/Consignment/LocationOfGoods/ContactPerson'}
        xml_space = ' \t\r\n'  # Original XSD \S: not Python Unicode whitespace.

        def visit(node, parent, ambiguous=False):
            if re.sub(r'\[\d+\]', '', parent) in bound:
                for tag, maximum in [('name', '70'), ('phoneNumber', '35')]:
                    entries = rows(node, tag)
                    path = parent + '/' + tag + '[1]'
                    definition = checks.schema(path)
                    facets = definition.get('facets', {})
                    pinned = (definition.get('min') == 1 and definition.get('max') == 1
                              and facets.get('base') == 'string' and facets.get('maxLength') == maximum
                              and facets.get('pattern') == [r'\S(.|\r|\n)*\S|\S']
                              and 'R580LT' in definition.get('rules', []))
                    known = not ambiguous and len(entries) == 1 and pinned
                    raw = entries[0].get('text', '') if known else ''
                    first = checks.condition(path, 'R580LT', 'constraint' if known else 'pending',
                        'Tekstas negali būti tuščias, vien XML whitespace ar turėti XML whitespace kraštuose; raw netaisomas.' if known else
                        'Teksto būsenai reikia vieno tikro lauko, nedubliuoto protėvio ir patvirtinto originalaus ryšio; nebuvimas nėra tinkamas tekstas.')
                    if known and (not raw or raw[0] in xml_space or raw[-1] in xml_space):
                        checks.issue(first, 'Kontaktinis tekstas negali būti tuščias arba prasidėti ar baigtis tarpu, tabuliacija, CR ar LF.')
                    second = checks.condition(path, 'R596LT', 'constraint' if known and raw else 'pending',
                        'Tik originalo p.427–428 išvardyti simboliai; leidžiamas neskaitmeninis simbolis negali kartotis daugiau kaip 7 kartus iš eilės. Ilgis ir telefono/el. pašto taisyklės atskiros.' if known and raw else
                        'Simbolių ir pasikartojimų išvadai reikia vieno tikro netuščio raw lauko ir patvirtinto ryšio; trūkstamas ar dubliuotas tekstas nepatvirtintas.')
                    if known and raw:
                        def permitted(ch):
                            return ' ' <= ch <= '~' or ch in EXTRA_CHARACTERS
                        forbidden = sorted({ch for ch in raw if not permitted(ch)})
                        repeated = any(permitted(ch) and not '0' <= ch <= '9' and len(list(run)) > 7
                                       for ch, run in groupby(raw))
                        if forbidden:
                            checks.issue(second, 'Kontaktiniame tekste yra neleidžiamų simbolių: ' +
                                         ', '.join(character_label(ch) for ch in forbidden) + '.')
                        if repeated:
                            checks.issue(second, 'Tas pats leidžiamas kontaktinio teksto simbolis kartojasi daugiau kaip 7 kartus iš eilės; išimtis tik skaitmenims 0–9.')
            for tag in ('Declarant', 'Representative', 'GoodsShipment', 'Consignment', 'LocationOfGoods', 'ContactPerson'):
                entries = rows(node, tag)
                for index, entry in enumerate(entries, 1):
                    path = parent + f'/{tag}[{index}]'
                    if re.sub(r'\[\d+\]', '', path) not in checks.schemas:
                        continue
                    duplicate = checks.schema(path).get('max') == 1 and len(entries) > 1
                    visit(entry, path, ambiguous or duplicate)

        visit(tree, 'Declaration')

    contact_text()


    def address_text():
        # Exactly23 direct original address bindings p126/127/134/135/137/146/147.
        # R596 catalog omission is not a general description-to-rule inference.
        bound = {'Declaration/Exporter/Address': [('streetAndNumber', '70', 1), ('postcode', '17', 0), ('city', '35', 1)], 'Declaration/Declarant/Address': [('streetAndNumber', '70', 1), ('postcode', '17', 0), ('city', '35', 1)], 'Declaration/GoodsShipment/Consignment/Consignor/Address': [('streetAndNumber', '70', 1), ('postcode', '17', 0), ('city', '35', 1)], 'Declaration/GoodsShipment/Consignment/Consignee/Address': [('streetAndNumber', '70', 1), ('postcode', '17', 0), ('city', '35', 1)], 'Declaration/GoodsShipment/Consignment/LocationOfGoods/Address': [('streetAndNumber', '70', 1), ('postcode', '17', 0), ('city', '35', 1)], 'Declaration/GoodsShipment/Consignment/LocationOfGoods/PostcodeAddress': [('postcode', '17', 1), ('houseNumber', '35', 0)], 'Declaration/GoodsShipment/GoodsItem/Consignor/Address': [('streetAndNumber', '70', 1), ('postcode', '17', 0), ('city', '35', 1)], 'Declaration/GoodsShipment/GoodsItem/Consignee/Address': [('streetAndNumber', '70', 1), ('postcode', '17', 0), ('city', '35', 1)]}
        xml_space = ' \t\r\n'

        def visit(node, parent, ambiguous=False):
            canonical = re.sub(r'\[\d+\]', '', parent)
            if canonical in bound:
                for tag, maximum, minimum in bound[canonical]:
                    entries = rows(node, tag)
                    for index in range(1, len(entries) + 1) if entries else [1]:
                        path = parent + f'/{tag}[{index}]'
                        definition = checks.schema(path)
                        facets = definition.get('facets', {})
                        pinned = (definition.get('min') == minimum and definition.get('max') == 1
                                  and facets.get('base') == 'string' and facets.get('maxLength') == maximum
                                  and facets.get('pattern') == [r'\S(.|\r|\n)*\S|\S']
                                  and 'R580LT' in definition.get('rules', []))
                        known = not ambiguous and len(entries) == 1 and pinned
                        raw = entries[0].get('text', '') if known else ''
                        # Empty optional canonical placeholders are unused in the
                        # existing inspect contract, not proof of an empty XML
                        # element. Do not add an optional-field requiredness rule.
                        whitespace_known = known and (bool(raw) or minimum == 1)
                        first = checks.condition(path, 'R580LT', 'constraint' if whitespace_known else 'pending',
                            'Naudojamas adresų tekstas negali būti tuščias, vien XML whitespace ar turėti XML whitespace kraštuose; raw netaisomas.' if whitespace_known else
                            'Teksto išvadai reikia vieno tikro lauko, nedubliuoto max1 protėvio ir patvirtinto ryšio; tuščias neprivalomo lauko placeholder neįrodo XML elemento naudojimo.')
                        if whitespace_known and (not raw or raw[0] in xml_space or raw[-1] in xml_space):
                            checks.issue(first, 'Adresų tekstas negali būti tuščias arba prasidėti ar baigtis XML tarpu, tabuliacija, CR ar LF.')
                        second = checks.condition(path, 'R596LT', 'constraint' if known and raw else 'pending',
                            'Tik originalo p.427–428 išvardyti simboliai; leidžiamas neskaitmeninis simbolis negali kartotis daugiau kaip 7 kartus iš eilės. Ilgis, šalies ir lauko privalomumo taisyklės atskiros.' if known and raw else
                            'Simbolių išvadai reikia vieno tikro netuščio raw lauko ir patvirtinto ryšio; missing, tuščias ar dubliuotas tekstas nėra turinio PASS.')
                        if known and raw:
                            def permitted(ch):
                                return ' ' <= ch <= '~' or ch in EXTRA_CHARACTERS
                            forbidden = sorted({ch for ch in raw if not permitted(ch)})
                            repeated = any(permitted(ch) and not '0' <= ch <= '9' and len(list(run)) > 7
                                           for ch, run in groupby(raw))
                            if forbidden:
                                checks.issue(second, 'Adresų tekste yra neleidžiamų simbolių: ' +
                                             ', '.join(character_label(ch) for ch in forbidden) + '.')
                            if repeated:
                                checks.issue(second, 'Tas pats leidžiamas adresų teksto simbolis kartojasi daugiau kaip 7 kartus iš eilės; išimtis tik ASCII skaitmenims0–9.')
            for tag in ('Exporter', 'Declarant', 'GoodsShipment', 'Consignment', 'GoodsItem',
                        'Consignor', 'Consignee', 'LocationOfGoods', 'Address', 'PostcodeAddress'):
                entries = rows(node, tag)
                for index, entry in enumerate(entries, 1):
                    path = parent + f'/{tag}[{index}]'
                    if re.sub(r'\[\d+\]', '', path) not in checks.schemas:
                        continue
                    duplicate = checks.schema(path).get('max') == 1 and len(entries) > 1
                    visit(entry, path, ambiguous or duplicate)

        visit(tree, 'Declaration')

    address_text()

    def trader_name_text():
        # Six direct trader name bindings p126/134/146/147; no same-name inference.
        # R596 catalog omission is not a general description-to-rule inference.
        bound = {'Declaration/Exporter': [('name', '70', 0)], 'Declaration/Declarant': [('name', '70', 0)], 'Declaration/GoodsShipment/Consignment/Consignor': [('name', '70', 0)], 'Declaration/GoodsShipment/Consignment/Consignee': [('name', '70', 0)], 'Declaration/GoodsShipment/GoodsItem/Consignor': [('name', '70', 0)], 'Declaration/GoodsShipment/GoodsItem/Consignee': [('name', '70', 0)]}
        xml_space = ' \t\r\n'

        def visit(node, parent, ambiguous=False):
            canonical = re.sub(r'\[\d+\]', '', parent)
            if canonical in bound:
                for tag, maximum, minimum in bound[canonical]:
                    entries = rows(node, tag)
                    for index in range(1, len(entries) + 1) if entries else [1]:
                        path = parent + f'/{tag}[{index}]'
                        definition = checks.schema(path)
                        facets = definition.get('facets', {})
                        pinned = (definition.get('min') == minimum and definition.get('max') == 1
                                  and facets.get('base') == 'string' and facets.get('maxLength') == maximum
                                  and facets.get('pattern') == [r'\S(.|\r|\n)*\S|\S']
                                  and 'R580LT' in definition.get('rules', []))
                        known = not ambiguous and len(entries) == 1 and pinned
                        raw = entries[0].get('text', '') if known else ''
                        # Empty optional canonical placeholders are unused in the
                        # existing inspect contract, not proof of an empty XML
                        # element. Do not add an optional-field requiredness rule.
                        whitespace_known = known and (bool(raw) or minimum == 1)
                        first = checks.condition(path, 'R580LT', 'constraint' if whitespace_known else 'pending',
                            'Naudojamas prekybininko pavadinimas negali būti tuščias, vien XML whitespace ar turėti XML whitespace kraštuose; raw netaisomas.' if whitespace_known else
                            'Teksto išvadai reikia vieno tikro lauko, nedubliuoto max1 protėvio ir patvirtinto ryšio; tuščias neprivalomo lauko placeholder neįrodo XML elemento naudojimo.')
                        if whitespace_known and (not raw or raw[0] in xml_space or raw[-1] in xml_space):
                            checks.issue(first, 'Prekybininko pavadinimas negali būti tuščias arba prasidėti ar baigtis XML tarpu, tabuliacija, CR ar LF.')
                        second = checks.condition(path, 'R596LT', 'constraint' if known and raw else 'pending',
                            'Tik originalo p.427–428 išvardyti simboliai; leidžiamas neskaitmeninis simbolis negali kartotis daugiau kaip 7 kartus iš eilės. Ilgis, R645/R613 privalomumas ir R733 datos sąlygos atskiri; jie neaktyvinami.' if known and raw else
                            'Simbolių išvadai reikia vieno tikro netuščio raw lauko ir patvirtinto ryšio; missing, tuščias ar dubliuotas tekstas nėra turinio PASS.')
                        if known and raw:
                            def permitted(ch):
                                return ' ' <= ch <= '~' or ch in EXTRA_CHARACTERS
                            forbidden = sorted({ch for ch in raw if not permitted(ch)})
                            repeated = any(permitted(ch) and not '0' <= ch <= '9' and len(list(run)) > 7
                                           for ch, run in groupby(raw))
                            if forbidden:
                                checks.issue(second, 'Prekybininko pavadinime yra neleidžiamų simbolių: ' +
                                             ', '.join(character_label(ch) for ch in forbidden) + '.')
                            if repeated:
                                checks.issue(second, 'Tas pats leidžiamas prekybininko pavadinimo simbolis kartojasi daugiau kaip 7 kartus iš eilės; išimtis tik ASCII skaitmenims0–9.')
            for tag in ('Exporter', 'Declarant', 'GoodsShipment', 'Consignment', 'GoodsItem',
                        'Consignor', 'Consignee'):
                entries = rows(node, tag)
                for index, entry in enumerate(entries, 1):
                    path = parent + f'/{tag}[{index}]'
                    if re.sub(r'\[\d+\]', '', path) not in checks.schemas:
                        continue
                    duplicate = checks.schema(path).get('max') == 1 and len(entries) > 1
                    visit(entry, path, ambiguous or duplicate)

        visit(tree, 'Declaration')

    trader_name_text()

    def document_text():
        # Ten direct document field bindings p130/131/133/142/144/145.
        # R596 catalog omission is not a general description-to-rule inference.
        bound = {'Declaration/GoodsShipment/PreviousDocument': [('referenceNumber', '70', 1, ['\\S(.|\\r|\\n)*\\S|\\S'])], 'Declaration/GoodsShipment/SupportingDocument': [('referenceNumber', '70', 1, ['\\S(.|\\r|\\n)*\\S|\\S']), ('issuingAuthorityName', '70', 0, None)], 'Declaration/GoodsShipment/AdditionalReference': [('referenceNumber', '70', 0, ['\\S(.|\\r|\\n)*\\S|\\S'])], 'Declaration/GoodsShipment/Consignment/TransportDocument': [('referenceNumber', '70', 1, ['\\S(.|\\r|\\n)*\\S|\\S'])], 'Declaration/GoodsShipment/GoodsItem/PreviousDocument': [('referenceNumber', '70', 1, ['\\S(.|\\r|\\n)*\\S|\\S'])], 'Declaration/GoodsShipment/GoodsItem/SupportingDocument': [('referenceNumber', '70', 1, ['\\S(.|\\r|\\n)*\\S|\\S']), ('issuingAuthorityName', '70', 0, None)], 'Declaration/GoodsShipment/GoodsItem/AdditionalReference': [('referenceNumber', '70', 0, ['\\S(.|\\r|\\n)*\\S|\\S'])], 'Declaration/GoodsShipment/GoodsItem/TransportDocument': [('referenceNumber', '70', 1, ['\\S(.|\\r|\\n)*\\S|\\S'])]}
        xml_space = ' \t\r\n'

        def visit(node, parent, ambiguous=False):
            canonical = re.sub(r'\[\d+\]', '', parent)
            if canonical in bound:
                for tag, maximum, minimum, original_pattern in bound[canonical]:
                    entries = rows(node, tag)
                    for index in range(1, len(entries) + 1) if entries else [1]:
                        path = parent + f'/{tag}[{index}]'
                        definition = checks.schema(path)
                        facets = definition.get('facets', {})
                        pinned = (definition.get('min') == minimum and definition.get('max') == 1
                                  and facets.get('base') == 'string' and facets.get('maxLength') == maximum
                                  and facets.get('pattern') == original_pattern
                                  and 'R580LT' in definition.get('rules', []))
                        known = not ambiguous and len(entries) == 1 and pinned
                        raw = entries[0].get('text', '') if known else ''
                        # Empty optional canonical placeholders are unused in the
                        # existing inspect contract, not proof of an empty XML
                        # element. Do not add an optional-field requiredness rule.
                        whitespace_known = known and (bool(raw) or minimum == 1)
                        first = checks.condition(path, 'R580LT', 'constraint' if whitespace_known else 'pending',
                            'Naudojamas dokumento tekstas negali būti tuščias, vien XML whitespace ar turėti XML whitespace kraštuose; raw netaisomas.' if whitespace_known else
                            'Teksto išvadai reikia vieno tikro lauko, nedubliuoto max1 protėvio ir patvirtinto ryšio; tuščias neprivalomo lauko placeholder neįrodo XML elemento naudojimo.')
                        if whitespace_known and (not raw or raw[0] in xml_space or raw[-1] in xml_space):
                            checks.issue(first, 'Dokumento tekstas negali būti tuščias arba prasidėti ar baigtis XML tarpu, tabuliacija, CR ar LF.')
                        second = checks.condition(path, 'R596LT', 'constraint' if known and raw else 'pending',
                            'Tik originalo p.427–428 išvardyti simboliai; leidžiamas neskaitmeninis simbolis negali kartotis daugiau kaip 7 kartus iš eilės. Ilgis, reikšmės0 leidžiamumas, TP ir sąlyginis privalomumas atskiri; automatinio taisymo nėra.' if known and raw else
                            'Simbolių išvadai reikia vieno tikro netuščio raw lauko ir patvirtinto ryšio; missing, tuščias ar dubliuotas tekstas nėra turinio PASS.')
                        if known and raw:
                            def permitted(ch):
                                return ' ' <= ch <= '~' or ch in EXTRA_CHARACTERS
                            forbidden = sorted({ch for ch in raw if not permitted(ch)})
                            repeated = any(permitted(ch) and not '0' <= ch <= '9' and len(list(run)) > 7
                                           for ch, run in groupby(raw))
                            if forbidden:
                                checks.issue(second, 'Dokumento tekste yra neleidžiamų simbolių: ' +
                                             ', '.join(character_label(ch) for ch in forbidden) + '.')
                            if repeated:
                                checks.issue(second, 'Tas pats leidžiamas dokumento teksto simbolis kartojasi daugiau kaip 7 kartus iš eilės; išimtis tik ASCII skaitmenims0–9.')
            for tag in ('GoodsShipment', 'Consignment', 'GoodsItem', 'PreviousDocument',
                        'SupportingDocument', 'AdditionalReference', 'TransportDocument'):
                entries = rows(node, tag)
                for index, entry in enumerate(entries, 1):
                    path = parent + f'/{tag}[{index}]'
                    if re.sub(r'\[\d+\]', '', path) not in checks.schemas:
                        continue
                    duplicate = checks.schema(path).get('max') == 1 and len(entries) > 1
                    visit(entry, path, ambiguous or duplicate)

        visit(tree, 'Declaration')

    document_text()

    def delivery_text():
        # Two direct DeliveryTerms location/text bindings p132/133.
        # R596 catalog omission is not a general description-to-rule inference.
        bound = {'Declaration/GoodsShipment/DeliveryTerms': [('location', '35', 0, None), ('text', '512', 0, None)]}
        xml_space = ' \t\r\n'

        def visit(node, parent, ambiguous=False):
            canonical = re.sub(r'\[\d+\]', '', parent)
            if canonical in bound:
                for tag, maximum, minimum, original_pattern in bound[canonical]:
                    entries = rows(node, tag)
                    for index in range(1, len(entries) + 1) if entries else [1]:
                        path = parent + f'/{tag}[{index}]'
                        definition = checks.schema(path)
                        facets = definition.get('facets', {})
                        pinned = (definition.get('min') == minimum and definition.get('max') == 1
                                  and facets.get('base') == 'string' and facets.get('maxLength') == maximum
                                  and facets.get('pattern') == original_pattern
                                  and 'R580LT' in definition.get('rules', []))
                        known = not ambiguous and len(entries) == 1 and pinned
                        raw = entries[0].get('text', '') if known else ''
                        # Empty optional canonical placeholders are unused in the
                        # existing inspect contract, not proof of an empty XML
                        # element. Do not add an optional-field requiredness rule.
                        whitespace_known = known and (bool(raw) or minimum == 1)
                        first = checks.condition(path, 'R580LT', 'constraint' if whitespace_known else 'pending',
                            'Naudojamas pristatymo sąlygų tekstas negali būti tuščias, vien XML whitespace ar turėti XML whitespace kraštuose; raw netaisomas.' if whitespace_known else
                            'Teksto išvadai reikia vieno tikro lauko, nedubliuoto max1 protėvio ir patvirtinto ryšio; tuščias neprivalomo lauko placeholder neįrodo XML elemento naudojimo.')
                        if whitespace_known and (not raw or raw[0] in xml_space or raw[-1] in xml_space):
                            checks.issue(first, 'Pristatymo sąlygų tekstas negali būti tuščias arba prasidėti ar baigtis XML tarpu, tabuliacija, CR ar LF.')
                        second = checks.condition(path, 'R596LT', 'constraint' if known and raw else 'pending',
                            'Tik originalo p.427–428 išvardyti simboliai; leidžiamas neskaitmeninis simbolis negali kartotis daugiau kaip 7 kartus iš eilės. Ilgis, R745/R746 privalomumas, INCOTERM, šalis ir UN/LOCODE tikrinami atskirai; automatinio taisymo nėra.' if known and raw else
                            'Simbolių išvadai reikia vieno tikro netuščio raw lauko ir patvirtinto ryšio; missing, tuščias ar dubliuotas tekstas nėra turinio PASS.')
                        if known and raw:
                            def permitted(ch):
                                return ' ' <= ch <= '~' or ch in EXTRA_CHARACTERS
                            forbidden = sorted({ch for ch in raw if not permitted(ch)})
                            repeated = any(permitted(ch) and not '0' <= ch <= '9' and len(list(run)) > 7
                                           for ch, run in groupby(raw))
                            if forbidden:
                                checks.issue(second, 'Pristatymo sąlygų tekste yra neleidžiamų simbolių: ' +
                                             ', '.join(character_label(ch) for ch in forbidden) + '.')
                            if repeated:
                                checks.issue(second, 'Tas pats leidžiamas pristatymo sąlygų teksto simbolis kartojasi daugiau kaip 7 kartus iš eilės; išimtis tik ASCII skaitmenims0–9.')
            for tag in ('GoodsShipment', 'DeliveryTerms'):
                entries = rows(node, tag)
                for index, entry in enumerate(entries, 1):
                    path = parent + f'/{tag}[{index}]'
                    if re.sub(r'\[\d+\]', '', path) not in checks.schemas:
                        continue
                    duplicate = checks.schema(path).get('max') == 1 and len(entries) > 1
                    visit(entry, path, ambiguous or duplicate)

        visit(tree, 'Declaration')

    delivery_text()

    def seal_text():
        # One direct Seal.identifier binding p139; actual equipment/seal indices.
        # R596 catalog omission is not a general description-to-rule inference.
        bound = {'Declaration/GoodsShipment/Consignment/TransportEquipment/Seal': [('identifier', '20', 1, ['\\S(.|\\r|\\n)*\\S|\\S'])]}
        xml_space = ' \t\r\n'

        def visit(node, parent, ambiguous=False):
            canonical = re.sub(r'\[\d+\]', '', parent)
            if canonical in bound:
                for tag, maximum, minimum, original_pattern in bound[canonical]:
                    entries = rows(node, tag)
                    for index in range(1, len(entries) + 1) if entries else [1]:
                        path = parent + f'/{tag}[{index}]'
                        definition = checks.schema(path)
                        facets = definition.get('facets', {})
                        pinned = (definition.get('min') == minimum and definition.get('max') == 1
                                  and facets.get('base') == 'string' and facets.get('maxLength') == maximum
                                  and facets.get('pattern') == original_pattern
                                  and 'R580LT' in definition.get('rules', []))
                        known = not ambiguous and len(entries) == 1 and pinned
                        raw = entries[0].get('text', '') if known else ''
                        # Empty optional canonical placeholders are unused in the
                        # existing inspect contract, not proof of an empty XML
                        # element. Do not add an optional-field requiredness rule.
                        whitespace_known = known and (bool(raw) or minimum == 1)
                        first = checks.condition(path, 'R580LT', 'constraint' if whitespace_known else 'pending',
                            'Naudojamas plombos identifikatorius negali būti tuščias, vien XML whitespace ar turėti XML whitespace kraštuose; raw netaisomas.' if whitespace_known else
                            'Teksto išvadai reikia vieno tikro lauko, nedubliuoto max1 protėvio ir patvirtinto ryšio; tuščias neprivalomo lauko placeholder neįrodo XML elemento naudojimo.')
                        if whitespace_known and (not raw or raw[0] in xml_space or raw[-1] in xml_space):
                            checks.issue(first, 'Plombos identifikatorius negali būti tuščias arba prasidėti ar baigtis XML tarpu, tabuliacija, CR ar LF.')
                        second = checks.condition(path, 'R596LT', 'constraint' if known and raw else 'pending',
                            'Tik originalo p.427–428 išvardyti simboliai; leidžiamas neskaitmeninis simbolis negali kartotis daugiau kaip 7 kartus iš eilės. Ilgis, R766/R767 grupių sąlygos ir R589 eiliškumas atskiri; raw nekeičiamas, unikalumo politika nesukuriama.' if known and raw else
                            'Simbolių išvadai reikia vieno tikro netuščio raw lauko ir patvirtinto ryšio; missing, tuščias ar dubliuotas tekstas nėra turinio PASS.')
                        if known and raw:
                            def permitted(ch):
                                return ' ' <= ch <= '~' or ch in EXTRA_CHARACTERS
                            forbidden = sorted({ch for ch in raw if not permitted(ch)})
                            repeated = any(permitted(ch) and not '0' <= ch <= '9' and len(list(run)) > 7
                                           for ch, run in groupby(raw))
                            if forbidden:
                                checks.issue(second, 'Plombos identifikatoriuje yra neleidžiamų simbolių: ' +
                                             ', '.join(character_label(ch) for ch in forbidden) + '.')
                            if repeated:
                                checks.issue(second, 'Tas pats leidžiamas plombos identifikatoriaus simbolis kartojasi daugiau kaip 7 kartus iš eilės; išimtis tik ASCII skaitmenims0–9.')
            for tag in ('GoodsShipment', 'Consignment', 'TransportEquipment', 'Seal'):
                entries = rows(node, tag)
                for index, entry in enumerate(entries, 1):
                    path = parent + f'/{tag}[{index}]'
                    if re.sub(r'\[\d+\]', '', path) not in checks.schemas:
                        continue
                    duplicate = checks.schema(path).get('max') == 1 and len(entries) > 1
                    visit(entry, path, ambiguous or duplicate)

        visit(tree, 'Declaration')

    seal_text()

    def shipping_marks_text():
        # One direct Packaging.shippingMarks binding p149; actual item/package indices.
        # R596 catalog omission is not a general description-to-rule inference.
        bound = {'Declaration/GoodsShipment/GoodsItem/Packaging': [('shippingMarks', '512', 0, None)]}
        xml_space = ' \t\r\n'

        def visit(node, parent, ambiguous=False):
            canonical = re.sub(r'\[\d+\]', '', parent)
            if canonical in bound:
                for tag, maximum, minimum, original_pattern in bound[canonical]:
                    entries = rows(node, tag)
                    for index in range(1, len(entries) + 1) if entries else [1]:
                        path = parent + f'/{tag}[{index}]'
                        definition = checks.schema(path)
                        facets = definition.get('facets', {})
                        pinned = (definition.get('min') == minimum and definition.get('max') == 1
                                  and facets.get('base') == 'string' and facets.get('maxLength') == maximum
                                  and facets.get('pattern') == original_pattern
                                  and 'R580LT' in definition.get('rules', []))
                        known = not ambiguous and len(entries) == 1 and pinned
                        raw = entries[0].get('text', '') if known else ''
                        # Empty optional canonical placeholders are unused in the
                        # existing inspect contract, not proof of an empty XML
                        # element. Do not add an optional-field requiredness rule.
                        whitespace_known = known and (bool(raw) or minimum == 1)
                        first = checks.condition(path, 'R580LT', 'constraint' if whitespace_known else 'pending',
                            'Naudojamas pakuotės ženklų tekstas negali būti tuščias, vien XML whitespace ar turėti XML whitespace kraštuose; raw netaisomas.' if whitespace_known else
                            'Teksto išvadai reikia vieno tikro lauko, nedubliuoto max1 protėvio ir patvirtinto ryšio; tuščias neprivalomo lauko placeholder neįrodo XML elemento naudojimo.')
                        if whitespace_known and (not raw or raw[0] in xml_space or raw[-1] in xml_space):
                            checks.issue(first, 'Pakuotės ženklų tekstas negali būti tuščias arba prasidėti ar baigtis XML tarpu, tabuliacija, CR ar LF.')
                        second = checks.condition(path, 'R596LT', 'constraint' if known and raw else 'pending',
                            'Tik originalo p.427–428 išvardyti simboliai; leidžiamas neskaitmeninis simbolis negali kartotis daugiau kaip 7 kartus iš eilės. Originali ilgio riba512, R925 pereinamojo laikotarpio riba, esamos R926/R927 sąlygos ir R589 eiliškumas atskiri; raw nekeičiamas, unikalumo politika nesukuriama.' if known and raw else
                            'Simbolių išvadai reikia vieno tikro netuščio raw lauko ir patvirtinto ryšio; missing, tuščias ar dubliuotas tekstas nėra turinio PASS.')
                        if known and raw:
                            def permitted(ch):
                                return ' ' <= ch <= '~' or ch in EXTRA_CHARACTERS
                            forbidden = sorted({ch for ch in raw if not permitted(ch)})
                            repeated = any(permitted(ch) and not '0' <= ch <= '9' and len(list(run)) > 7
                                           for ch, run in groupby(raw))
                            if forbidden:
                                checks.issue(second, 'Pakuotės ženklų tekste yra neleidžiamų simbolių: ' +
                                             ', '.join(character_label(ch) for ch in forbidden) + '.')
                            if repeated:
                                checks.issue(second, 'Tas pats leidžiamas pakuotės ženklų teksto simbolis kartojasi daugiau kaip 7 kartus iš eilės; išimtis tik ASCII skaitmenims0–9.')
            for tag in ('GoodsShipment', 'GoodsItem', 'Packaging'):
                entries = rows(node, tag)
                for index, entry in enumerate(entries, 1):
                    path = parent + f'/{tag}[{index}]'
                    if re.sub(r'\[\d+\]', '', path) not in checks.schemas:
                        continue
                    duplicate = checks.schema(path).get('max') == 1 and len(entries) > 1
                    visit(entry, path, ambiguous or duplicate)

        visit(tree, 'Declaration')

    shipping_marks_text()

    def deferred_payment_text():
        # One direct DeferredPayments.deferredPayment binding p125; actual root row indices.
        # R596 catalog omission is not a general description-to-rule inference.
        bound = {'Declaration/DeferredPayments': [('deferredPayment', '35', 1, ['\\S(.|\\r|\\n)*\\S|\\S'])]}
        xml_space = ' \t\r\n'

        def visit(node, parent, ambiguous=False):
            canonical = re.sub(r'\[\d+\]', '', parent)
            if canonical in bound:
                for tag, maximum, minimum, original_pattern in bound[canonical]:
                    entries = rows(node, tag)
                    for index in range(1, len(entries) + 1) if entries else [1]:
                        path = parent + f'/{tag}[{index}]'
                        definition = checks.schema(path)
                        facets = definition.get('facets', {})
                        pinned = (definition.get('min') == minimum and definition.get('max') == 1
                                  and facets.get('base') == 'string' and facets.get('maxLength') == maximum
                                  and facets.get('pattern') == original_pattern
                                  and 'R580LT' in definition.get('rules', []))
                        known = not ambiguous and len(entries) == 1 and pinned
                        raw = entries[0].get('text', '') if known else ''
                        # Empty optional canonical placeholders are unused in the
                        # existing inspect contract, not proof of an empty XML
                        # element. Do not add an optional-field requiredness rule.
                        whitespace_known = known and (bool(raw) or minimum == 1)
                        first = checks.condition(path, 'R580LT', 'constraint' if whitespace_known else 'pending',
                            'Naudojamas atidėto mokėjimo tekstas negali būti tuščias, vien XML whitespace ar turėti XML whitespace kraštuose; raw netaisomas.' if whitespace_known else
                            'Teksto išvadai reikia vieno tikro lauko, nedubliuoto max1 protėvio ir patvirtinto ryšio; tuščias neprivalomo lauko placeholder neįrodo XML elemento naudojimo.')
                        if whitespace_known and (not raw or raw[0] in xml_space or raw[-1] in xml_space):
                            checks.issue(first, 'Atidėto mokėjimo tekstas negali būti tuščias arba prasidėti ar baigtis XML tarpu, tabuliacija, CR ar LF.')
                        second = checks.condition(path, 'R596LT', 'constraint' if known and raw else 'pending',
                            'Tik originalo p.427–428 išvardyti simboliai; leidžiamas neskaitmeninis simbolis negali kartotis daugiau kaip 7 kartus iš eilės. Originalus ilgis35, esamas R967 grupės draudimas ir R589 eiliškumas atskiri; raw nekeičiamas, grupės naudojimas neleidžiamas turinio išvada, unikalumo politika nesukuriama.' if known and raw else
                            'Simbolių išvadai reikia vieno tikro netuščio raw lauko ir patvirtinto ryšio; missing, tuščias ar dubliuotas tekstas nėra turinio PASS.')
                        if known and raw:
                            def permitted(ch):
                                return ' ' <= ch <= '~' or ch in EXTRA_CHARACTERS
                            forbidden = sorted({ch for ch in raw if not permitted(ch)})
                            repeated = any(permitted(ch) and not '0' <= ch <= '9' and len(list(run)) > 7
                                           for ch, run in groupby(raw))
                            if forbidden:
                                checks.issue(second, 'Atidėto mokėjimo tekste yra neleidžiamų simbolių: ' +
                                             ', '.join(character_label(ch) for ch in forbidden) + '.')
                            if repeated:
                                checks.issue(second, 'Tas pats leidžiamas atidėto mokėjimo teksto simbolis kartojasi daugiau kaip 7 kartus iš eilės; išimtis tik ASCII skaitmenims0–9.')
            for tag in ('DeferredPayments',):
                entries = rows(node, tag)
                for index, entry in enumerate(entries, 1):
                    path = parent + f'/{tag}[{index}]'
                    if re.sub(r'\[\d+\]', '', path) not in checks.schemas:
                        continue
                    duplicate = checks.schema(path).get('max') == 1 and len(entries) > 1
                    visit(entry, path, ambiguous or duplicate)

        visit(tree, 'Declaration')

    deferred_payment_text()

    def vehicle_text():
        # Five direct Vehicle text bindings p151; actual GoodsItem indices.
        # R596 catalog omission is not a general description-to-rule inference.
        bound = {'Declaration/GoodsShipment/GoodsItem/Vehicle': [('model', '35', 1, ['\\S(.|\\r|\\n)*\\S|\\S']), ('colour', '35', 1, ['\\S(.|\\r|\\n)*\\S|\\S']), ('vinNumber', '35', 1, ['\\S(.|\\r|\\n)*\\S|\\S']), ('engineNumber', '35', 0, ['\\S(.|\\r|\\n)*\\S|\\S']), ('description', '512', 0, ['\\S(.|\\r|\\n)*\\S|\\S'])]}
        xml_space = ' \t\r\n'

        def visit(node, parent, ambiguous=False):
            canonical = re.sub(r'\[\d+\]', '', parent)
            if canonical in bound:
                for tag, maximum, minimum, original_pattern in bound[canonical]:
                    entries = rows(node, tag)
                    for index in range(1, len(entries) + 1) if entries else [1]:
                        path = parent + f'/{tag}[{index}]'
                        definition = checks.schema(path)
                        facets = definition.get('facets', {})
                        pinned = (definition.get('min') == minimum and definition.get('max') == 1
                                  and facets.get('base') == 'string' and facets.get('maxLength') == maximum
                                  and facets.get('pattern') == original_pattern
                                  and 'R580LT' in definition.get('rules', []))
                        known = not ambiguous and len(entries) == 1 and pinned
                        raw = entries[0].get('text', '') if known else ''
                        # Empty optional canonical placeholders are unused in the
                        # existing inspect contract, not proof of an empty XML
                        # element. Do not add an optional-field requiredness rule.
                        whitespace_known = known and (bool(raw) or minimum == 1)
                        first = checks.condition(path, 'R580LT', 'constraint' if whitespace_known else 'pending',
                            'Naudojamas transporto priemonės tekstas negali būti tuščias, vien XML whitespace ar turėti XML whitespace kraštuose; raw netaisomas.' if whitespace_known else
                            'Teksto išvadai reikia vieno tikro lauko, nedubliuoto max1 protėvio ir patvirtinto ryšio; tuščias neprivalomo lauko placeholder neįrodo XML elemento naudojimo.')
                        if whitespace_known and (not raw or raw[0] in xml_space or raw[-1] in xml_space):
                            checks.issue(first, 'Transporto priemonės tekstas negali būti tuščias arba prasidėti ar baigtis XML tarpu, tabuliacija, CR ar LF.')
                        second = checks.condition(path, 'R596LT', 'constraint' if known and raw else 'pending',
                            'Tik originalo p.427–428 išvardyti simboliai; leidžiamas neskaitmeninis simbolis negali kartotis daugiau kaip 7 kartus iš eilės. Originalus ilgis, privalomumas ir esamos R919/R920/R921/R922/R923/R963 sąlygos atskiri; raw nekeičiamas, VIN algoritmo ar unikalumo politikos nėra.' if known and raw else
                            'Simbolių išvadai reikia vieno tikro netuščio raw lauko ir patvirtinto ryšio; missing, tuščias ar dubliuotas tekstas nėra turinio PASS.')
                        if known and raw:
                            def permitted(ch):
                                return ' ' <= ch <= '~' or ch in EXTRA_CHARACTERS
                            forbidden = sorted({ch for ch in raw if not permitted(ch)})
                            repeated = any(permitted(ch) and not '0' <= ch <= '9' and len(list(run)) > 7
                                           for ch, run in groupby(raw))
                            if forbidden:
                                checks.issue(second, 'Transporto priemonės tekste yra neleidžiamų simbolių: ' +
                                             ', '.join(character_label(ch) for ch in forbidden) + '.')
                            if repeated:
                                checks.issue(second, 'Tas pats leidžiamas transporto priemonės teksto simbolis kartojasi daugiau kaip 7 kartus iš eilės; išimtis tik ASCII skaitmenims0–9.')
            for tag in ('GoodsShipment', 'GoodsItem', 'Vehicle'):
                entries = rows(node, tag)
                for index, entry in enumerate(entries, 1):
                    path = parent + f'/{tag}[{index}]'
                    if re.sub(r'\[\d+\]', '', path) not in checks.schemas:
                        continue
                    duplicate = checks.schema(path).get('max') == 1 and len(entries) > 1
                    visit(entry, path, ambiguous or duplicate)

        visit(tree, 'Declaration')

    vehicle_text()

    def gun_text():
        # Six direct Gun/SerialNumber bindings p151-152; actual repeated indices.
        # R596 catalog omission is not a general description-to-rule inference.
        bound = {'Declaration/GoodsShipment/GoodsItem/Gun': [('category', '35', 1, ['\\S(.|\\r|\\n)*\\S|\\S']), ('type', '35', 1, ['\\S(.|\\r|\\n)*\\S|\\S']), ('model', '35', 1, ['\\S(.|\\r|\\n)*\\S|\\S']), ('calibre', '35', 1, ['\\S(.|\\r|\\n)*\\S|\\S']), ('description', '70', 0, ['\\S(.|\\r|\\n)*\\S|\\S'])], 'Declaration/GoodsShipment/GoodsItem/Gun/SerialNumber': [('number', '35', 1, ['\\S(.|\\r|\\n)*\\S|\\S'])]}
        xml_space = ' \t\r\n'

        def visit(node, parent, ambiguous=False):
            canonical = re.sub(r'\[\d+\]', '', parent)
            if canonical in bound:
                for tag, maximum, minimum, original_pattern in bound[canonical]:
                    entries = rows(node, tag)
                    for index in range(1, len(entries) + 1) if entries else [1]:
                        path = parent + f'/{tag}[{index}]'
                        definition = checks.schema(path)
                        facets = definition.get('facets', {})
                        pinned = (definition.get('min') == minimum and definition.get('max') == 1
                                  and facets.get('base') == 'string' and facets.get('maxLength') == maximum
                                  and facets.get('pattern') == original_pattern
                                  and 'R580LT' in definition.get('rules', []))
                        known = not ambiguous and len(entries) == 1 and pinned
                        raw = entries[0].get('text', '') if known else ''
                        # Empty optional canonical placeholders are unused in the
                        # existing inspect contract, not proof of an empty XML
                        # element. Do not add an optional-field requiredness rule.
                        whitespace_known = known and (bool(raw) or minimum == 1)
                        first = checks.condition(path, 'R580LT', 'constraint' if whitespace_known else 'pending',
                            'Naudojamas ginklo tekstas negali būti tuščias, vien XML whitespace ar turėti XML whitespace kraštuose; raw netaisomas.' if whitespace_known else
                            'Teksto išvadai reikia vieno tikro lauko, nedubliuoto max1 protėvio ir patvirtinto ryšio; tuščias neprivalomo lauko placeholder neįrodo XML elemento naudojimo.')
                        if whitespace_known and (not raw or raw[0] in xml_space or raw[-1] in xml_space):
                            checks.issue(first, 'Ginklo tekstas negali būti tuščias arba prasidėti ar baigtis XML tarpu, tabuliacija, CR ar LF.')
                        second = checks.condition(path, 'R596LT', 'constraint' if known and raw else 'pending',
                            'Tik originalo p.427–428 išvardyti simboliai; leidžiamas neskaitmeninis simbolis negali kartotis daugiau kaip 7 kartus iš eilės. Originalus ilgis, privalomumas, R589 eiliškumas ir esamas R919 Vehicle konfliktas atskiri; raw nekeičiamas, klasifikavimo, licencijavimo ar numerio unikalumo politika nesukuriama.' if known and raw else
                            'Simbolių išvadai reikia vieno tikro netuščio raw lauko ir patvirtinto ryšio; missing, tuščias ar dubliuotas tekstas nėra turinio PASS.')
                        if known and raw:
                            def permitted(ch):
                                return ' ' <= ch <= '~' or ch in EXTRA_CHARACTERS
                            forbidden = sorted({ch for ch in raw if not permitted(ch)})
                            repeated = any(permitted(ch) and not '0' <= ch <= '9' and len(list(run)) > 7
                                           for ch, run in groupby(raw))
                            if forbidden:
                                checks.issue(second, 'Ginklo tekste yra neleidžiamų simbolių: ' +
                                             ', '.join(character_label(ch) for ch in forbidden) + '.')
                            if repeated:
                                checks.issue(second, 'Tas pats leidžiamas ginklo teksto simbolis kartojasi daugiau kaip 7 kartus iš eilės; išimtis tik ASCII skaitmenims0–9.')
            for tag in ('GoodsShipment', 'GoodsItem', 'Gun', 'SerialNumber'):
                entries = rows(node, tag)
                for index, entry in enumerate(entries, 1):
                    path = parent + f'/{tag}[{index}]'
                    if re.sub(r'\[\d+\]', '', path) not in checks.schemas:
                        continue
                    duplicate = checks.schema(path).get('max') == 1 and len(entries) > 1
                    visit(entry, path, ambiguous or duplicate)

        visit(tree, 'Declaration')

    gun_text()

    def address_transition_lengths():
        # The original 449-450 condition includes validation date <= TPendDate.
        # Today's reference-list date and a public AES deployment announcement
        # do not establish this canonical validation context. Report the missing
        # dependency, without executing an invented active or inactive branch.
        groups = {'Declaration/Exporter/Address', 'Declaration/Declarant/Address',
                  'Declaration/GoodsShipment/Consignment/Consignee/Address',
                  'Declaration/GoodsShipment/GoodsItem/Consignee/Address'}

        def visit(node, parent, ambiguous=False):
            canonical = re.sub(r'\[\d+\]', '', parent)
            if canonical in groups:
                for tag, rule, limit in (('streetAndNumber', 'R733LT', 35), ('postcode', 'R735LT', 9)):
                    entries = rows(node, tag)
                    paths = [parent + f'/{tag}[{i}]' for i in range(1, len(entries) + 1)] or [parent + f'/{tag}[1]']
                    for path in paths:
                        reason = (f'Originalo pereinamojo laikotarpio {limit} ženklų riba taikoma tik kai '
                                  'validavimo data <= TPendDate. Patvirtintas validavimo datos šaltinis ir '
                                  'šiai taisyklių redakcijai bei aplinkai taikoma TPendDate nenustatyti; '
                                  'nei aktyvi, nei neaktyvi šaka nepasirenkama ir ilgio klaida netaikoma.')
                        if ambiguous or len(entries) != 1:
                            reason += ' Taip pat reikia vieno tikro lauko ir nedubliuoto max1 protėvio.'
                        checks.condition(path, rule, 'pending', reason)
            for tag in ('Exporter', 'Declarant', 'GoodsShipment', 'Consignment', 'GoodsItem', 'Consignee', 'Address'):
                entries = rows(node, tag)
                for index, entry in enumerate(entries, 1):
                    path = parent + f'/{tag}[{index}]'
                    if re.sub(r'\[\d+\]', '', path) not in checks.schemas:
                        continue
                    duplicate = checks.schema(path).get('max') == 1 and len(entries) > 1
                    visit(entry, path, ambiguous or duplicate)

        visit(tree, 'Declaration')

    address_transition_lengths()

    for si, shipment in enumerate(rows(tree, 'GoodsShipment'), 1):
        sp = f'Declaration/GoodsShipment[{si}]'
        collection(shipment, sp)
        for gi, item in enumerate(rows(shipment, 'GoodsItem'), 1):
            description(item, sp + f'/GoodsItem[{gi}]')
            collection(item, sp + f'/GoodsItem[{gi}]')

    return checks.issues, checks.conditions, {
        'rules': list(PAGES), 'complete': False, 'on': day, 'unavailable_lists': missing,
        'pending_fields': len({c['path'] for c in checks.conditions if c['status'] == 'pending'}),
        'notes': [CONTACT_TEXT_COVERAGE_NOTE, ADDRESS_TP_COVERAGE_NOTE]}
