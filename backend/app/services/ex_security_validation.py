"""Narrow IE515 v3.10 safety group rules, verified official volume III pp459/465/467.

No network, no write, no default payment/route, no guessed TPendDate.
This is a partial business validator, never a customs acceptance certificate.
"""
from datetime import date
from app.services.ex_goods_validation import FieldChecks, rows, value, dated_lists

PAGES = {'R761LT': [459], 'R778LT': [465], 'R902LT': [467], 'R903LT': [467]}
SIMPLIFIED = frozenset({'B', 'C', 'E', 'F'})
AUTO_TRANSITION = object()
AES_TRANSITION = {
    'end_date': '2025-12-14', 'post_transition_from': '2025-12-15',
    'end_timestamp': '2025-12-14T23:59:59+01:00',
    'scope': 'AES export, supported IE5153.10 R778LT only',
    'legal_source': 'https://eur-lex.europa.eu/eli/reg_impl/2025/512/oj/eng',
    'legal_article': '56',
    'technical_source': 'https://www.revenue.ie/en/customs/businesses/electronic-systems/ais/ecustoms-notifications/2025/ecustoms-notification-20-2025.pdf',
    'technical_page': 1, 'verified_on': '2026-10-31',
}



def used(node):
    return bool(str(node.get('text', '')).strip()) or any(used(c) for c in node.get('children', []))


def transition_phase(on, end):
    if end is None:
        return 'unknown'
    try:
        if not isinstance(end, str) or date.fromisoformat(end).isoformat() != end:
            return 'unknown'
        return 'before_or_at_end' if date.fromisoformat(on) <= date.fromisoformat(end) else 'after_end'
    except (ValueError, TypeError):
        return 'unknown'


def validate_security_conditions(spec, tree, existing_issues=(), unavailable_lists=(), *, on=None, transition_end=AUTO_TRANSITION, evaluated_conditions=()):
    if spec['id'] != 'ex-ie515-3.10':
        return [], [], {'rules': [], 'notes': [], 'complete': False, 'unavailable_lists': []}
    day = on or date.today().isoformat()
    codes, missing = dated_lists({'428COM', '463COM', '419COM'}, day)
    checks = FieldChecks(spec, existing_issues, set(unavailable_lists) | set(missing), PAGES)
    additional = checks.known(tree, 'Declaration', 'additionalDeclarationType')
    if additional not in {'A', 'B', 'C', 'D', 'E', 'F', 'X', 'Y', 'Z'}:
        additional = None
    security = checks.known(tree, 'Declaration', 'security')
    if security not in codes.get('428COM', set()):
        security = None
    bound_source = transition_end is AUTO_TRANSITION
    transition_end = AES_TRANSITION['end_date'] if bound_source else transition_end
    phase = transition_phase(day, transition_end)

    def group(path, rule, status, reason):
        condition = checks.condition(path, rule, status, reason)
        names = {'Carrier': 'Vežėjas', 'CountryOfRoutingOfConsignment': 'Maršruto šalys',
                 'TransportCharges': 'Transporto apmokėjimo duomenys', 'methodOfPayment': 'Transporto apmokėjimo būdas'}
        tag = path.rsplit('/', 1)[-1].split('[', 1)[0]
        condition['label'] = names.get(tag, condition['label'])
        return condition

    for si, shipment in enumerate(rows(tree, 'GoodsShipment'), 1):
        sp = f'Declaration/GoodsShipment[{si}]'
        items = [(n, sp + f'/GoodsItem[{i}]') for i, n in enumerate(rows(shipment, 'GoodsItem'), 1)]
        # R902 applies between a consignment and all goods items of its shipment.
        consignments = rows(shipment, 'Consignment')
        shipment_pay_used = any(used(n) for con in consignments for n in rows(con, 'TransportCharges'))
        for ci, con in enumerate(consignments, 1):
            cp = sp + f'/Consignment[{ci}]'
            carriers = rows(con, 'Carrier')
            carrier_state = 'pending' if additional is None else 'required' if additional == 'A' else 'optional'
            group(cp + '/Carrier[1]', 'R761LT', carrier_state,
                  'Įprastai deklaracijai būtina nurodyti vežėją.' if carrier_state == 'required' else
                  'Vežėjo privalomumui reikia tinkamo papildomo deklaracijos tipo.' if carrier_state == 'pending' else
                  'Ši taisyklė kitam papildomam tipui vežėjo neprivalomumo išimties nepatvirtina; čia nėra papildomo A tipo reikalavimo.')
            if carrier_state in ('required', 'pending'):
                checks.field(carriers[0] if carriers else {}, cp + '/Carrier[1]', 'identificationNumber',
                             'R761LT', carrier_state, 'Vežėjas turi būti nurodytas jo identifikavimo numeriu; įmonės ar banko numerio į šį lauką nekelti.')
            route_present = any(used(n) for n in rows(con, 'CountryOfRoutingOfConsignment'))
            if security is None:
                status = 'pending'
                reason = 'Maršruto reikalavimui reikia tinkamo saugos požymio ir galiojančio žinyno.'
            elif security != '2' or phase == 'before_or_at_end':
                status = 'optional'
                reason = 'Pagal šią taisyklės šaką papildomo maršruto privalomumo nenustatyta; esami duomenys išlieka.'
            elif phase == 'after_end':
                status = 'required'
                reason = 'Teikiant saugos duomenis kartu, po patvirtintos pereinamojo laikotarpio pabaigos būtinos maršruto šalys.'
            elif route_present:
                status = 'constraint'
                reason = 'Maršruto grupė pateikta; pereinamojo laikotarpio data nežinoma. Vien kodų buvimas neįrodo viso faktinio maršruto pilnumo.'
            else:
                status = 'pending'
                reason = 'Teikiant saugos duomenis kartu, maršruto privalomumas priklauso nuo oficialios pereinamojo laikotarpio pabaigos. Data nepatvirtinta, todėl trūkstamas maršrutas nelaikomas neprivalomu.'
            condition = group(cp + '/CountryOfRoutingOfConsignment[1]', 'R778LT', status, reason)
            if status == 'required' and not route_present:
                checks.issue(condition, 'Trūksta maršruto šalių. Neužpildyti jų iš geografinio spėjimo.')
            payment_status = 'pending' if additional is None else 'prohibited' if additional in SIMPLIFIED else 'optional'
            for pi, node in enumerate(rows(con, 'TransportCharges') or [{}], 1):
                c = group(cp + f'/TransportCharges[{pi}]', 'R902LT', payment_status,
                          'Supaprastintoje deklaracijoje transporto apmokėjimo duomenys nepildomi.' if payment_status == 'prohibited' else
                          'Apmokėjimo taikymui reikia tinkamo papildomo deklaracijos tipo.' if payment_status == 'pending' else
                          'Apmokėjimo būdas siuntos lygiu pasirenkamas tik iš žinomo šaltinio; šis punktas jo visuotinai nereikalauja.')
                if payment_status == 'prohibited' and used(node):
                    checks.issue(c, 'Šios deklaracijos rūšiai transporto apmokėjimo grupės naudoti negalima.')
        known_item_payments = []
        for item, ip in items:
            status = 'pending' if additional is None else 'prohibited' if additional in SIMPLIFIED or shipment_pay_used else 'optional'
            for pi, node in enumerate(rows(item, 'TransportCharges') or [{}], 1):
                pp = ip + f'/TransportCharges[{pi}]'
                c = group(pp, 'R902LT', status,
                          'Transporto apmokėjimo duomenys negali būti kartu siuntos ir prekių lygiu; supaprastintiems tipams jie draudžiami.' if status == 'prohibited' else
                          'Apmokėjimo taikymui reikia tinkamo papildomo deklaracijos tipo.' if status == 'pending' else
                          'Prekės apmokėjimo duomenys galimi, kai jie nepateikti siuntos lygiu ir yra pagrįsti šaltiniu.')
                if status == 'prohibited' and used(node):
                    checks.issue(c, 'Pašalinkite siuntos ir prekės lygio dubliavimą arba supaprastintai deklaracijai draudžiamą grupę; tikrintuvas pats duomenų netrina.')
            payment_nodes = rows(item, 'TransportCharges')
            raw = value(payment_nodes[0], 'methodOfPayment') if len(payment_nodes) == 1 else ''
            valid = raw in codes.get('463COM', set()) and not any(i['path'].startswith(ip + '/TransportCharges') for i in existing_issues)
            known_item_payments.append((ip, raw if valid else None))
        if len(items) > 1 and additional not in SIMPLIFIED:
            values = [v for _, v in known_item_payments]
            if all(values) and len(set(values)) == 1:
                for ip, _ in known_item_payments:
                    c = group(ip + '/TransportCharges[1]/methodOfPayment[1]', 'R903LT', 'constraint',
                              'Vienodas apmokėjimo būdas visoms prekėms turi būti pateikiamas siuntos lygiu.')
                    checks.issue(c, 'Visoms prekėms pakartotas vienodas apmokėjimo būdas; naudokite siuntos lygį.')
            elif any(values) and not all(values):
                for ip, val in known_item_payments:
                    if val:
                        group(ip + '/TransportCharges[1]/methodOfPayment[1]', 'R903LT', 'pending',
                              'Visų prekių apmokėjimo palyginimui reikia likusių pagrįstų reikšmių; jos nenumatomos pagal jau užpildytą prekę.')
    # The source-pinned conditional validator owns these two payment rules in
    # the assembled form check. Do not add a second, less strict interpretation
    # of blank groups / raw codes after that validator has reported pending.
    owned={rule for condition in evaluated_conditions for rule in condition.get('rules',[])
           if rule in {'R902LT','R903LT'}}
    checks.issues[:]=[i for i in checks.issues if not owned.intersection(i.get('rules',[]))]
    checks.conditions[:]=[c for c in checks.conditions if not owned.intersection(c.get('rules',[]))]
    return checks.issues, checks.conditions, {
        'rules': list(PAGES), 'complete': False, 'on': day, 'transition_phase': phase,
        'transition_end_source_verified': bound_source,
        'transition_end': transition_end,
        'transition_source': dict(AES_TRANSITION) if bound_source else None, 'unavailable_lists': missing,
        'notes': ['Vežėjo, maršruto ir apmokėjimo grupių taisyklės vertinamos nepriklausomai nuo schemos min0.',
                  'R778LT naudoja oficialiais AES šaltiniais susietą ribą; nežinomas ar netaisyklingas vidinis kontekstas lieka pending. Kitoms nuo laikotarpio priklausančioms taisyklėms ši jungtis automatiškai netaikoma.',
                  'Tikrinami pateikti kodai ir struktūra, ne visas faktinis maršrutas ar išorinė EORI registracija. Nepakeičiami duomenys ir nepatvirtinama siuntimo parengtis.']}
