"""IE515 v3.10 item-level draft checks, iMDAS-CLIENT-IS-EN volume III.

Checks use original indexed XML paths. Missing values are never numerical zero;
neither conditions nor issues change the draft or certify submission readiness.
Rules depending on TPendDate or external customs systems are outside this scope.
"""
from contextlib import closing
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re
import sqlite3

PAGES = {'R905LT': [468], 'R907LT': [468], 'R908LT': [468, 469],
         'R909LT': [469], 'R910LT': [469], 'R926LT': [473],
         'R927LT': [473, 474], 'R928LT': [474], 'R936LT': [476],
         'R1038LT': [502], 'R1039LT': [502], 'R1223LT': [513]}
SNAPSHOT = Path(__file__).resolve().parents[1] / 'customs/reference/imdas-20260925.sqlite'


def dated_lists(identifiers, day):
    """Read the same dated official snapshot as classifier validation; no guessed codes."""
    if not SNAPSHOT.is_file():
        return {}, sorted(identifiers)
    with closing(sqlite3.connect(SNAPSHOT.as_uri() + '?mode=ro', uri=True)) as db:
        available = {row[0] for row in db.execute('SELECT id FROM lists')}
        result = {name: {row[0] for row in db.execute(
            "SELECT code FROM entries WHERE list_id=? AND (valid_from='' OR valid_from<=?) AND (valid_to='' OR valid_to>=?)",
            (name, day, day))} for name in identifiers if name in available}
    # An absent/empty dated list cannot establish that a package is an ordinary one.
    missing = sorted(name for name in identifiers if not result.get(name))
    return result, missing


def packaging_lists(day):
    return dated_lists({'437COM', '495COM', '496COM'}, day)


def rows(node, tag):
    return [c for c in node.get('children', []) if c['tag'] == tag]


def value(node, tag):
    return next((c.get('text', '').strip() for c in rows(node, tag)), '')


class FieldChecks:
    """Shared indexed field reporting for local EX conditions; never mutate the tree."""
    def __init__(self, spec, existing_issues, unavailable, rule_pages=PAGES):
        self.issues, self.conditions, self.schemas = [], [], {}
        self.rule_pages = rule_pages
        self.invalid = {i['path'] for i in existing_issues}
        self.unavailable = set(unavailable)
        def index(node, path):
            self.schemas[path] = node
            for child in node['children']:
                index(child, path + '/' + child['tag'])
        index(spec['tree'], 'Declaration')

    def schema(self, path):
        return self.schemas[re.sub(r'\[\d+\]', '', path)]

    def condition(self, path, rule, status, reason):
        s = self.schema(path)
        rules = [rule] if isinstance(rule, str) else list(rule)
        item = {'path': path, 'label': s['label'], 'de': s.get('de'),
                'rules': rules, 'status': status, 'reason': reason,
                'source_pages': sorted({p for r in rules for p in self.rule_pages[r]})}
        self.conditions.append(item)
        return item

    def issue(self, item, message):
        self.issues.append({key: item[key] for key in ('path', 'label', 'de', 'rules', 'source_pages')}
                           | {'message': message, 'kind': 'conditional'})

    def field(self, node, parent, tag, rule, status, reason):
        item = self.condition(parent + '/' + tag + '[1]', rule, status, reason)
        used = bool(value(node, tag))
        if status == 'required' and not used:
            self.issue(item, 'Privaloma užpildyti. ' + reason)
        if status == 'prohibited' and used:
            self.issue(item, 'Šio lauko pildyti negalima. ' + reason)
        return item

    def known(self, node, parent, tag):
        path = parent + '/' + tag + '[1]'
        code = self.schema(path).get('codelist')
        if path in self.invalid or parent + '/' + tag in self.invalid:
            return None
        if code and (code in self.unavailable or 'snapshot' in self.unavailable):
            return None
        return value(node, tag) or None

    def number(self, node, parent, tag):
        raw = self.known(node, parent, tag)
        if raw is None or not re.fullmatch(r'[+-]?\d+(?:\.\d+)?', raw):
            return None
        try:
            n = Decimal(raw)
            facets = self.schema(parent + '/' + tag + '[1]').get('facets', {})
            if n < 0 or (facets.get('base') != 'decimal' and n != n.to_integral_value()):
                return None
            if 'minExclusive' in facets and n <= Decimal(facets['minExclusive']):
                return None
            if 'fractionDigits' in facets and max(0, -n.as_tuple().exponent) > int(facets['fractionDigits']):
                return None
            # Match XSD's value-space totalDigits: trailing fractional zeros do not add digits.
            digits = n.normalize().as_tuple()
            if 'totalDigits' in facets and len(digits.digits) + max(0, digits.exponent) > int(facets['totalDigits']):
                return None
            return n
        except InvalidOperation:
            return None


def validate_goods_conditions(spec, tree, existing_issues=(), unavailable_lists=()):
    if spec['id'] != 'ex-ie515-3.10':
        return [], [], {'rules': [], 'complete': False, 'pending_fields': 0}
    checks = FieldChecks(spec, existing_issues, unavailable_lists)
    day = date.today().isoformat()
    codes, missing_lists = packaging_lists(day)
    lists_ready = not missing_lists
    additional = checks.known(tree, 'Declaration', 'additionalDeclarationType')

    for sn, shipment in enumerate(rows(tree, 'GoodsShipment'), 1):
        sp = f'Declaration/GoodsShipment[{sn}]'
        goods = []
        for index, node in enumerate(rows(shipment, 'GoodsItem'), 1):
            gp = sp + f'/GoodsItem[{index}]'
            packages = []
            for pn, package in enumerate(rows(node, 'Packaging'), 1):
                pp = gp + f'/Packaging[{pn}]'
                kind = checks.known(package, pp, 'typeOfPackages')
                category = None
                if lists_ready and kind in codes['437COM']:
                    category = 'bulk' if kind in codes['495COM'] else 'unpacked' if kind in codes['496COM'] else 'packed'
                packages.append({'node': package, 'path': pp, 'category': category,
                                 'count': checks.number(package, pp, 'numberOfPackages'),
                                 'marks': checks.known(package, pp, 'shippingMarks')})
            goods.append({'node': node, 'path': gp, 'packages': packages,
                          'gross': checks.number(node, gp, 'grossMass'),
                          'net': checks.number(node, gp, 'netMass')})

        for item_index, item in enumerate(goods):
            node, gp, packages = item['node'], item['path'], item['packages']
            gross, net = item['gross'], item['net']
            status = 'pending' if additional is None else 'prohibited' if additional in {'B', 'C', 'E', 'F'} else 'required'
            checks.field(node, gp, 'statisticalValue', 'R905LT', status,
                         'Nurodykite galiojantį papildomą deklaracijos tipą.' if additional is None else
                         'Papildomiems tipams B, C, E, F statistinė vertė nepildoma.' if status == 'prohibited' else
                         'Šiam papildomam deklaracijos tipui reikia prekės statistinės vertės.')

            c = checks.condition(gp + '/netMass[1]', 'R907LT',
                                 'pending' if gross is None or net is None else 'constraint',
                                 'Kai bruto masė didesnė už 0, šios prekės neto masė negali jos viršyti.' +
                                 (' Palyginimui dar reikia tinkamai įvestų abiejų svorių.' if gross is None or net is None else ''))
            if gross is not None and gross > 0 and net is not None and net > gross:
                checks.issue(c, f'Neto masė {net} kg viršija šios prekės bruto masę {gross} kg.')

            quantities = [p['count'] for p in packages]
            complete = bool(quantities) and all(n is not None for n in quantities)
            package_total = sum(quantities, Decimal(0)) if complete else None
            c = checks.condition(gp + '/grossMass[1]', 'R908LT',
                'pending' if package_total is None else 'required',
                'Kai šios prekės pakuočių kiekių suma 0, bruto masė turi būti 0; kai suma teigiama – bruto masė turi būti didesnė už 0.' +
                (' Suma neapskaičiuota: yra neužpildytų, neteisingų arba netaikomų kiekių; jie nelaikomi nuliais.' if package_total is None else ''))
            if package_total is not None:
                if not value(node, 'grossMass'):
                    checks.issue(c, 'Įrašykite bruto masę pagal šios prekės pakuočių kiekių sumą: ' + str(package_total) + '.')
                elif gross is not None and ((package_total == 0 and gross != 0) or (package_total > 0 and gross <= 0)):
                    checks.issue(c, f'Pakuočių kiekių suma {package_total}; bruto masė turi būti ' + ('0 kg.' if package_total == 0 else 'didesnė už 0 kg.'))

            if gross == 0:
                others = [g['gross'] for j, g in enumerate(goods) if j != item_index]
                positive = any(n is not None and n > 0 for n in others)
                pending = not positive and any(n is None for n in others)
                c = checks.condition(gp + '/grossMass[1]', 'R909LT', 'pending' if pending else 'constraint',
                    'Kai šios prekės bruto masė 0, bent vienos kitos prekės bruto masė turi būti didesnė už 0.' +
                    (' Kitų prekių svoriai dar neužpildyti arba neteisingi.' if pending else ''))
                if not positive and not pending:
                    checks.issue(c, 'Nė vienai kitai šios siuntos prekei nenurodyta teigiama bruto masė; visoms prekėms negali likti 0 kg.')

            for p in packages:
                package, pp, category, count = p['node'], p['path'], p['category'], p['count']
                checks.field(package, pp, 'numberOfPackages', 'R927LT',
                    'pending' if category is None else 'prohibited' if category == 'bulk' else 'required',
                    'Reikia galiojančios pakuotės rūšies ir žinynų 437COM, 495COM, 496COM.' if category is None else
                    'Birių prekių rūšims iš 495COM pakuočių kiekis nepildomas.' if category == 'bulk' else
                    'Šiai pakuotės rūšiai pakuočių kiekis privalomas.')
                checks.field(package, pp, 'shippingMarks', 'R927LT',
                    'pending' if category is None else 'required' if category == 'packed' else 'optional',
                    'Pirma reikia nustatyti pakuotės rūšį pagal galiojančius žinynus.' if category is None else
                    'Supakuotoms prekėms, nepriskirtoms 495COM ar 496COM, reikia pakuočių ženklų.' if category == 'packed' else
                    'Ši taisyklė birioms ir nesupakuotoms prekėms pakuočių ženklų nereikalauja.')
                if count == 0:
                    c = checks.condition(pp + '/typeOfPackages[1]', 'R1039LT', 'pending' if category is None else 'constraint',
                        'Kai pakuočių kiekis 0, negalima naudoti nesupakuotų prekių rūšių iš 496COM.')
                    if category == 'unpacked':
                        checks.issue(c, 'Nesupakuotų prekių (496COM) pakuočių kiekis negali būti 0.')
                    other_packages = [q for j, g in enumerate(goods) if j != item_index for q in g['packages']]
                    match = bool(p['marks']) and any(q['marks'] == p['marks'] and q['count'] is not None and
                        q['count'] > 0 and q['category'] == 'packed' for q in other_packages)
                    pending = not p['marks'] or (not match and any(
                        q['marks'] is None or (q['marks'] == p['marks'] and (q['count'] is None or q['category'] is None))
                        for q in other_packages)) or not lists_ready
                    c = checks.condition(pp + '/numberOfPackages[1]', 'R926LT', 'pending' if pending and not match else 'constraint',
                        'Kai kiekis 0, kitoje prekėje turi būti pakuotė su tais pačiais ženklais, teigiamu kiekiu ir rūšimi ne iš 495COM ar 496COM.' +
                        (' Atitikčiai nustatyti dar trūksta duomenų.' if pending and not match else ''))
                    if not match and not pending:
                        checks.issue(c, 'Kitoje prekėje nerasta bendros pakuotės su ženklais „' + p['marks'] + '“ ir teigiamu kiekiu (rūšis ne iš 495COM / 496COM).')
                if any(q['count'] == 0 for q in packages) and count != 0:
                    c = checks.field(package, pp, 'numberOfPackages', 'R1038LT', 'required',
                        'Šios prekės pakuočių grupėje jau yra kiekis 0; visų kitų jos pakuočių kiekiai taip pat turi būti 0.')
                    if count is not None:
                        checks.issue(c, 'Vienos prekės pakuočių įrašuose negalima maišyti nulinių ir teigiamų kiekių.')

            for tag, rule in [('PreviousDocument', 'R928LT'), ('SupportingDocument', 'R936LT')]:
                for dn, doc in enumerate(rows(node, tag), 1):
                    dp = gp + f'/{tag}[{dn}]'
                    quantity_used = bool(value(doc, 'quantity'))
                    checks.field(doc, dp, 'measurementUnitAndQualifier', rule,
                        'required' if quantity_used else 'prohibited',
                        'Dokumente nurodytam kiekiui reikia matavimo vieneto ir kvalifikatoriaus.' if quantity_used else
                        'Matavimo vienetas pildomas tik kartu su šio dokumento kiekiu.')
                    if tag == 'SupportingDocument':
                        amount_used = bool(value(doc, 'amount'))
                        checks.field(doc, dp, 'currency', 'R1223LT', 'required' if amount_used else 'prohibited',
                            'Dokumente nurodytai sumai reikia valiutos.' if amount_used else
                            'Valiuta pildoma tik kartu su šio dokumento suma.')

        if goods:
            complete = all(g['gross'] is not None and g['net'] is not None for g in goods)
            c = checks.condition(goods[0]['path'] + '/grossMass[1]', 'R910LT', 'constraint' if complete else 'pending',
                'Visų šios siuntos prekių bruto masių suma negali būti mažesnė už neto masių sumą.' +
                (' Palyginimui dar reikia tinkamų visų prekių svorių.' if not complete else ''))
            if complete:
                gross_sum = sum((g['gross'] for g in goods), Decimal(0))
                net_sum = sum((g['net'] for g in goods), Decimal(0))
                if gross_sum < net_sum:
                    checks.issue(c, f'Visų prekių bruto masių suma {gross_sum} kg mažesnė už neto masių sumą {net_sum} kg. Patikrinkite ir bendrai supakuotas prekes.')

    coverage = {'rules': list(PAGES), 'complete': False,
                'pending_fields': len({c['path'] for c in checks.conditions if c['status'] == 'pending'}),
                'unavailable_lists': missing_lists, 'on': day}
    return checks.issues, checks.conditions, coverage
