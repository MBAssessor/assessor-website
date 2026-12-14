"""Partial IE515 v3.10 conditions on the canonical draft; never mutate or block save.
Source: iMDAS-CLIENT-IS-EN v3.10, III. Explicit bindings cover catalog extraction
omissions too: continuation R726LT, group R967LT (p.125), R761LT (p.135),
R1029LT (p.499), item UCR R760LT (p.140), equipment R766LT-R769LT (p.139),
LocationOfGoods R770LT (p.135-136), departure group R771LT (p.138-139),
declared departure identification correspondence R774LT (p.138),
GoodsItem numbering R637LT (p.140), and declaration authorisation-holder
condition R641LT (p.125); its item-level applicability remains unconfirmed.
R645LT name/Address presence is bound only to root Exporter/Declarant (p.126-127).
The non-placeholder trader-EORI ELSE needs evidence beyond syntax and stays pending.
R654LT location identification is bound to Consignment.LocationOfGoods (p.136-138).
R655LT additionalIdentifier uses only unambiguous presence cases (p.136, 435);
one-source and blank/empty dependencies need official clarification and stay pending.
R720LT/R721LT use only eight explicit IE515 address bindings and dated lists (p.446).
R598LT/R599LT cover only the two bound GNSS raw formats (p.136-137, 428).
The unescaped endpoint separator in the source needs clarification and stays pending.
R597LT uses the exact native XSD pattern at three contact-email bindings (p.428).
Pattern conformity is separate from maxLength, mailbox validity and deliverability.
R1189LT requires exactly +370 and eight ASCII digits at three phone bindings (p.509).
"""
import re
from functools import lru_cache
from datetime import date
import sqlite3
from app.services.ex_goods_validation import dated_lists


def _available_dated_lists(ids, day):
    """A missing local reference is pending evidence, never a false ELSE."""
    try:
        return dated_lists(ids, day)
    except (OSError, sqlite3.Error):
        return {}, sorted(set(ids) | {'snapshot'})

PAGES = {'R724LT': [447], 'R725LT': [447], 'R726LT': [447],
         'R746LT': [454, 455], 'R754LT': [457], 'R755LT': [457, 458],
         'R967LT': [481, 482], 'R1029LT': [499], 'R761LT': [459, 460],
         'R759LT': [459], 'R760LT': [459], 'R766LT': [461], 'R767LT': [461],
         'R768LT': [461], 'R769LT': [461, 462], 'R770LT': [462],
         'R771LT': [462, 463], 'R774LT': [464], 'R637LT': [432], 'R641LT': [432],
         'R645LT': [432, 433], 'R654LT': [433, 434, 435], 'R655LT': [435],
         'R720LT': [446], 'R721LT': [446], 'R598LT': [428], 'R599LT': [428],
         'R597LT': [428], 'R1189LT': [509], 'R613LT': [430, 431], 'R762LT': [460], 'R763LT': [460], 'R902LT': [467], 'R903LT': [467], 'R1168LT': [508], 'R972LT': [483], 'R675LT': [441], 'R614LT': [431], 'R727LT': [448], 'R728LT': [448], 'R730LT': [448, 449], 'R723LT': [446, 447], 'R968LT': [482], 'R969LT': [482], 'R1034LT': [501], 'R1030LT': [500], 'R738LT': [451], 'R739LT': [452], 'R740LT': [452, 453], 'R743LT': [453], 'R737LT': [451], 'R736LT': [450, 451], 'R744LT': [454], 'R745LT': [454], 'R747LT': [455], 'R900LT': [466], 'R752LT': [456, 457], 'R753LT': [457], 'R1162LT': [507, 508], 'R686LT': [441, 442, 443]}
SIMPLIFIED = {'B', 'C', 'E', 'F'}
EMAIL_PATTERN = r'\P{Z}[^@]*@[^\.]+\..*\P{Z}'


def _r744_destination_binding(spec):
    """Pin R744 before deferring static419 membership to the selected list."""
    if spec.get('id') != 'ex-ie515-3.10':
        return False
    def field(path):
        n = spec['tree']
        for tag in path.split('/')[1:]:
            n = next(c for c in n['children'] if c['tag'] == tag)
        return n
    try:
        source = field('Declaration/declarationType')
        ship = field('Declaration/GoodsShipment')
        item = field('Declaration/GoodsShipment/GoodsItem')
        targets = [field(p) for p in ['Declaration/GoodsShipment/countryOfDestination',
                                      'Declaration/GoodsShipment/GoodsItem/countryOfDestination']]
        formula = ('IF Declaration.declarationType = "CO" THEN all declared values of: '
                   '- GoodsShipment.countryOfDestination - GoodsItem.countryOfDestination '
                   'can be only from code list 504COM ELSE all declared values of: '
                   '- GoodsShipment.countryOfDestination - GoodsItem.countryOfDestination '
                   'can be only from code list 503COM')
        return (formula in re.sub(r'\s+', ' ', spec.get('rules', {}).get('R744LT', ''))
                and source['min'] == source['max'] == 1 and source.get('source_page') == 124
                and source.get('codelist') == '426COM'
                and source.get('facets') == {'base': 'string', 'maxLength': '5'}
                and ship['min'] == ship['max'] == 1 and item['min'] == 1 and item['max'] == 999
                and all(t['min'] == 0 and t['max'] == 1 and t.get('codelist') == '419COM'
                        and t.get('facets') == {'base': 'string', 'length': '2'} for t in targets)
                and targets[0].get('source_page') == 129 and targets[1].get('source_page') == 140
                and 'R744LT' in targets[0].get('description', '')
                and 'R744LT' in targets[1].get('rules', []))
    except (KeyError, StopIteration, TypeError):
        return False


@lru_cache(maxsize=1)
def _email_pattern_schema():
    # Execute this one pinned facet natively. Unicode/XSD regex semantics are
    # not translated to Python regex or replaced with a stricter email policy.
    # Full-type maxLength is independent and already reported by inspect.
    from lxml import etree
    from threading import Lock
    xs = '{http://www.w3.org/2001/XMLSchema}'
    root = etree.Element(xs + 'schema', nsmap={'xs': xs[1:-1]})
    element = etree.SubElement(root, xs + 'element', name='email')
    simple = etree.SubElement(element, xs + 'simpleType')
    restriction = etree.SubElement(simple, xs + 'restriction', base='xs:string')
    etree.SubElement(restriction, xs + 'pattern', value=EMAIL_PATTERN)
    return etree.XMLSchema(root), Lock()


@lru_cache(maxsize=1)
def _payable_tax_amount_schema():
    """Native pinned DutiesAndTaxesPayableTaxAmountST, not tax calculation."""
    from lxml import etree
    from threading import Lock
    xs = '{http://www.w3.org/2001/XMLSchema}'
    root = etree.Element(xs + 'schema', nsmap={'xs': xs[1:-1]})
    element = etree.SubElement(root, xs + 'element', name='amount')
    simple = etree.SubElement(element, xs + 'simpleType')
    restriction = etree.SubElement(simple, xs + 'restriction', base='xs:decimal')
    for name, value in [('totalDigits', '16'), ('fractionDigits', '2'), ('minInclusive', '0')]:
        etree.SubElement(restriction, xs + name, value=value)
    return etree.XMLSchema(root), Lock()


@lru_cache(maxsize=1)
def _container_number_schema():
    """One pinned TransportEquipmentContainerIdentificationNumberST only."""
    from lxml import etree
    from threading import Lock
    xs = '{http://www.w3.org/2001/XMLSchema}'
    root = etree.Element(xs + 'schema', nsmap={'xs': xs[1:-1]})
    element = etree.SubElement(root, xs + 'element', name='number')
    simple = etree.SubElement(element, xs + 'simpleType')
    restriction = etree.SubElement(simple, xs + 'restriction', base='xs:string')
    etree.SubElement(restriction, xs + 'maxLength', value='17')
    etree.SubElement(restriction, xs + 'pattern', value='[!-~][ -~]{1,}[!-~]|[!-~]{1,2}')
    return etree.XMLSchema(root), Lock()


def _r969_role_rows():
    """Read only the existing official reference snapshot; no application DB."""
    from contextlib import closing
    from app.services.ex_goods_validation import SNAPSHOT
    try:
        with closing(sqlite3.connect(SNAPSHOT.as_uri() + '?mode=ro', uri=True)) as db:
            db.row_factory = sqlite3.Row
            return {'lists': [dict(r) for r in db.execute(
                "SELECT id,kind,count FROM lists WHERE id IN ('94LT','56')")],
                    'entries': [dict(r) for r in db.execute(
                "SELECT list_id,code,valid_from,valid_to,attributes FROM entries WHERE list_id IN ('94LT','56')")]}
    except (OSError, sqlite3.Error):
        return None


def _r969_presentation_role(reference, day, unavailable=()):
    """Bounded dated code1/code2 relationship, with explicit unknown outcomes."""
    import json
    if {'94LT', '56', 'snapshot'} & set(unavailable):
        return 'unavailable'
    data = _r969_role_rows()
    if data is None:
        return 'unavailable'
    try:
        metas = {r['id']: r for r in data['lists']}
        entries = data['entries']
        if (len(data['lists']) != 2 or metas['94LT']['kind'] != 'Correlation'
                or metas['56']['kind'] != 'SimpleItem'
                or any(metas[k]['count'] != sum(r['list_id'] == k for r in entries)
                       or metas[k]['count'] <= 0 for k in ('94LT', '56'))):
            return 'ambiguous'
        date.fromisoformat(day)
    except (KeyError, TypeError, ValueError):
        return 'ambiguous'

    def active(row):
        try:
            start, end = row['valid_from'], row['valid_to']
            for d in (start, end):
                if not isinstance(d, str) or d and (len(d) != 10 or date.fromisoformat(d).isoformat() != d):
                    return None
            if start and end and start > end:
                return None
            return (not start or start <= day) and (not end or end >= day)
        except (KeyError, ValueError):
            return None

    roles, role9_seen, role9_unknown = set(), False, False
    for row in entries:
        if row['list_id'] != '56':
            continue
        code, applies = row.get('code'), active(row)
        if code == '9PI':
            role9_seen = True
            role9_unknown |= applies is None
        if applies is True and isinstance(code, str) and code:
            roles.add(code)
    if '9PI' not in roles:
        return 'ambiguous' if role9_unknown else 'inapplicable' if role9_seen else 'missing_role'
    office_seen, current_other_roles, ambiguous, unknown_role = False, False, False, False
    for row in entries:
        if row['list_id'] != '94LT':
            continue
        try:
            attrs = json.loads(row['attributes'])
            first, second = attrs['code1'], attrs['code2']
            if not isinstance(first, str) or not first:
                ambiguous = True
                continue
            if first != reference:
                continue
            office_seen = True
            applies = active(row)
            if (not isinstance(second, str) or not second or applies is None
                    or attrs.get('validFrom', '') != row['valid_from']
                    or attrs.get('validTo', '') != row['valid_to']):
                ambiguous = True
                continue
            if not applies:
                continue
            if second == '9PI':
                return 'present'
            if second not in roles:
                unknown_role = True
            else:
                current_other_roles = True
        except (KeyError, TypeError, ValueError):
            ambiguous = True
    if ambiguous:
        return 'ambiguous'
    if unknown_role:
        return 'inapplicable'
    if current_other_roles:
        return 'absent'
    return 'inapplicable' if office_seen else 'missing_correlation'



def _r1030_export_office_rows():
    """Read only the existing 520COM snapshot, never an application DB."""
    from contextlib import closing
    from app.services.ex_goods_validation import SNAPSHOT
    try:
        with closing(sqlite3.connect(SNAPSHOT.as_uri() + '?mode=ro', uri=True)) as db:
            db.row_factory = sqlite3.Row
            return {'lists': [dict(r) for r in db.execute(
                "SELECT id,kind,count FROM lists WHERE id='520COM'")],
                    'entries': [dict(r) for r in db.execute(
                "SELECT code,valid_from,valid_to FROM entries WHERE list_id='520COM'")]}
    except (OSError, sqlite3.Error):
        return None


def _r1030_foreign_office(reference, day, unavailable=()):
    """A known active witness or absence in a coherent dated 520COM list."""
    if {'520COM', 'snapshot'} & set(unavailable):
        return 'unavailable'
    data = _r1030_export_office_rows()
    if data is None:
        return 'unavailable'
    try:
        date.fromisoformat(day)
        if len(day) != 10 or date.fromisoformat(day).isoformat() != day:
            return 'ambiguous'
        if (len(data['lists']) != 1 or data['lists'][0]['id'] != '520COM'
                or data['lists'][0]['kind'] != 'SimpleItem'
                or data['lists'][0]['count'] != len(data['entries'])
                or not data['entries']):
            return 'ambiguous'
        seen, current, ambiguous = False, False, False
        for row in data['entries']:
            code, start, end = row['code'], row['valid_from'], row['valid_to']
            if not isinstance(code, str) or len(code) != 8:
                ambiguous = True
                continue
            applies = None
            try:
                if any(not isinstance(d, str) or d and (len(d) != 10 or date.fromisoformat(d).isoformat() != d) for d in (start, end)) or start and end and start > end:
                    ambiguous = True
                else:
                    applies = (not start or start <= day) and (not end or end >= day)
            except (TypeError, ValueError):
                ambiguous = True
            if code == reference:
                seen = True
                if applies is True:
                    return 'present'
            current |= applies is True
        if ambiguous:
            return 'ambiguous'
        if seen or not current:
            return 'inapplicable'
        return 'absent'
    except (KeyError, TypeError, ValueError):
        return 'ambiguous'


def validate_conditions(spec, tree, existing_issues=(), unavailable_lists=()):
    if spec['id'] != 'ex-ie515-3.10':
        return [], [], {'rules': [], 'complete': False, 'pending_fields': 0}
    issues, conditions = [], []
    invalid = {i['path'] for i in existing_issues}
    schemas = {}

    def index_schema(node, path):
        schemas[path] = node
        for c in node['children']:
            index_schema(c, path + '/' + c['tag'])

    index_schema(spec['tree'], 'Declaration')

    def schema(path):
        return schemas[re.sub(r'\[\d+\]', '', path)]

    def rows(node, tag):
        return [c for c in node.get('children', []) if c['tag'] == tag]

    def child(node, tag):
        return next(iter(rows(node, tag)), {})

    def value(node, tag):
        return child(node, tag).get('text', '').strip()

    def known(node, tag, parent):
        # A missing/invalid dependency must not choose a misleading rule branch.
        path = parent + '/' + tag + '[1]'
        code = schema(path).get('codelist')
        if path in invalid or parent + '/' + tag in invalid:
            return None
        if code and (code in unavailable_lists or 'snapshot' in unavailable_lists):
            return None
        return value(node, tag) or None

    def condition(path, rule, status, reason):
        s = schema(path)
        item = {'path': path, 'label': s['label'], 'de': s.get('de'),
                'rules': [rule], 'status': status, 'reason': reason,
                'source_pages': PAGES[rule]}
        conditions.append(item)
        return item

    def issue(item, message):
        issues.append({k: item[k] for k in ('path', 'label', 'de', 'rules', 'source_pages')}
                      | {'message': message, 'kind': 'conditional'})

    def field(node, parent, tag, rule, status, reason):
        item = condition(parent + '/' + tag + '[1]', rule, status, reason)
        used = bool(value(node, tag))
        if status == 'required' and not used:
            issue(item, 'Privaloma užpildyti. ' + reason)
        elif status == 'prohibited' and used:
            issue(item, 'Šio lauko pildyti negalima. ' + reason)
        return item

    def ucr(node, parent):
        """Dependency only: original xs:string UCR, without trim/case folding.

        Empty optional draft inputs are unused, never equal reference values.
        The exact pinned facet is checked here; no general XSD regex translator
        or separate R939 format executor is introduced.
        """
        entries = rows(node, 'referenceNumberUCR')
        if not entries:
            return 'unused', ''
        if len(entries) != 1:
            return 'unknown', None
        raw = entries[0].get('text', '')
        if not raw.strip():
            return 'unused', ''
        path = parent + '/referenceNumberUCR[1]'
        facets = schema(path).get('facets', {})
        if (path in invalid or parent + '/referenceNumberUCR' in invalid
                or facets.get('maxLength') != '35'
                or facets.get('pattern') != ['[!-~][ -~]{1,33}[!-~]|[!-~]{1,2}']
                or re.fullmatch(r'[!-~][ -~]{1,33}[!-~]|[!-~]{1,2}', raw) is None):
            return 'unknown', None
        return 'valid', raw

    def seal_number(node, parent):
        """Known nonnegative xs:integer value; never coerce missing/invalid to 0."""
        entries = rows(node, 'numberOfSeals')
        path = parent + '/numberOfSeals[1]'
        if len(entries) != 1 or path in invalid or parent + '/numberOfSeals' in invalid:
            return None
        raw = entries[0].get('text', '').strip(' \t\r\n')
        if re.fullmatch(r'[+-]?[0-9]+', raw) is None:
            return None
        digits = raw.lstrip('+-').lstrip('0') or '0'
        facets = schema(path).get('facets', {})
        if (facets.get('base') != 'integer' or facets.get('totalDigits') != '4'
                or facets.get('minInclusive') != '0' or len(digits) > 4):
            return None
        number = int(('-' if raw.startswith('-') else '') + digits)
        return number if number >= 0 else None

    def goods_number(node, parent):
        """Pinned GoodsItemNumberST value only; missing/invalid is unknown."""
        entries = rows(node, 'goodsItemNumber')
        path = parent + '/goodsItemNumber[1]'
        if len(entries) != 1 or path in invalid or parent + '/goodsItemNumber' in invalid:
            return None
        raw = entries[0].get('text', '').strip(' \t\r\n')
        facets = schema(path).get('facets', {})
        if (facets.get('base') != 'integer' or facets.get('totalDigits') != '5'
                or re.fullmatch(r'[+-]?[0-9]+', raw) is None):
            return None
        digits = raw.lstrip('+-').lstrip('0') or '0'
        if len(digits) > 5:
            return None
        return int(('-' if raw.startswith('-') else '') + digits)

    def departure_code(node, parent, tag):
        """Raw-singleton code after existing dated classifier diagnostics."""
        entries = rows(node, tag)
        code = known(node, tag, parent)
        return code if len(entries) == 1 and code is not None and entries[0].get('text', '') == code else None

    def departure_status(mode_absent, mode, declaration_type, item_procedures):
        """Ordered three-valued R771; unspecified inner ELSE stays pending."""
        if mode_absent:
            return 'prohibited', 'Transporto rūšis šalies viduje nedeklaruota; išvykimo transporto grupės naudoti negalima.'
        def exists(values):
            if any(p in values for p in item_procedures if p is not None):
                return True
            return None if not item_procedures or any(p is None for p in item_procedures) else False
        def branch(kind, values):
            same = None if declaration_type is None else declaration_type == kind
            match = exists(values)
            return False if same is False or match is False else True if same is True and match is True else None
        for kind, values, position in [('EX', {'21', '22'}, 1), ('EX', {'10', '11', '23', '31'}, 2), ('CO', {'76', '77'}, 3)]:
            selected = branch(kind, values)
            if selected is None:
                return 'pending', 'Aukštesnės R771 šakos sąlyga nepatvirtinta; žemesnė šaka nepasirenkama.'
            if selected is False:
                continue
            if mode is None:
                return 'pending', 'Pasirinktos šakos išvadai reikia galiojančios transporto rūšies; netinkama reikšmė nėra nedeklaruotas laukas.'
            special = mode in {'5', '7'}
            if position == 1:
                return ('prohibited', 'EX ir bent viena procedūra21/22, transporto rūšis5/7; išvykimo transporto grupės naudoti negalima.') if special else ('pending', 'EX21/22 šakos vidinis ELSE neaprašytas; žemesnė EX10/11/23/31 šaka ir bendras ELSE netaikomi.')
            if position == 2:
                return ('required', 'EX ir bent viena procedūra10/11/23/31, transporto rūšis nėra5/7; reikia išvykimo transporto grupės.') if not special else ('pending', 'EX10/11/23/31 šakos vidinis ELSE neaprašytas; bendras ELSE netaikomas.')
            return ('prohibited', 'CO ir bent viena procedūra76/77, transporto rūšis5/7; išvykimo transporto grupės naudoti negalima.') if special else ('required', 'CO ir bent viena procedūra76/77, transporto rūšis nėra5/7; reikia išvykimo transporto grupės.')
        return 'prohibited', 'Visos aukštesnės R771 šakos patvirtintai netinka; bendras ELSE draudžia išvykimo transporto grupę.'

    def authorisation_holders(node, parent):
        # R641 is explicitly bound at declaration level on p.125. The item
        # table p.146 does not bind it; the generic group name is insufficient
        # to infer inheritance. Keep item applicability pending, not required.
        for index, authorisation in enumerate(rows(node, 'Authorisation'), 1):
            ap = parent + f'/Authorisation[{index}]'
            if '/GoodsItem[' in parent:
                field(authorisation, ap, 'holderOfAuthorisation', 'R641LT', 'pending',
                      'Oficialus R641 taikymo ryšys prekės lygio leidimui nepatvirtintas; privalomumas nenustatomas pagal bendrą grupės pavadinimą ar tipo kodą.')
                continue
            kind = departure_code(authorisation, ap, 'type')
            holders = rows(authorisation, 'holderOfAuthorisation')
            status = ('pending' if kind is None else 'optional' if kind not in {'C626', 'C627'}
                      else 'pending' if len(holders) > 1 else 'required')
            reason = ('Privalomumui reikia galiojančio šio lygio leidimo tipo; trūkstamas ar netinkamas tipas nėra patvirtintas kodas.' if kind is None else
                      'Šiam žinomam leidimo tipui R641 nereikalauja turėtojo; tai nėra draudimas jį pateikti.' if kind not in {'C626', 'C627'} else
                      'C626/C627 reikalauja turėtojo, tačiau dubliuotas jo laukas neleidžia patvirtinti tinkamos pateikimo būsenos.' if len(holders) > 1 else
                      'C626/C627 leidimui privaloma nurodyti turėtoją; jo turinys, identifikatoriaus tinkamumas ir MPR patvirtinimas tikrinami atskirai.')
            field(authorisation, ap, 'holderOfAuthorisation', 'R641LT', status, reason)
        for tag in ('GoodsShipment', 'GoodsItem'):
            for index, child_node in enumerate(rows(node, tag), 1):
                authorisation_holders(child_node, parent + f'/{tag}[{index}]')

    def party_names_and_addresses(node, parent):
        # Explicit IE515 bindings on p.126-127, including Address group rows
        # omitted from the catalog's rules. Do not infer same-name inheritance.
        for tag in ('Exporter', 'Declarant'):
            parties = rows(node, tag)
            for index, party in enumerate(parties, 1):
                pp = parent + f'/{tag}[{index}]'
                identifiers = rows(party, 'identificationNumber')
                ip = pp + '/identificationNumber[1]'
                facets = schema(ip).get('facets', {})
                raw = identifiers[0].get('text', '') if len(identifiers) == 1 else ''
                syntactic = (len(parties) == 1 and len(identifiers) == 1
                             and schema(ip).get('min') == 1 and schema(ip).get('max') == 1
                             and ip not in invalid and pp + '/identificationNumber' not in invalid
                             and facets.get('maxLength') == '17'
                             and facets.get('pattern') == ['[A-Z]{2}[!-~]{1,15}']
                             and re.fullmatch(r'[A-Z]{2}[!-~]{1,15}', raw) is not None)
                special = syntactic and raw == 'LT999999999999999'
                reason = ('Tikslus LT999999999999999 reikalauja vardo ir Address grupės; '
                          'jų turinys ir identifikatoriaus leidžiamumas pagal kitas taisykles tikrinami atskirai.' if special else
                          'Identifikatoriaus pateikimas ar formatas nepatvirtintas; trūkstama, netinkama arba dubliuota reikšmė nėra prekybininko EORI ir ELSE nepasirenkamas.' if not syntactic else
                          'Identifikatorius skiriasi nuo LT999999999999999 ir atitinka tik sintaksę. '
                          'R645 paaiškinimo ELSE draudimas siejamas su prekybininko EORI; EORI statusas / MPR registracija nepatvirtinti, todėl vien sintaksė draudimo neįrodo.')
                names = rows(party, 'name')
                name_status = 'required' if special and len(names) <= 1 else 'pending'
                field(party, pp, 'name', 'R645LT', name_status,
                      'Dubliuotas vardas nepatvirtina tinkamos pateikimo būsenos.' if special and len(names) > 1 else reason)
                addresses = rows(party, 'Address')
                address_status = 'required' if special and len(addresses) <= 1 else 'pending'
                address = condition(pp + '/Address[1]', 'R645LT', address_status,
                                    'Dubliuota Address grupė nepatvirtina tinkamos pateikimo būsenos.' if special and len(addresses) > 1 else reason)
                if address_status == 'required' and not addresses:
                    issue(address, 'Privaloma pateikti Address grupę. ' + reason)


    def consignor_consignee_details():
        # Four explicit name AND Address bindings p134-135/146-147.
        # R613 p430-431 says provided identificationNumber, not EORI status.
        # R636's MPR/EORI/TCUIN validity is a separate external check.
        bound = {'Declaration/GoodsShipment/Consignment/Consignor',
                 'Declaration/GoodsShipment/Consignment/Consignee',
                 'Declaration/GoodsShipment/GoodsItem/Consignor',
                 'Declaration/GoodsShipment/GoodsItem/Consignee'}
        criterion = ('IF identificationNumber is provided THEN\nname and Address cannot be used\nELSE\n'
                     'name and Address are required\nWhen identification number of the trader is provided then name and address cannot be used (they are\n'
                     'known to the system).\nWhen identification number of the trader is not provided then name and address are required.')

        def visit(node, parent, ambiguous=False):
            canonical = re.sub(r'\[\d+\]', '', parent)
            if canonical in bound:
                ids = rows(node, 'identificationNumber')
                ip = parent + '/identificationNumber[1]'
                definition = schema(ip); facets = definition.get('facets', {})
                pinned = (schema(parent).get('min') == 0 and schema(parent).get('max') == 1
                          and all(schema(parent+'/'+tag+'[1]').get('min') == 0
                                  and schema(parent+'/'+tag+'[1]').get('max') == 1 for tag in ('name','identificationNumber','Address'))
                          and facets.get('base') == 'string' and facets.get('maxLength') == '17'
                          and facets.get('pattern') == ['[A-Z]{2}[!-~]{1,15}']
                          and 'R590LT' in definition.get('rules', [])
                          and 'R613LT' in schema(parent+'/name[1]').get('rules', [])
                          and spec.get('rules', {}).get('R613LT') == criterion)
                raw = ids[0].get('text','') if len(ids) == 1 else ''
                missing = not ids
                provided = (len(ids) == 1 and re.fullmatch(r'[A-Z]{2}[!-~]{1,15}',raw) is not None
                            and ip not in invalid and parent+'/identificationNumber' not in invalid)
                status = 'pending' if ambiguous or not pinned or not (missing or provided) else ('required' if missing else 'prohibited')
                reason = ('Identifikavimo numeris nepateiktas: reikia name ir Address. R636 EORI/TCUIN/MPR patikra atskira.' if status == 'required' else
                          'Pateiktas vienas sintaksiškai tinkamas identifikavimo numeris: name ir Address negali būti naudojami. Tai ne EORI, TCUIN ar MPR statuso patvirtinimas.' if status == 'prohibited' else
                          'R613 šakai reikia nedviprasmio pateikimo ir originalaus ryšio; tuščias, netinkamas ar dubliuotas numeris nėra patvirtintas pateikimas ar nepateikimas.')
                for tag in ('name','Address'):
                    entries = rows(node,tag)
                    for i in range(1,len(entries)+1) if entries else [1]:
                        path = parent+f'/{tag}[{i}]';target_status = status
                        if len(entries)>1:target_status='pending'
                        if tag=='Address' and len(entries)==1:
                            # Empty canonical optional group is not proof that
                            # an XML Address element is used. Do not infer policy.
                            def used(n):return bool(n.get('text','').strip()) or any(used(c) for c in n.get('children',[]))
                            if not used(entries[0]):target_status='pending'
                        c=condition(path,'R613LT',target_status,reason if target_status==status else
                                    'Dubliuotas arba tuščias canonical Address neužtikrina vienareikšmės naudojimo būsenos; turinys ir grupės buvimas vertinami atskirai.')
                        if target_status=='required' and (not entries or tag=='name' and not entries[0].get('text','').strip()):issue(c,'Privaloma pateikti name arba Address pagal R613LT. '+reason)
                        elif target_status=='prohibited' and entries and (tag=='Address' or entries[0].get('text','').strip()):issue(c,'Pateikus identifikavimo numerį šio name arba Address naudoti negalima. '+reason)
            for tag in ('GoodsShipment','Consignment','GoodsItem','Consignor','Consignee'):
                entries=rows(node,tag)
                for i,entry in enumerate(entries,1):
                    path=parent+f'/{tag}[{i}]'
                    if re.sub(r'\[\d+\]','',path) not in schemas:continue
                    visit(entry,path,ambiguous or schema(path).get('max')==1 and len(entries)>1)
        visit(tree,'Declaration')

    consignor_consignee_details()


    def consignor_levels():
        # Explicit p134/146 groups, full R762/R763 p460, not adjacent R764.
        # Never transfer/merge parties or define a Consignor equality policy.
        criterion = ('IF Consignment.Consignor is declared THEN\nGoodsItem.Consignor cannot be used\n'
                     'Consignor cannot be declared in parallel on consignment and goods item level (because declaration on\n'
                     'consignment level applies all goods items).')

        def filled(n):
            return bool(n.get('text','').strip()) or any(filled(c) for c in n.get('children',[]))

        def ambiguous_shape(n):
            tags=[c['tag'] for c in n.get('children',[])]
            if len(tags)!=len(set(tags)):return True
            if n['tag'] in ('Consignor','Address'):
                permitted={'name','identificationNumber','Address'} if n['tag']=='Consignor' else {'streetAndNumber','postcode','city','country'}
                if n.get('text','').strip() or any(tag not in permitted for tag in tags):return True
            elif n.get('children'):return True
            return any(ambiguous_shape(c) for c in n.get('children',[]))

        def presence(n):
            parties=rows(n,'Consignor')
            if not parties:return 'absent'
            if len(parties)!=1 or ambiguous_shape(parties[0]) or not filled(parties[0]):return 'unknown'
            return 'declared'

        shipments=rows(tree,'GoodsShipment')
        for si,shipment in enumerate(shipments,1):
            sp=f'Declaration/GoodsShipment[{si}]';consignments=rows(shipment,'Consignment')
            pinned = (spec.get('rules',{}).get('R762LT') == criterion
                      and schema(sp).get('min')==1 and schema(sp).get('max')==1
                      and schema(sp+'/Consignment[1]').get('min')==1 and schema(sp+'/Consignment[1]').get('max')==1
                      and schema(sp+'/GoodsItem[1]').get('min')==1 and schema(sp+'/GoodsItem[1]').get('max')==999
                      and all(schema(sp+suffix).get('min')==0 and schema(sp+suffix).get('max')==1
                              for suffix in ['/Consignment[1]/Consignor[1]','/GoodsItem[1]/Consignor[1]'])
                      and 'R762LT' in schema(sp+'/GoodsItem[1]/Consignor[1]').get('rules',[]))
            source=presence(consignments[0]) if len(shipments)==1 and len(consignments)==1 and pinned else 'unknown'
            for gi,item in enumerate(rows(shipment,'GoodsItem'),1):
                gp=sp+f'/GoodsItem[{gi}]';entries=rows(item,'Consignor');target=presence(item)
                for i in range(1,len(entries)+1) if entries else [1]:
                    path=gp+f'/Consignor[{i}]'
                    status=('pending' if source=='unknown' or len(entries)>1 or source=='declared' and target=='unknown' else
                            'prohibited' if source=='declared' else 'optional')
                    reason=('Kai Consignment Consignor deklaruotas, GoodsItem Consignor negali būti naudojamas; turinio ir EORI/MPR patikros atskiros.' if status=='prohibited' else
                            'Siuntos Consignor grupės nėra: R762 netaiko lygių draudimo ir nereikalauja prekės Consignor; tai ne viso dokumento leistinumo išvada.' if status=='optional' else
                            'R762 išvadai reikia nedviprasmės siuntos grupės būsenos ir originalaus ryšio; tuščia canonical grupė ar dubliuotas max1 protėvis nėra deklaravimo true/false.')
                    c=condition(path,'R762LT',status,reason)
                    if status=='prohibited' and target=='declared':issue(c,'Consignor negali būti deklaruotas abiejuose lygiuose. '+reason)
                    condition(path,'R763LT','pending',
                              'Originalo p.460 nenurodo Consignor grupių lygybės laukų / palyginimo semantikos ar vienos prekės ribos. '
                              'ID, name/Address, trūkstami/tušti laukai ir EORI/MPR būsena neleidžia sukurti numanomos lygybės; R763 palyginimas nevykdytas.')

    consignor_levels()

    def transport_charges_levels():
        # Direct IE515 p135/148 bindings; full R902/R903 p467.
        # Catalog group rules are omitted; preserve the catalog, bind explicitly.
        # No adjacent R901/R904 TP branches, moving, merging or normalisation.
        def shape(entries):
            if not entries:
                return 'absent'
            if len(entries) != 1:
                return 'unknown'
            n = entries[0]
            fields = n.get('children', [])
            if (n.get('text', '') or len(fields) != 1
                    or fields[0]['tag'] != 'methodOfPayment'
                    or fields[0].get('children')
                    or not fields[0].get('text', '').strip()):
                return 'unknown'
            return 'declared'

        def pinned_group(path, page):
            s = schema(path)
            cs = s.get('children', [])
            return (s.get('min') == 0 and s.get('max') == 1
                    and len(cs) == 1 and cs[0]['tag'] == 'methodOfPayment'
                    and cs[0].get('min') == 1 and cs[0].get('max') == 1
                    and cs[0].get('source_page') == page
                    and cs[0].get('codelist') == '463COM'
                    and cs[0].get('facets') == {'base': 'string', 'length': '1'})

        codes, missing = _available_dated_lists({'17CMP', '463COM'}, date.today().isoformat())
        blocked = set(unavailable_lists) | set(missing)
        ds = schema('Declaration/additionalDeclarationType[1]')
        types = rows(tree, 'additionalDeclarationType')
        raw_type = types[0].get('text', '') if len(types) == 1 else ''
        type_known = (ds.get('min') == 1 and ds.get('max') == 1
                      and ds.get('source_page') == 124 and ds.get('codelist') == '17CMP'
                      and ds.get('facets') == {'base': 'string', 'length': '1'}
                      and len(types) == 1 and not types[0].get('children')
                      and len(raw_type) == 1 and raw_type in codes.get('17CMP', set())
                      and not {'17CMP', 'snapshot'} & blocked
                      and not {'Declaration/additionalDeclarationType',
                               'Declaration/additionalDeclarationType[1]'} & invalid)
        shipments = rows(tree, 'GoodsShipment')
        for si, shipment in enumerate(shipments, 1):
            sp = f'Declaration/GoodsShipment[{si}]'
            consignments = rows(shipment, 'Consignment')
            items = rows(shipment, 'GoodsItem')
            binding = (schema(sp).get('min') == 1 and schema(sp).get('max') == 1
                       and schema(sp + '/Consignment[1]').get('min') == 1
                       and schema(sp + '/Consignment[1]').get('max') == 1
                       and schema(sp + '/GoodsItem[1]').get('min') == 1
                       and schema(sp + '/GoodsItem[1]').get('max') == 999
                       and pinned_group(sp + '/Consignment[1]/TransportCharges[1]', 135)
                       and pinned_group(sp + '/GoodsItem[1]/TransportCharges[1]', 148))
            source = (shape(rows(consignments[0], 'TransportCharges'))
                      if len(shipments) == 1 and len(consignments) == 1 and binding else 'unknown')

            def report(parent_node, parent_path, item_level):
                entries = rows(parent_node, 'TransportCharges')
                target = shape(entries)
                for i in range(1, len(entries) + 1) if entries else [1]:
                    path = parent_path + f'/TransportCharges[{i}]'
                    if not binding or len(shipments) != 1 or not type_known or len(entries) > 1:
                        status = 'pending'
                    elif raw_type in SIMPLIFIED:
                        status = 'pending' if target == 'unknown' else 'prohibited'
                    elif not item_level:
                        status = 'pending' if target == 'unknown' else 'optional'
                    elif source == 'unknown' or source == 'declared' and target == 'unknown':
                        status = 'pending'
                    else:
                        status = 'prohibited' if source == 'declared' else 'optional'
                    reason = (
                        'Patvirtintas B/C/E/F tipas draudžia TransportCharges abiejuose lygiuose; turinio tinkamumas tikrinamas atskirai.'
                        if status == 'prohibited' and raw_type in SIMPLIFIED else
                        'Naudojant siuntos TransportCharges, jos negalima pateikti jokioje prekėje; turinio tinkamumas atskiras.'
                        if status == 'prohibited' else
                        'Ši R902 šaka šios grupės nereikalauja ir nedraudžia; tai nėra viso dokumento leidžiamumo išvada.'
                        if status == 'optional' else
                        'R902 reikia vieno patvirtinto 17CMP tipo ir originalių lygių ryšio; tuščia, dubliuota ar neapibrėžta grupė nėra used true/false.')
                    c = condition(path, 'R902LT', status, reason)
                    if status == 'prohibited' and target == 'declared':
                        issue(c, 'Šios TransportCharges grupės naudoti negalima. ' + reason)
                return entries

            for ci, consignment in enumerate(consignments, 1):
                # Required max1 parent duplicates cannot select a branch.
                if len(consignments) == 1:
                    report(consignment, sp + f'/Consignment[{ci}]', False)
                else:
                    entries = rows(consignment, 'TransportCharges')
                    for i in range(1, len(entries) + 1) if entries else [1]:
                        condition(sp + f'/Consignment[{ci}]/TransportCharges[{i}]', 'R902LT', 'pending',
                                  'Dubliuotas Consignment protėvis nepatvirtina grupės naudojimo.')

            # R903 compares complete groups only. The original group has one
            # required singleton leaf: methodOfPayment (463COM, raw length1).
            # No choice of party identity fields or normalised equality exists.
            values = []
            for gi, item in enumerate(items, 1):
                entries = rows(item, 'TransportCharges')
                path = sp + f'/GoodsItem[{gi}]/TransportCharges[1]'
                raw = entries[0]['children'][0].get('text', '') if shape(entries) == 'declared' else None
                valid_value = (raw is not None and len(raw) == 1
                               and raw in codes.get('463COM', set())
                               and not {'463COM', 'snapshot'} & blocked
                               and path + '/methodOfPayment[1]' not in invalid
                               and path + '/methodOfPayment' not in invalid)
                values.append(raw if valid_value else None)
            comparable = (binding and len(shipments) == 1 and 2 <= len(items) <= 999
                          and all(v is not None for v in values))
            same = comparable and len(set(values)) == 1
            for gi, item in enumerate(items, 1):
                gp = sp + f'/GoodsItem[{gi}]'
                entries = report(item, gp, True)
                for i in range(1, len(entries) + 1) if entries else [1]:
                    path = gp + f'/TransportCharges[{i}]'
                    c = condition(path, 'R903LT', 'constraint' if comparable else 'pending',
                                  'Bent dviejų prekių pilnų grupių vieninteliai privalomi 463COM kodai lyginami nepakeisti; visose prekėse jie negali sutapti.'
                                  if comparable else
                                  'R903 lyginamos tik bent dvi pilnos originalios vieno lauko grupės su patvirtintais kodais; vienos prekės, nepateiktų, tuščių ar netinkamų grupių semantika pending.')
                    if same:
                        issue(c, 'Visų prekių TransportCharges reikšmės sutampa; originalas numato siuntos lygį. Automatinis perkėlimas neatliekamas.')

    transport_charges_levels()

    def c512_additional_type():
        """R723 converse: root C512 restricts the original additional type.

        U is named by the rule but absent from the current dated17CMP; pending.
        R727 presence and MLS validity/rights are separate.
        """
        ap = 'Declaration/Authorisation[1]'
        target = 'Declaration/additionalDeclarationType[1]'
        gs, ats, ts = (schema(p) for p in (ap, ap + '/type[1]', target))
        binding = (gs.get('min') == 0 and gs.get('max') == 9
                   and ats.get('min') == ats.get('max') == 1
                   and ats.get('source_page') == 125 and ats.get('codelist') == '412COM'
                   and ats.get('facets') == {'base': 'string', 'maxLength': '4'}
                   and ts.get('min') == ts.get('max') == 1
                   and ts.get('source_page') == 124 and ts.get('codelist') == '17CMP'
                   and ts.get('facets') == {'base': 'string', 'length': '1'}
                   and 'R723LT' in ts.get('rules', []))
        codes, missing = _available_dated_lists({'17CMP', '412COM'}, date.today().isoformat())
        unavailable = set(missing) | set(unavailable_lists)
        docs = rows(tree, 'Authorisation')
        witness, unknown = False, not binding or len(docs) > 9
        for i, doc in enumerate(docs, 1):
            p = 'Declaration/Authorisation[' + str(i) + ']/type[1]'
            types = rows(doc, 'type')
            value = types[0].get('text', '') if len(types) == 1 else None
            valid_type = (not ({'412COM', 'snapshot'} & unavailable)
                          and not doc.get('text', '')
                          and set(c['tag'] for c in doc.get('children', [])) <=
                          {'sequenceNumber', 'type', 'referenceNumber', 'holderOfAuthorisation'}
                          and len(types) == 1 and not types[0].get('children')
                          and p not in invalid and p.rsplit('[', 1)[0] not in invalid
                          and value in codes.get('412COM', set()) and len(value) <= 4)
            witness = witness or valid_type and value == 'C512'
            unknown = unknown or not valid_type
        trigger = ('unknown' if not binding or len(docs) > 9 else 'active' if witness else
                   'unknown' if unknown else 'inactive')
        entries = rows(tree, 'additionalDeclarationType')
        for i, entry in enumerate(entries or [{}], 1):
            path = 'Declaration/additionalDeclarationType[' + str(i) + ']'
            raw = entry.get('text', '')
            known_type = (len(entries) == 1 and not entry.get('children')
                          and not ({'17CMP', 'snapshot'} & unavailable)
                          and path not in invalid and 'Declaration/additionalDeclarationType' not in invalid
                          and len(raw) == 1 and raw in codes.get('17CMP', set()))
            status = ('optional' if trigger == 'inactive' else
                      'constraint' if trigger == 'active' and known_type else 'pending')
            item = condition(path, 'R723LT', status,
                             'Kai deklaracijoje yra originalus leidimo type=C512, papildomas deklaracijos tipas turi būti C/F/Y/U. Tikrinamas tik vietinis ryšys; R727, MLS galiojimas ir teisės vertinami atskirai.' if status == 'constraint' else
                             'R723LT neaktyvus, nes žinomo deklaracijos C512 tipo nėra. Privalomumas, kodynas ir R727 išlieka atskiros patikros.' if status == 'optional' else
                             'R723LT reikia aiškaus C512 trigerio ir vienintelio galiojančio originalaus papildomo tipo. U įvardytas originale, bet turimame17CMP jo nėra; trūkstami, tušti, netinkami ar dubliuoti duomenys ir kodyno neatitiktis lieka pending.')
            if status == 'constraint' and raw not in {'C', 'F', 'Y', 'U'}:
                issue(item, 'C512 leidimui R723LT leidžia tik papildomą deklaracijos tipą C/F/Y/U.')

    def c513_presentation():
        """R730 converse: a known root C513 requires a non-LT reference.

        Missing/invalid target dependencies stay pending with existing structure
        diagnostics. R728, MLS validity, holder rights and office roles separate.
        """
        ap = 'Declaration/Authorisation[1]'
        op = 'Declaration/CustomsOfficeOfPresentation[1]'
        gs, ats, os, ref = (schema(p) for p in
                            (ap, ap + '/type[1]', op, op + '/referenceNumber[1]'))
        binding = (gs.get('min') == 0 and gs.get('max') == 9
                   and ats.get('min') == ats.get('max') == 1
                   and ats.get('source_page') == 125 and ats.get('codelist') == '412COM'
                   and ats.get('facets') == {'base': 'string', 'maxLength': '4'}
                   and os.get('min') == os.get('max') == 1
                   and ref.get('min') == ref.get('max') == 1
                   and ref.get('source_page') == 129 and ref.get('codelist') == 'COL'
                   and ref.get('facets') == {'base': 'string', 'length': '8'}
                   and 'R730LT' in ref.get('rules', []))
        codes, missing = _available_dated_lists({'COL', '412COM'}, date.today().isoformat())
        unavailable = set(missing) | set(unavailable_lists)
        docs = rows(tree, 'Authorisation')
        witness, unknown = False, not binding or len(docs) > 9
        for i, doc in enumerate(docs, 1):
            p = 'Declaration/Authorisation[' + str(i) + ']/type[1]'
            types = rows(doc, 'type')
            value = types[0].get('text', '') if len(types) == 1 else None
            valid_type = (not ({'412COM', 'snapshot'} & unavailable)
                          and not doc.get('text', '')
                          and set(c['tag'] for c in doc.get('children', [])) <=
                          {'sequenceNumber', 'type', 'referenceNumber', 'holderOfAuthorisation'}
                          and len(types) == 1 and not types[0].get('children')
                          and p not in invalid and p.rsplit('[', 1)[0] not in invalid
                          and value in codes.get('412COM', set()) and len(value) <= 4)
            witness = witness or valid_type and value == 'C513'
            unknown = unknown or not valid_type
        trigger = ('unknown' if not binding or len(docs) > 9 else 'active' if witness else
                   'unknown' if unknown else 'inactive')
        offices = rows(tree, 'CustomsOfficeOfPresentation')
        for oi, office in enumerate(offices or [{}], 1):
            parent = 'Declaration/CustomsOfficeOfPresentation[' + str(oi) + ']'
            refs = rows(office, 'referenceNumber')
            shape = (len(offices) == 1 and not office.get('text', '')
                     and set(c['tag'] for c in office.get('children', [])) <= {'referenceNumber'}
                     and len(refs) == 1)
            for ri, entry in enumerate(refs or [{}], 1):
                path = parent + '/referenceNumber[' + str(ri) + ']'
                raw = entry.get('text', '')
                known_ref = (shape and not entry.get('children')
                             and not ({'COL', 'snapshot'} & unavailable)
                             and path not in invalid and parent + '/referenceNumber' not in invalid
                             and len(raw) == 8 and raw == raw.strip() and raw in codes.get('COL', set()))
                status = ('optional' if trigger == 'inactive' else
                          'constraint' if trigger == 'active' and known_ref else 'pending')
                item = condition(path, 'R730LT', status,
                                 'Kai deklaracijoje yra originalus leidimo type=C513, pateikimo įstaigos originalaus kodo pirmi du simboliai turi būti ne LT. R728, MLS galiojimas, teisės ir įstaigos vaidmenys vertinami atskirai.' if status == 'constraint' else
                                 'R730LT neaktyvus, nes žinomo deklaracijos C513 tipo nėra. Tai nekeičia privalomos įstaigos struktūros ar kitų taisyklių.' if status == 'optional' else
                                 'R730LT reikia aiškaus C513 tipo trigerio ir vienintelės galiojančios originalios pateikimo įstaigos nuorodos. Trūkstami, tušti, netinkami ar dubliuoti duomenys lieka pending; esama privalomos struktūros diagnostika išsaugoma.')
                if status == 'constraint' and raw[:2] == 'LT':
                    issue(item, 'C513 leidimui R730LT reikalauja pateikimo įstaigos kodo, kurio pirmi du simboliai nėra LT.')

    def c513_authorisation():
        """R728: known non-LT presentation office requires root C513 type.

        R730 converse, office roles and MLS validity/rights are separate.
        A present empty office does not choose an invented absence policy.
        """
        path = 'Declaration/Authorisation'
        op = 'Declaration/CustomsOfficeOfPresentation[1]'
        gs, ats, os, ref = (schema(p) for p in
                            (path, path + '[1]/type[1]', op, op + '/referenceNumber[1]'))
        binding = (os.get('min') == os.get('max') == 1
                   and ref.get('min') == ref.get('max') == 1
                   and ref.get('source_page') == 129 and ref.get('codelist') == 'COL'
                   and ref.get('facets') == {'base': 'string', 'length': '8'}
                   and gs.get('min') == 0 and gs.get('max') == 9
                   and ats.get('min') == ats.get('max') == 1
                   and ats.get('source_page') == 125 and ats.get('codelist') == '412COM'
                   and ats.get('facets') == {'base': 'string', 'maxLength': '4'}
                   and 'R728LT' in ats.get('description', ''))
        codes, missing = _available_dated_lists({'COL', '412COM'}, date.today().isoformat())
        unavailable = set(missing) | set(unavailable_lists)
        offices = rows(tree, 'CustomsOfficeOfPresentation')
        branch = 'unknown'
        if binding and not offices:
            branch = 'inactive'  # No office exists; mandatory structure stays separate.
        elif binding and len(offices) == 1 and not offices[0].get('text', ''):
            refs = rows(offices[0], 'referenceNumber')
            rp = op + '/referenceNumber[1]'
            if (set(c['tag'] for c in offices[0].get('children', [])) <= {'referenceNumber'}
                    and len(refs) == 1 and not refs[0].get('children')):
                raw = refs[0].get('text', '')
                if (not ({'COL', 'snapshot'} & unavailable)
                        and rp not in invalid and op + '/referenceNumber' not in invalid
                        and len(raw) == 8 and raw == raw.strip() and raw in codes.get('COL', set())):
                    branch = 'inactive' if raw[:2] == 'LT' else 'foreign'
        docs = rows(tree, 'Authorisation')
        witness, unknown = [], not binding or len(docs) > 9
        available = not ({'412COM', 'snapshot'} & unavailable)
        for i, doc in enumerate(docs, 1):
            p = path + '[' + str(i) + ']/type[1]'
            types = rows(doc, 'type')
            value = types[0].get('text', '') if len(types) == 1 else None
            valid_type = (available and not doc.get('text', '')
                          and set(c['tag'] for c in doc.get('children', [])) <=
                          {'sequenceNumber', 'type', 'referenceNumber', 'holderOfAuthorisation'}
                          and len(types) == 1 and not types[0].get('children')
                          and p not in invalid and path + '[' + str(i) + ']/type' not in invalid
                          and value in codes.get('412COM', set()) and len(value) <= 4)
            if valid_type and value == 'C513':
                witness.append(p)
            elif not valid_type:
                unknown = True
        status = ('pending' if branch == 'unknown' else 'optional' if branch == 'inactive' else
                  'pending' if len(docs) > 9 or not witness and unknown else 'required')
        item = condition(path, 'R728LT', status,
                         'Kai pateikimo įstaigos galiojančio originalaus kodo pirmi du simboliai nėra LT, deklaracijoje turi būti leidimo type=C513. Tikrinamas tik tipo buvimas; MLS, turėtojo teisės ir įstaigos vaidmenys atskirai.' if status == 'required' else
                         'R728LT kai įstaigos grupės nėra arba žinomas kodas prasideda LT, C513 nereikalauja ir jo nedraudžia. Privaloma struktūra ir R730 vertinamos atskirai.' if status == 'optional' else
                         'R728LT reikia originalių ryšių, aiškios pateikimo įstaigos nuorodos ir leidimo tipo priklausomybių. Esanti tuščia grupė, trūkstami, netinkami ar dubliuoti duomenys lieka pending; nauja naudojimo politika nepasirenkama.')
        if status == 'required' and not witness:
            issue(item, 'Deklaracijos lygyje trūksta R728LT reikalaujamo C513 leidimo tipo.')

    def c512_authorisation():
        """R727: C/F/Y/U requires a root C512 type; no converse prohibition.

        Only literal type presence is checked, not MLS validity/holder rights.
        Missing/invalid trigger or unknown type rows do not select a policy.
        """
        path = 'Declaration/Authorisation'
        trigger_path = 'Declaration/additionalDeclarationType[1]'
        ts = schema(trigger_path)
        gs = schema(path)
        ats = schema(path + '[1]/type[1]')
        binding = (ts.get('min') == ts.get('max') == 1
                   and ts.get('source_page') == 124 and ts.get('codelist') == '17CMP'
                   and ts.get('facets') == {'base': 'string', 'length': '1'}
                   and gs.get('min') == 0 and gs.get('max') == 9
                   and ats.get('min') == ats.get('max') == 1
                   and ats.get('source_page') == 125 and ats.get('codelist') == '412COM'
                   and ats.get('facets') == {'base': 'string', 'maxLength': '4'}
                   and 'R727LT' in ats.get('rules', []))
        codes, missing = _available_dated_lists({'17CMP', '412COM'}, date.today().isoformat())
        triggers = rows(tree, 'additionalDeclarationType')
        raw = triggers[0].get('text', '') if len(triggers) == 1 else None
        known_trigger = (binding and len(triggers) == 1 and not triggers[0].get('children')
                         and trigger_path not in invalid
                         and 'Declaration/additionalDeclarationType' not in invalid
                         and not ({'17CMP', 'snapshot'} & (set(missing) | set(unavailable_lists)))
                         and raw in codes.get('17CMP', set()) and len(raw) == 1)
        docs = rows(tree, 'Authorisation')
        witness, unknown = [], not binding or len(docs) > 9
        available = not ({'412COM', 'snapshot'} & (set(missing) | set(unavailable_lists)))
        for i, doc in enumerate(docs, 1):
            p = path + '[' + str(i) + ']/type[1]'
            types = rows(doc, 'type')
            value = types[0].get('text', '') if len(types) == 1 else None
            valid_type = (available and not doc.get('text', '')
                          and set(c['tag'] for c in doc.get('children', [])) <=
                          {'sequenceNumber', 'type', 'referenceNumber', 'holderOfAuthorisation'}
                          and len(types) == 1 and not types[0].get('children')
                          and p not in invalid and path + '[' + str(i) + ']/type' not in invalid
                          and value in codes.get('412COM', set()) and len(value) <= 4)
            if valid_type and value == 'C512':
                witness.append(p)
            elif not valid_type:
                unknown = True
        if not known_trigger:
            status = 'pending'
        elif raw not in {'C', 'F', 'Y', 'U'}:
            status = 'optional'
        elif not binding or len(docs) > 9 or not witness and unknown:
            status = 'pending'
        else:
            status = 'required'
        item = condition(path, 'R727LT', status,
                         'C/F/Y/U tipui deklaracijos lygyje turi būti leidimas su originaliu type=C512. Tikrinamas tik šio tipo buvimas; MLS galiojimas, numeris ir turėtojo teisės yra atskiros patikros.' if status == 'required' else
                         'R727LT kitiems žinomiems tipams C512 nereikalauja ir jo nedraudžia; kitos taisyklės vertinamos atskirai.' if status == 'optional' else
                         'R727LT reikia aiškaus papildomo tipo ir leidimo tipo priklausomybių. Trūkstami, tušti, netinkami ar dubliuoti duomenys ir kodyno neatitiktis lieka pending; nauja grupės naudojimo politika nepasirenkama.')
        if status == 'required' and not witness:
            issue(item, 'Deklaracijos lygyje trūksta R727LT reikalaujamo C512 leidimo tipo.')

    def c514_authorisation():
        """R968: Z/V requires a root C514 type; no converse prohibition.

        Only literal type presence is checked, not MLS validity/holder rights.
        Missing/invalid trigger or unknown type rows do not select a policy.
        """
        path = 'Declaration/Authorisation'
        trigger_path = 'Declaration/additionalDeclarationType[1]'
        ts = schema(trigger_path)
        gs = schema(path)
        ats = schema(path + '[1]/type[1]')
        binding = (ts.get('min') == ts.get('max') == 1
                   and ts.get('source_page') == 124 and ts.get('codelist') == '17CMP'
                   and ts.get('facets') == {'base': 'string', 'length': '1'}
                   and gs.get('min') == 0 and gs.get('max') == 9
                   and ats.get('min') == ats.get('max') == 1
                   and ats.get('source_page') == 125 and ats.get('codelist') == '412COM'
                   and ats.get('facets') == {'base': 'string', 'maxLength': '4'}
                   and 'R968LT' in ats.get('rules', []))
        codes, missing = _available_dated_lists({'17CMP', '412COM'}, date.today().isoformat())
        triggers = rows(tree, 'additionalDeclarationType')
        raw = triggers[0].get('text', '') if len(triggers) == 1 else None
        known_trigger = (binding and len(triggers) == 1 and not triggers[0].get('children')
                         and trigger_path not in invalid
                         and 'Declaration/additionalDeclarationType' not in invalid
                         and not ({'17CMP', 'snapshot'} & (set(missing) | set(unavailable_lists)))
                         and raw in codes.get('17CMP', set()) and len(raw) == 1)
        docs = rows(tree, 'Authorisation')
        witness, unknown = [], not binding or len(docs) > 9
        available = not ({'412COM', 'snapshot'} & (set(missing) | set(unavailable_lists)))
        for i, doc in enumerate(docs, 1):
            p = path + '[' + str(i) + ']/type[1]'
            types = rows(doc, 'type')
            value = types[0].get('text', '') if len(types) == 1 else None
            valid_type = (available and not doc.get('text', '')
                          and set(c['tag'] for c in doc.get('children', [])) <=
                          {'sequenceNumber', 'type', 'referenceNumber', 'holderOfAuthorisation'}
                          and len(types) == 1 and not types[0].get('children')
                          and p not in invalid and path + '[' + str(i) + ']/type' not in invalid
                          and value in codes.get('412COM', set()) and len(value) <= 4)
            if valid_type and value == 'C514':
                witness.append(p)
            elif not valid_type:
                unknown = True
        if not known_trigger:
            status = 'pending'
        elif raw not in {'Z', 'V'}:
            status = 'optional'
        elif not binding or len(docs) > 9 or not witness and unknown:
            status = 'pending'
        else:
            status = 'required'
        item = condition(path, 'R968LT', status,
                         'Z/V tipui deklaracijos lygyje turi būti leidimas su originaliu type=C514. Tikrinamas tik šio tipo buvimas; MLS galiojimas, numeris ir turėtojo teisės yra atskiros patikros.' if status == 'required' else
                         'R968LT kitiems žinomiems tipams C514 nereikalauja ir jo nedraudžia; kitos taisyklės vertinamos atskirai.' if status == 'optional' else
                         'R968LT reikia aiškaus papildomo tipo ir leidimo tipo priklausomybių. Trūkstami, tušti, netinkami ar dubliuoti duomenys ir kodyno neatitiktis lieka pending; nauja grupės naudojimo politika nepasirenkama.')
        if status == 'required' and not witness:
            issue(item, 'Deklaracijos lygyje trūksta R968LT reikalaujamo C514 leidimo tipo.')

    def location_office_r():
        """Bounded R969: compare an existing known office code, R before transport 7.

        IF R precedes transport 7 and then the bounded LT role branch. Missing groups remain
        pending; no qualifier, type or LocationOfGoods usage policy is chosen.
        Original referenceNumer typo is bound by IE515 p136/XSD referenceNumber.
        """
        ship = 'Declaration/GoodsShipment[1]'
        con = ship + '/Consignment[1]'
        loc = con + '/LocationOfGoods[1]'
        office = loc + '/CustomsOffice[1]'
        target = office + '/referenceNumber[1]'
        ts, ls, os, rs = (schema(p) for p in
                          ('Declaration/additionalDeclarationType[1]', loc, office, target))
        binding = (ts.get('min') == ts.get('max') == 1
                   and ts.get('source_page') == 124 and ts.get('codelist') == '17CMP'
                   and ts.get('facets') == {'base': 'string', 'length': '1'}
                   and all(schema(p).get('min') == schema(p).get('max') == 1
                           for p in (ship, con))
                   and ls.get('min') == os.get('min') == 0
                   and ls.get('max') == os.get('max') == 1
                   and rs.get('min') == rs.get('max') == 1
                   and rs.get('source_page') == 136 and rs.get('codelist') == 'COL'
                   and rs.get('facets') == {'base': 'string', 'length': '8'}
                   and 'R969LT' in rs.get('rules', []))
        codes, missing = _available_dated_lists({'17CMP', 'COL'}, date.today().isoformat())
        unavailable = set(missing) | set(unavailable_lists)
        ads = rows(tree, 'additionalDeclarationType')
        raw = ads[0].get('text', '') if len(ads) == 1 else None
        trigger_known = (binding and len(ads) == 1 and not ads[0].get('children')
                         and not {'17CMP', 'snapshot'} & unavailable
                         and 'Declaration/additionalDeclarationType[1]' not in invalid
                         and 'Declaration/additionalDeclarationType' not in invalid
                         and raw in codes.get('17CMP', set()) and len(raw) == 1)

        def walk(node, parent, tags, unambiguous, transport=None):
            tag, *rest = tags
            entries = rows(node, tag)
            unique = unambiguous and len(entries) == 1
            for i, entry in enumerate(entries or [{}], 1):
                path = parent + '/' + tag + '[' + str(i) + ']'
                clear = (unique and path not in invalid
                         and parent + '/' + tag not in invalid)
                current_transport = ((entry, path, clear and not entry.get('text', ''))
                                     if tag == 'Consignment' else transport)
                if rest:
                    yield from walk(entry, path, rest,
                                    clear and not entry.get('text', ''), current_transport)
                else:
                    yield path, entry, clear, current_transport

        # A single known 7 proves the OR, independently of the other field.
        # Unknown/absent values are not silently false and cannot choose ELSE.
        transport_codes, transport_missing = ({}, set())
        if trigger_known and raw != 'R':
            transport_codes, transport_missing = _available_dated_lists({'465COM'}, date.today().isoformat())

        def transport_code(node, parent, tag, parent_clear):
            path = parent + '/' + tag + '[1]'
            ms = schema(path)
            entries = rows(node, tag)
            value = entries[0].get('text', '') if len(entries) == 1 else None
            if (not parent_clear or ms.get('min') != 0 or ms.get('max') != 1
                    or ms.get('source_page') != 133 or ms.get('codelist') != '465COM'
                    or ms.get('facets') != {'base': 'string', 'length': '1'}
                    or {'465COM', 'snapshot'} & (set(transport_missing) | set(unavailable_lists))
                    or len(entries) != 1 or entries[0].get('children')
                    or path in invalid or parent + '/' + tag in invalid
                    or value not in transport_codes.get('465COM', set()) or len(value) != 1):
                return None
            return value

        for path, entry, clear, transport in walk(tree, 'Declaration',
                ['GoodsShipment', 'Consignment', 'LocationOfGoods', 'CustomsOffice', 'referenceNumber'], True):
            value = entry.get('text', '')
            known_office = (binding and clear and not entry.get('children')
                            and not {'COL', 'snapshot'} & unavailable
                            and len(value) == 8 and value in codes.get('COL', set()))
            allowed, role_state = None, None
            if trigger_known and raw == 'R':
                allowed = {'LTVR3000', 'LTPR2000', 'LTSR1000'}
            elif trigger_known and transport is not None:
                node, parent, parent_clear = transport
                modes = [transport_code(node, parent, tag, parent_clear)
                         for tag in ('modeOfTransportAtBorder', 'inlandModeOfTransport')]
                if '7' in modes:
                    allowed = {'LTVR3000'}
                elif all(mode is not None and mode != '7' for mode in modes) and known_office and value.startswith('LT'):
                    role_state = _r969_presentation_role(value, date.today().isoformat(), unavailable_lists)
            status = ('constraint' if known_office and (allowed is not None
                      or role_state in {'present', 'absent'}) else 'pending')
            reason = ('R šakoje esamas galiojantis muitinės kodas turi būti LTVR3000, LTPR2000 arba LTSR1000. R turi pirmenybę prieš transporto 7 šaką; tai tik kodo palyginimas, ne visos vietos tinkamumas.'
                      if status == 'constraint' and raw == 'R' else
                      'Žinomai ne R rūšiai bent vienas patikimas transporto 7 kodas reikalauja esamo muitinės kodo LTVR3000. Nežinomas kitas transporto laukas nepaneigia 7 liudytojo; tai tik kodo palyginimas, ne visos vietos tinkamumas.'
                      if status == 'constraint' and allowed is not None else
                      'Žinomam ne R tipui ir abiem žinomiems ne 7 transporto kodams esamas LT muitinės kodas turi turėti galiojantį 94LT(code1) ryšį su code2=9PI iš 56. Tai tik vietinis vaidmens ryšys, ne visos vietos ar prieigos tinkamumas.'
                      if status == 'constraint' else
                      ('94LT/56 ryšio būsena: ' + role_state + '. Trūkstami, netaikomi ar dviprasmiai duomenys nėra įrodytas 9PI nebuvimas. ') if role_state is not None else
                      'R969LT reikia aiškaus papildomo tipo, aktyvios R arba transporto 7 šakos ir esamo galiojančio COL kodo. Trūkstami, tušti, netinkami ar dviprasmiai priklausomybės duomenys nėra false ar patvirtintas ELSE. ELSE tikrinama tik su abiem žinomais ne 7 kodais ir aiškiu LT muitinės kodu; R654/R655/R770 ir grupės naudojimo politika lieka atskiros.')
            item = condition(path, 'R969LT', status, reason)
            if status == 'constraint' and allowed is not None and value not in allowed:
                issue(item, 'R969LT R šakoje šis muitinės kodas neleistinas; reikia vieno iš trijų originaliai nurodytų kodų.'
                      if raw == 'R' else
                      'R969LT ne R transporto 7 šakoje reikia LTVR3000; šis esamas muitinės kodas neatitinka palyginimo.')
            if status == 'constraint' and role_state == 'absent':
                issue(item, 'R969LT šiame aktyviame oficialiame LT muitinės kodo ryšių rinkinyje yra kiti žinomi vaidmenys, tačiau nėra reikalaujamo 9PI ryšio.')

    def export_country_common_levels():
        """R738p451 common prohibition only; no date/ELSE/blank-use policy."""
        ship_path = 'Declaration/GoodsShipment[1]'
        source_path = ship_path + '/countryOfExport[1]'
        item_path = ship_path + '/GoodsItem[1]'
        target_path = item_path + '/countryOfExport[1]'
        ss, src, its, dst = (schema(p) for p in (ship_path, source_path, item_path, target_path))
        common = 'Declaration.GoodsShipment.GoodsItem.countryOfExport cannot be used'
        binding = (ss.get('min') == ss.get('max') == 1
                   and its.get('min') == 1 and its.get('max') == 999
                   and src.get('min') == dst.get('min') == 0
                   and src.get('max') == dst.get('max') == 1
                   and src.get('source_page') == 129 and dst.get('source_page') == 141
                   and all(s.get('codelist') == '514COM'
                           and s.get('facets') == {'base': 'string', 'length': '2'}
                           and 'R738LT' in s.get('rules', []) for s in (src, dst))
                   and spec.get('rules', {}).get('R738LT', '').count(common) == 2)
        try:
            codes, missing = _available_dated_lists({'514COM'}, date.today().isoformat())
        except (OSError, sqlite3.Error):
            codes, missing = {}, ['snapshot']
        available = (bool(codes.get('514COM'))
                     and not {'514COM', 'snapshot'} & (set(missing) | set(unavailable_lists)))
        groups = rows(tree, 'GoodsShipment')
        for i, shipment in enumerate(groups or [{}], 1):
            sp = 'Declaration/GoodsShipment[' + str(i) + ']'
            source = sp + '/countryOfExport[1]'
            values = rows(shipment, 'countryOfExport')
            raw = values[0].get('text', '') if len(values) == 1 else None
            known_source = (binding and available and len(groups) == len(values) == 1
                            and not shipment.get('text') and not values[0].get('children')
                            and all(c['tag'] in {s['tag'] for s in ss['children']} for c in shipment.get('children', []))
                            and all(p not in invalid for p in (sp, source,
                                'Declaration/GoodsShipment', sp + '/countryOfExport'))
                            and raw in codes.get('514COM', set()) and len(raw) == 2)
            items = rows(shipment, 'GoodsItem')
            for j, item in enumerate(items or [{}], 1):
                ip = sp + '/GoodsItem[' + str(j) + ']'
                clear_item = (bool(items) and len(items) <= 999 and not item.get('text')
                              and ip not in invalid and sp + '/GoodsItem' not in invalid)
                targets = rows(item, 'countryOfExport')
                for k, entry in enumerate(targets or [{}], 1):
                    path = ip + '/countryOfExport[' + str(k) + ']'
                    scalar = len(targets) <= 1 and not entry.get('children')
                    text = entry.get('text', '')
                    # Nonblank supplied content is used even when a separate
                    # format/COL check rejects it. Empty present leaves remain
                    # unknown, not a newly approved unused/default policy.
                    used = bool(targets) and any(not c.isspace() for c in text)
                    absent = not targets
                    status = ('prohibited' if known_source and clear_item and scalar
                              and (used or absent) else 'pending')
                    result = condition(path, 'R738LT', status,
                                       'Siuntos lygmens eksporto šalis jau pateikta; šis laukas prekės lygmeniu nepildomas.'
                                       if status == 'prohibited' else
                                       'R738LT patikrai reikia vieno galiojančio siuntos eksporto šalies kodo ir aiškios prekės lauko naudojimo būsenos. Trūkstami arba neaiškūs duomenys nepaverčiami nauju privalomumu.')
                    if status == 'prohibited' and used:
                        issue(result, 'Eksporto šalis negali būti pateikta kartu siuntos ir prekės lygmenimis.')


    def common_item_export_country():
        """Original R739p452: >=2 clear valid item countries only, no moving."""
        sp0 = 'Declaration/GoodsShipment[1]'
        ip0 = sp0 + '/GoodsItem[1]'
        cp0 = ip0 + '/countryOfExport[1]'
        ss, its, cs = (schema(p) for p in (sp0, ip0, cp0))
        binding = (ss.get('min') == ss.get('max') == 1
                   and its.get('min') == 1 and its.get('max') == 999
                   and cs.get('min') == 0 and cs.get('max') == 1
                   and cs.get('source_page') == 141
                   and cs.get('codelist') == '514COM'
                   and cs.get('facets') == {'base': 'string', 'length': '2'}
                   and 'R739LT' in cs.get('description', ''))
        try:
            codes, missing = _available_dated_lists({'514COM'}, date.today().isoformat())
        except (OSError, sqlite3.Error):
            codes, missing = {}, ['snapshot']
        available = (bool(codes.get('514COM'))
                     and not {'514COM', 'snapshot'} & (set(missing) | set(unavailable_lists)))
        ships = rows(tree, 'GoodsShipment')
        for i, ship in enumerate(ships or [{}], 1):
            sp = 'Declaration/GoodsShipment[' + str(i) + ']'
            items = rows(ship, 'GoodsItem')
            clear = (binding and available and len(ships) == 1 and 2 <= len(items) <= 999
                     and not ship.get('text')
                     and all(c['tag'] in {s['tag'] for s in ss['children']} for c in ship.get('children', []))
                     and all(p not in invalid for p in (sp, 'Declaration/GoodsShipment', sp + '/GoodsItem')))
            countries, targets = [], []
            for j, item in enumerate(items or [{}], 1):
                ip = sp + '/GoodsItem[' + str(j) + ']'
                leaves = rows(item, 'countryOfExport')
                raw = leaves[0].get('text', '') if len(leaves) == 1 else None
                known = (bool(items) and len(leaves) == 1 and not item.get('text')
                         and not leaves[0].get('children')
                         and all(c['tag'] in {s['tag'] for s in its['children']} for c in item.get('children', []))
                         and all(p not in invalid for p in (ip, ip + '/countryOfExport', ip + '/countryOfExport[1]'))
                         and raw in codes.get('514COM', set()) and len(raw) == 2)
                clear = clear and known
                countries.append(raw)
                targets.extend(ip + '/countryOfExport[' + str(k) + ']' for k in range(1, max(1, len(leaves)) + 1))
            equal = clear and len(set(countries)) == 1
            for path in targets:
                result = condition(path, 'R739LT', 'constraint' if clear else 'pending',
                                   'Kai bent dviejų aiškių prekių visi galiojantys eksporto šalies kodai vienodi, eksporto šalį reikia nurodyti siuntos lygiu. Duomenys automatiškai neperkeliami.'
                                   if clear else
                                   'R739LT palyginimui reikia bent dviejų aiškių prekių, kiekvienoje vieno galiojančio tikslaus šalies kodo. Viena prekė, trūkstami ar neaiškūs duomenys lieka neįvertinti.')
                if equal:
                    issue(result, 'Visose prekėse eksporto šalis vienoda; pagal R739LT naudokite siuntos eksporto šalies lauką.')


    def destination_country_common_levels():
        """Original R740 formula common3 branches only; conflicting prose retained."""
        ship_path = 'Declaration/GoodsShipment[1]'
        source_path = ship_path + '/countryOfDestination[1]'
        item_path = ship_path + '/GoodsItem[1]'
        target_path = item_path + '/countryOfDestination[1]'
        ss, src, its, dst = (schema(p) for p in (ship_path, source_path, item_path, target_path))
        common = 'Declaration.GoodsShipment.GoodsItem.countryOfDestination cannot be used'
        binding = (ss.get('min') == ss.get('max') == 1
                   and its.get('min') == 1 and its.get('max') == 999
                   and src.get('min') == dst.get('min') == 0
                   and src.get('max') == dst.get('max') == 1
                   and src.get('source_page') == 129 and dst.get('source_page') == 140
                   and all(s.get('codelist') == '419COM'
                           and s.get('facets') == {'base': 'string', 'length': '2'}
                           and 'R740LT' in s.get('rules', []) for s in (src, dst))
                   and re.sub(r'\s+', ' ', spec.get('rules', {}).get('R740LT', '').split('//')[0]).count(common) == 3)
        try:
            codes, missing = _available_dated_lists({'419COM'}, date.today().isoformat())
        except (OSError, sqlite3.Error):
            codes, missing = {}, ['snapshot']
        available = (bool(codes.get('419COM'))
                     and not {'419COM', 'snapshot'} & (set(missing) | set(unavailable_lists)))
        groups = rows(tree, 'GoodsShipment')
        for i, shipment in enumerate(groups or [{}], 1):
            sp = 'Declaration/GoodsShipment[' + str(i) + ']'
            source = sp + '/countryOfDestination[1]'
            values = rows(shipment, 'countryOfDestination')
            raw = values[0].get('text', '') if len(values) == 1 else None
            known_source = (binding and available and len(groups) == len(values) == 1
                            and not shipment.get('text') and not values[0].get('children')
                            and all(c['tag'] in {s['tag'] for s in ss['children']} for c in shipment.get('children', []))
                            and all(p not in invalid for p in (sp, source,
                                'Declaration/GoodsShipment', sp + '/countryOfDestination'))
                            and raw in codes.get('419COM', set()) and len(raw) == 2)
            items = rows(shipment, 'GoodsItem')
            for j, item in enumerate(items or [{}], 1):
                ip = sp + '/GoodsItem[' + str(j) + ']'
                clear_item = (bool(items) and len(items) <= 999 and not item.get('text')
                              and ip not in invalid and sp + '/GoodsItem' not in invalid)
                targets = rows(item, 'countryOfDestination')
                for k, entry in enumerate(targets or [{}], 1):
                    path = ip + '/countryOfDestination[' + str(k) + ']'
                    scalar = len(targets) <= 1 and not entry.get('children')
                    text = entry.get('text', '')
                    # Nonblank supplied content is used even when a separate
                    # format/COL check rejects it. Empty present leaves remain
                    # unknown, not a newly approved unused/default policy.
                    used = bool(targets) and any(not c.isspace() for c in text)
                    absent = not targets
                    status = ('prohibited' if known_source and clear_item and scalar
                              and (used or absent) else 'pending')
                    result = condition(path, 'R740LT', status,
                                       'Siuntos lygmens paskirties šalis jau pateikta; šis laukas prekės lygmeniu nepildomas.'
                                       if status == 'prohibited' else
                                       'R740LT patikrai reikia vieno galiojančio siuntos paskirties šalies kodo ir aiškios prekės lauko naudojimo būsenos. Trūkstami arba neaiškūs duomenys nepaverčiami nauju privalomumu.')
                    if status == 'prohibited' and used:
                        issue(result, 'Paskirties šalis negali būti pateikta kartu siuntos ir prekės lygmenimis.')


    def common_item_destination_country():
        """Original R743p453: >=2 clear valid item countries only, no moving."""
        sp0 = 'Declaration/GoodsShipment[1]'
        ip0 = sp0 + '/GoodsItem[1]'
        cp0 = ip0 + '/countryOfDestination[1]'
        ss, its, cs = (schema(p) for p in (sp0, ip0, cp0))
        binding = (ss.get('min') == ss.get('max') == 1
                   and its.get('min') == 1 and its.get('max') == 999
                   and cs.get('min') == 0 and cs.get('max') == 1
                   and cs.get('source_page') == 140
                   and cs.get('codelist') == '419COM'
                   and cs.get('facets') == {'base': 'string', 'length': '2'}
                   and 'R743LT' in cs.get('rules', [])
                   and 'Value of GoodsItem.countryOfDestination cannot be the same on all GoodsItems'
                       in re.sub(r'\s+', ' ', spec.get('rules', {}).get('R743LT', ''))
                   and 'goods shipment level should be used.'
                       in re.sub(r'\s+', ' ', spec.get('rules', {}).get('R743LT', '')))
        try:
            codes, missing = _available_dated_lists({'419COM'}, date.today().isoformat())
        except (OSError, sqlite3.Error):
            codes, missing = {}, ['snapshot']
        available = (bool(codes.get('419COM'))
                     and not {'419COM', 'snapshot'} & (set(missing) | set(unavailable_lists)))
        ships = rows(tree, 'GoodsShipment')
        for i, ship in enumerate(ships or [{}], 1):
            sp = 'Declaration/GoodsShipment[' + str(i) + ']'
            items = rows(ship, 'GoodsItem')
            clear = (binding and available and len(ships) == 1 and 2 <= len(items) <= 999
                     and not ship.get('text')
                     and all(c['tag'] in {s['tag'] for s in ss['children']} for c in ship.get('children', []))
                     and all(p not in invalid for p in (sp, 'Declaration/GoodsShipment', sp + '/GoodsItem')))
            countries, targets = [], []
            for j, item in enumerate(items or [{}], 1):
                ip = sp + '/GoodsItem[' + str(j) + ']'
                leaves = rows(item, 'countryOfDestination')
                raw = leaves[0].get('text', '') if len(leaves) == 1 else None
                known = (bool(items) and len(leaves) == 1 and not item.get('text')
                         and not leaves[0].get('children')
                         and all(c['tag'] in {s['tag'] for s in its['children']} for c in item.get('children', []))
                         and all(p not in invalid for p in (ip, ip + '/countryOfDestination', ip + '/countryOfDestination[1]'))
                         and raw in codes.get('419COM', set()) and len(raw) == 2)
                clear = clear and known
                countries.append(raw)
                targets.extend(ip + '/countryOfDestination[' + str(k) + ']' for k in range(1, max(1, len(leaves)) + 1))
            equal = clear and len(set(countries)) == 1
            for path in targets:
                result = condition(path, 'R743LT', 'constraint' if clear else 'pending',
                                   'Kai bent dviejų aiškių prekių visi galiojantys paskirties šalies kodai vienodi, paskirties šalį reikia nurodyti siuntos lygiu. Duomenys automatiškai neperkeliami.'
                                   if clear else
                                   'R743LT palyginimui reikia bent dviejų aiškių prekių, kiekvienoje vieno galiojančio tikslaus šalies kodo. Viena prekė, trūkstami ar neaiškūs duomenys lieka neįvertinti.')
                if equal:
                    issue(result, 'Visose prekėse paskirties šalis vienoda; pagal R743LT naudokite siuntos paskirties šalies lauką.')


    def common_item_transaction():
        """Original R737p451: >=2 clear valid item transaction codes only, no moving."""
        sp0 = 'Declaration/GoodsShipment[1]'
        ip0 = sp0 + '/GoodsItem[1]'
        cp0 = ip0 + '/natureOfTransaction[1]'
        ss, its, cs = (schema(p) for p in (sp0, ip0, cp0))
        binding = (ss.get('min') == ss.get('max') == 1
                   and its.get('min') == 1 and its.get('max') == 999
                   and cs.get('min') == 0 and cs.get('max') == 1
                   and cs.get('source_page') == 141
                   and cs.get('codelist') == '7CMP'
                   and cs.get('facets') == {'base': 'string', 'maxLength': '2'}
                   and 'R737LT' in cs.get('description', ''))
        try:
            codes, missing = _available_dated_lists({'7CMP'}, date.today().isoformat())
        except (OSError, sqlite3.Error):
            codes, missing = {}, ['snapshot']
        available = (bool(codes.get('7CMP'))
                     and not {'7CMP', 'snapshot'} & (set(missing) | set(unavailable_lists)))
        ships = rows(tree, 'GoodsShipment')
        for i, ship in enumerate(ships or [{}], 1):
            sp = 'Declaration/GoodsShipment[' + str(i) + ']'
            items = rows(ship, 'GoodsItem')
            clear = (binding and available and len(ships) == 1 and 2 <= len(items) <= 999
                     and not ship.get('text')
                     and all(c['tag'] in {s['tag'] for s in ss['children']} for c in ship.get('children', []))
                     and all(p not in invalid for p in (sp, 'Declaration/GoodsShipment', sp + '/GoodsItem')))
            transactions, targets = [], []
            for j, item in enumerate(items or [{}], 1):
                ip = sp + '/GoodsItem[' + str(j) + ']'
                leaves = rows(item, 'natureOfTransaction')
                raw = leaves[0].get('text', '') if len(leaves) == 1 else None
                known = (bool(items) and len(leaves) == 1 and not item.get('text')
                         and not leaves[0].get('children')
                         and all(c['tag'] in {s['tag'] for s in its['children']} for c in item.get('children', []))
                         and all(p not in invalid for p in (ip, ip + '/natureOfTransaction', ip + '/natureOfTransaction[1]'))
                         and raw in codes.get('7CMP', set()) and len(raw) <= 2)
                clear = clear and known
                transactions.append(raw)
                targets.extend(ip + '/natureOfTransaction[' + str(k) + ']' for k in range(1, max(1, len(leaves)) + 1))
            equal = clear and len(set(transactions)) == 1
            for path in targets:
                result = condition(path, 'R737LT', 'constraint' if clear else 'pending',
                                   'Kai bent dviejų aiškių prekių visi galiojantys operacijos pobūdžio kodai vienodi, operacijos pobūdį reikia nurodyti siuntos lygiu. Duomenys automatiškai neperkeliami.'
                                   if clear else
                                   'R737LT palyginimui reikia bent dviejų aiškių prekių, kiekvienoje vieno galiojančio tikslaus operacijos pobūdžio kodo. Viena prekė, trūkstami ar neaiškūs duomenys lieka neįvertinti.')
                if equal:
                    issue(result, 'Visose prekėse operacijos pobūdis vienodas; pagal R737LT naudokite siuntos operacijos pobūdžio lauką.')


    def destination_codelist_selection():
        """R744p454 exact426 source selects504/503; optional absent not required."""
        binding = _r744_destination_binding(spec)
        try:
            source_codes, source_missing = _available_dated_lists({'426COM'}, date.today().isoformat())
        except (OSError, sqlite3.Error):
            source_codes, source_missing = {}, ['snapshot']
        sources = rows(tree, 'declarationType')
        source = (sources[0].get('text', '') if binding and not tree.get('text')
                  and len(sources) == 1 and not sources[0].get('children')
                  and all(p not in invalid for p in ['Declaration', 'Declaration/declarationType',
                                                    'Declaration/declarationType[1]'])
                  and not {'426COM', 'snapshot'} & (set(source_missing) | set(unavailable_lists))
                  and 0 < len(sources[0].get('text', '')) <= 5
                  and sources[0].get('text', '') in source_codes.get('426COM', set()) else None)
        selected = '504COM' if source == 'CO' else '503COM' if source is not None else None
        codes, missing = {}, []
        if selected:
            try:
                codes, missing = _available_dated_lists({selected}, date.today().isoformat())
            except (OSError, sqlite3.Error):
                missing = ['snapshot']
        available = selected is not None and not {selected, 'snapshot'} & (set(missing) | set(unavailable_lists))
        ships = rows(tree, 'GoodsShipment')
        ss, its = schema('Declaration/GoodsShipment[1]'), schema('Declaration/GoodsShipment[1]/GoodsItem[1]')

        def target(node, parent, clear):
            leaves = rows(node, 'countryOfDestination')
            for k, leaf in enumerate(leaves or [{}], 1):
                path = parent + '/countryOfDestination[' + str(k) + ']'
                raw = leaf.get('text', '')
                absent = not leaves
                known = (binding and clear and len(leaves) == 1 and not leaf.get('children')
                         and len(raw) == 2 and any(not c.isspace() for c in raw)
                         and path not in invalid and parent + '/countryOfDestination' not in invalid
                         and available)
                status = 'optional' if binding and clear and absent else 'constraint' if known else 'pending'
                result = condition(path, 'R744LT', status,
                                   'Nepateiktas pasirenkamas paskirties šalies laukas; R744LT jo užpildyti nereikalauja.'
                                   if status == 'optional' else
                                   'Tikslus deklaracijos tipas ' + source + ' parenka paskirties kodyną ' + selected + '.'
                                   if status == 'constraint' else
                                   'R744LT reikia tikslaus žinomo 426COM tipo, jo parinkto 503COM arba 504COM ir aiškios šalies struktūros bei teksto. Nežinomas tipas nėra žinomas ne CO.')
                if known and raw not in codes.get(selected, set()):
                    issue(result, 'Paskirties šalies kodas ' + raw + ' nepriklauso pagal deklaracijos tipą parinktam ' + selected + ' (R744LT).')

        for i, ship in enumerate(ships or [{}], 1):
            sp = 'Declaration/GoodsShipment[' + str(i) + ']'
            clear_ship = (bool(ships) and len(ships) == 1 and not tree.get('text') and not ship.get('text')
                          and all(c['tag'] in {s['tag'] for s in ss['children']} for c in ship.get('children', []))
                          and all(p not in invalid for p in ['Declaration', 'Declaration/GoodsShipment', sp]))
            target(ship, sp, clear_ship)
            items = rows(ship, 'GoodsItem')
            for j, item in enumerate(items or [{}], 1):
                ip = sp + '/GoodsItem[' + str(j) + ']'
                clear_item = (clear_ship and bool(items) and len(items) <= 999 and not item.get('text')
                              and all(c['tag'] in {s['tag'] for s in its['children']} for c in item.get('children', []))
                              and ip not in invalid and sp + '/GoodsItem' not in invalid)
                target(item, ip, clear_item)

    def warehouse_positive_prohibition():
        """Original R747 p455/direct132: prohibition and evidence-bound ELSE branches."""
        sp0 = 'Declaration/GoodsShipment[1]'
        ss, ws, ads = (schema(p) for p in (sp0, sp0 + '/Warehouse[1]',
                                         'Declaration/additionalDeclarationType[1]'))
        formula = ('IF Declaration.additionalDeclarationType = "B", "C", "E", "F", "R" '
                   'THEN Declaration.GoodsShipment.Warehouse cannot be used')
        # The original catalog and group rule were omitted by extraction.
        # Bind the verified p132/p455 group/children explicitly, without
        # fabricating or rewriting the original profile metadata.
        binding = (spec.get('id') == 'ex-ie515-3.10'
                   and (spec.get('rules', {}).get('R747LT') is None or
                        formula in re.sub(r'\s+', ' ', spec['rules']['R747LT']))
                   and ss.get('min') == ss.get('max') == 1
                   and ws.get('min') == 0 and ws.get('max') == 1
                   and [s['tag'] for s in ws['children']] == ['type', 'identifier']
                   and all(s.get('min') == s.get('max') == 1 and s.get('source_page') == 132
                           for s in ws['children'])
                   and ws['children'][0].get('codelist') == '475COM'
                   and ws['children'][0].get('facets') == {'base': 'string', 'length': '1'}
                   and ws['children'][1].get('facets') ==
                       {'base': 'string', 'maxLength': '35', 'pattern': ['[ -~]{1,35}']}
                   and 'R1250LT' in ws['children'][1].get('rules', [])
                   and ads.get('min') == ads.get('max') == 1 and ads.get('source_page') == 124
                   and ads.get('codelist') == '17CMP'
                   and ads.get('facets') == {'base': 'string', 'length': '1'})
        try:
            codes, missing = _available_dated_lists({'17CMP'}, date.today().isoformat())
        except (OSError, sqlite3.Error):
            codes, missing = {}, ['snapshot']
        combination_messages = {
            (('R971LT',), 'Procedūra nesuderinama su deklaracijos tipu ir papildomu tipu (30LT).'),
            (('R1163LT',), 'Ankstesnė procedūra nesuderinama su šios prekės prašoma procedūra (20LT).'),
        }
        source_invalid = {i['path'] for i in existing_issues
                          if (tuple(i.get('rules', [])), i.get('message')) not in combination_messages}
        leaves = rows(tree, 'additionalDeclarationType')
        source = 'Declaration/additionalDeclarationType[1]'
        root_clear = not tree.get('text') and 'Declaration' not in invalid
        raw = leaves[0].get('text', '') if len(leaves) == 1 else None
        known = (root_clear and len(leaves) == 1 and not leaves[0].get('children')
                 and source not in source_invalid and 'Declaration/additionalDeclarationType' not in source_invalid
                 and not {'17CMP', 'snapshot'} & (set(missing) | set(unavailable_lists))
                 and raw in codes.get('17CMP', set()))
        positive = binding and known and raw in {'B', 'C', 'E', 'F', 'R'}
        # Full R747LT p455: its ELSE branches do not depend on TPendDate.
        # Each existential uses three-valued evidence; a missing code is not false.
        branch_codes, branch_missing = _available_dated_lists(
            {'426COM','446COM','445COM'}, date.today().isoformat())
        branch_blocked=set(branch_missing)|set(unavailable_lists)
        def known_code(parent, tag, path, list_id):
            entries=rows(parent,tag)
            value=entries[0].get('text','') if len(entries)==1 else None
            if (list_id in branch_blocked or 'snapshot' in branch_blocked
                    or len(entries)!=1 or entries[0].get('children')
                    or path in source_invalid or path.replace('[1]','') in source_invalid
                    or value not in branch_codes.get(list_id,set())):
                return None
            return value
        declaration_type=known_code(tree,'declarationType','Declaration/declarationType[1]','426COM')
        ships = rows(tree, 'GoodsShipment')
        for i, ship in enumerate(ships or [{}], 1):
            sp = 'Declaration/GoodsShipment[' + str(i) + ']'
            ship_clear = (root_clear and bool(ships) and len(ships) == 1 and not ship.get('text')
                          and all(c['tag'] in {s['tag'] for s in ss['children']} for c in ship.get('children', []))
                          and sp not in invalid and 'Declaration/GoodsShipment' not in invalid)
            groups = rows(ship, 'Warehouse')
            items=rows(ship,'GoodsItem')
            def procedure_values(tag,list_id):
                result=[]
                if not 1<=len(items)<=999:return [None]
                for gi,item in enumerate(items,1):
                    procedures=rows(item,'Procedure')
                    pp=sp+f'/GoodsItem[{gi}]/Procedure[1]'
                    result.append(known_code(procedures[0],tag,pp+'/'+tag+'[1]',list_id)
                        if len(procedures)==1 and not procedures[0].get('text') else None)
                return result
            requests=procedure_values('requestedProcedure','446COM')
            previous=procedure_values('previousProcedure','445COM')
            def exists(values,targets):
                return True if any(v in targets for v in values) else None if None in values else False
            request_trigger=exists(requests,{'76','77'})
            co_trigger=(False if declaration_type is not None and declaration_type!='CO' else
                        request_trigger if declaration_type=='CO' else
                        False if request_trigger is False else None)
            previous_trigger=exists(previous,{'71','76','77'})
            required=(co_trigger is True or previous_trigger is True)
            optional=(co_trigger is False and previous_trigger is False)
            for k, wh in enumerate(groups or [{}], 1):
                path = sp + '/Warehouse[' + str(k) + ']'
                fields = wh.get('children', [])
                tags = [c['tag'] for c in fields]
                clear = (ship_clear and len(groups) <= 1 and not wh.get('text')
                         and len(tags) == len(set(tags)) and set(tags) <= {'type', 'identifier'}
                         and all(not c.get('children') for c in fields))
                used = any(any(not ch.isspace() for ch in c.get('text', '')) for c in fields)
                status = 'prohibited' if positive and clear and (used or not groups) else 'pending'
                if binding and known and not positive and clear:
                    if required:status='required'
                    elif optional:status='optional'
                result = condition(path, 'R747LT', status,
                    'Žinomas tikslus papildomas deklaracijos tipas B/C/E/F/R draudžia Warehouse grupę (R747LT).'
                    if status == 'prohibited' else
                    'R747LT p455: CO ir prašoma76/77 arba bent viena ankstesnė71/76/77 reikalauja Warehouse; kodai patikrinti, datos konteksto ši taisyklė neturi.'
                    if status=='required' else
                    'R747LT p455: abi sandėlio privalomumo sąlygos patikrintai netenkinamos; grupė neprivaloma. Tai nėra kitų taisyklių PASS.'
                    if status=='optional' else
                    'R747LT teigiamai šakai reikia žinomo tikslaus B/C/E/F/R tipo ir aiškios grupės struktūros. Tuščios grupės naudojimas ir CO/procedūrų ELSE privalomumas neaktyvuoti.')
                if status == 'prohibited' and used:
                    issue(result, 'Pagal R747LT šios Warehouse grupės naudoti negalima.')
                if status=='required' and not used:
                    issue(result,'Pagal R747LT privaloma Warehouse grupė nepateikta.')

    def active_border_correspondence():
        """R900 p466/direct133+140: compare only declared active-border types."""
        sp = 'Declaration/GoodsShipment[1]'
        cp = sp + '/Consignment[1]'
        mp = cp + '/modeOfTransportAtBorder[1]'
        ap = cp + '/ActiveBorderTransportMeans[1]'
        tp = ap + '/typeOfIdentification[1]'
        ss, cs, ms, gs, ts = (schema(p) for p in (sp, cp, mp, ap, tp))
        formula = ('IF Consignment.modeOfTransportAtBorder = "1", "2", "3", "4", "8" THEN '
                   'first char of Consignment.modeOfTransportAtBorder and '
                   'each declared ActiveBorderTransportMeans.typeOfIdentification must be the same')
        binding = (all(s.get('min') == s.get('max') == 1 for s in (ss, cs))
                   and ms.get('min') == 0 and ms.get('max') == 1
                   and ms.get('source_page') == 133 and ms.get('codelist') == '465COM'
                   and ms.get('facets') == {'base': 'string', 'length': '1'}
                   and gs.get('min') == 0 and gs.get('max') == 1
                   and ts.get('min') == ts.get('max') == 1
                   and ts.get('source_page') == 140 and ts.get('codelist') == '468COM'
                   and ts.get('facets') == {'base': 'string', 'length': '2'}
                   and 'R900LT' in ts.get('rules', [])
                   and formula in re.sub(r'\s+', ' ', spec.get('rules', {}).get('R900LT') or ''))
        try:
            codes, missing = _available_dated_lists({'465COM', '468COM'}, date.today().isoformat())
        except (OSError, sqlite3.Error):
            codes, missing = {}, {'465COM', '468COM'}
        blocked = set(unavailable_lists) | set(missing)

        def clear(n, s):
            children = n.get('children', [])
            allowed = {c['tag']: c for c in s.get('children', [])}
            return (not n.get('text', '')
                    and all(c['tag'] in allowed for c in children)
                    and all(len(rows(n, tag)) <= c['max'] for tag, c in allowed.items())
                    and all(not c.get('children') for c in children
                            if not allowed[c['tag']].get('children')))

        def own_code(n, tag, ident, length):
            fields = rows(n, tag)
            if (len(fields) != 1 or fields[0].get('children')
                    or {ident, 'snapshot'} & blocked):
                return None
            raw = fields[0].get('text', '')
            return raw if len(raw) == length and raw in codes.get(ident, set()) else None

        shipments = rows(tree, 'GoodsShipment')
        root_clear = clear(tree, spec['tree']) and len(shipments) == 1
        for si, shipment in enumerate(shipments, 1):
            ship_path = f'Declaration/GoodsShipment[{si}]'
            consignments = rows(shipment, 'Consignment')
            ship_clear = root_clear and clear(shipment, ss) and len(consignments) == 1
            for ci, consignment in enumerate(consignments, 1):
                con_path = ship_path + f'/Consignment[{ci}]'
                con_clear = ship_clear and clear(consignment, cs)
                mode = own_code(consignment, 'modeOfTransportAtBorder', '465COM', 1)
                for ai, means in enumerate(rows(consignment, 'ActiveBorderTransportMeans'), 1):
                    path = con_path + f'/ActiveBorderTransportMeans[{ai}]/typeOfIdentification[1]'
                    target = own_code(means, 'typeOfIdentification', '468COM', 2)
                    shape_clear = binding and con_clear and clear(means, gs)
                    status = ('pending' if not shape_clear or mode is None else
                              'optional' if mode not in {'1', '2', '3', '4', '8'} else
                              'pending' if target is None else 'constraint')
                    item = condition(path, 'R900LT', status,
                        'Šio krovinio pasienio transporto rūšies1/2/3/4/8 ir deklaruotos aktyvios transporto priemonės identifikavimo tipo pirmasis simbolis turi sutapti.' if status == 'constraint' else
                        'Žinoma pasienio transporto rūšis nėra1/2/3/4/8; R900 palyginimas netaikomas. Tai nėra lauko turinio ar viso dokumento leistinumo išvada.' if status == 'optional' else
                        'R900 palyginimui reikia nedviprasmės šio krovinio struktūros ir žinomų tikslių465COM/468COM reikšmių. Nežinomi kodai nėra patvirtinta šaka; grupės ar lauko privalomumas čia nenustatomas.')
                    if status == 'constraint' and mode[0] != target[0]:
                        issue(item, 'Aktyvios transporto priemonės identifikavimo tipo pirmasis simbolis nesutampa su pasienio transporto rūšimi (R900LT).')

    def container_indicator_requirement():
        """R752 p456-457/direct133. Unknown source is never the ELSE branch."""
        sp = 'Declaration/GoodsShipment[1]'
        cp = sp + '/Consignment[1]'
        tp = cp + '/containerIndicator[1]'
        ads, ss, cs, ts = (schema(p) for p in
                          ('Declaration/additionalDeclarationType[1]', sp, cp, tp))
        formula = ('IF Declaration.additionalDeclarationType = "B", "C", "E", "F" THEN '
                   'Declaration.GoodsShipment.Consignment.containerIndicator cannot be used '
                   'ELSE IF Declaration.additionalDeclarationType <> "D" THEN '
                   'Declaration.GoodsShipment.Consignment.containerIndicator is required')
        binding = (spec.get('id') == 'ex-ie515-3.10'
                   and ads.get('min') == ads.get('max') == 1
                   and ads.get('source_page') == 124 and ads.get('codelist') == '17CMP'
                   and ads.get('facets') == {'base': 'string', 'length': '1'}
                   and ss.get('min') == ss.get('max') == cs.get('min') == cs.get('max') == 1
                   and ts.get('min') == 0 and ts.get('max') == 1
                   and ts.get('source_page') == 133 and ts.get('rules') == ['R752LT']
                   and ts.get('facets') == {'base': 'boolean', 'pattern': ['0|1']}
                   and formula in re.sub(r'\s+', ' ', spec.get('rules', {}).get('R752LT') or ''))
        try:
            codes, missing = _available_dated_lists({'17CMP'}, date.today().isoformat())
        except (OSError, sqlite3.Error):
            codes, missing = {}, {'17CMP'}

        def clear(n, s):
            children = n.get('children', [])
            allowed = {c['tag']: c for c in s.get('children', [])}
            return (not n.get('text', '')
                    and all(c['tag'] in allowed for c in children)
                    and all(len(rows(n, tag)) <= c['max'] for tag, c in allowed.items())
                    and all(not c.get('children') for c in children
                            if not allowed[c['tag']].get('children')))

        leaves = rows(tree, 'additionalDeclarationType')
        raw = leaves[0].get('text', '') if len(leaves) == 1 and not leaves[0].get('children') else None
        known = (not {'17CMP', 'snapshot'} & (set(missing) | set(unavailable_lists))
                 and raw in codes.get('17CMP', set()))
        ships = rows(tree, 'GoodsShipment')
        root_clear = clear(tree, spec['tree']) and len(ships) == 1
        for si, ship in enumerate(ships or [{}], 1):
            ship_path = f'Declaration/GoodsShipment[{si}]'
            cons = rows(ship, 'Consignment')
            ship_clear = root_clear and clear(ship, ss) and len(cons) == 1
            for ci, con in enumerate(cons or [{}], 1):
                path = ship_path + f'/Consignment[{ci}]/containerIndicator[1]'
                targets = rows(con, 'containerIndicator')
                shape_clear = binding and ship_clear and bool(cons) and clear(con, cs)
                text = targets[0].get('text', '') if len(targets) == 1 else ''
                nonblank = any(ch not in ' \t\r\n' for ch in text)
                status = ('pending' if not shape_clear or not known else
                          'optional' if raw == 'D' else
                          'pending' if raw in {'B', 'C', 'E', 'F'} and targets and not nonblank else
                          'prohibited' if raw in {'B', 'C', 'E', 'F'} else 'required')
                item = condition(path, 'R752LT', status,
                    'Žinomas B/C/E/F papildomas tipas draudžia konteinerio požymį.' if status == 'prohibited' else
                    'Žinomam papildomam tipui, išskyrus B/C/E/F/D, konteinerio požymis būtinas.' if status == 'required' else
                    'D tipui R752 privalomumo nenustato; lauko XSD turinys tikrinamas atskirai.' if status == 'optional' else
                    'R752 reikia tikslaus žinomo17CMP šaltinio ir nedviprasmės struktūros; tuščias draudžiamas laukas nelaikomas panaudotu ar patvirtintai leistinu.')
                if status == 'prohibited' and targets and nonblank:
                    issue(item, 'Pagal R752LT konteinerio požymio deklaruoti negalima.')
                elif status == 'required' and not targets:
                    issue(item, 'Pagal R752LT trūksta privalomo konteinerio požymio elemento.')
                elif status == 'required' and not nonblank:
                    issue(item, 'Pagal R752LT privalomą konteinerio požymį reikia užpildyti.')

    def container_number_requirement():
        """R753p457/direct139: known0/1 only. Missing-source ELSE stays pending."""
        sp = 'Declaration/GoodsShipment[1]'
        cp = sp + '/Consignment[1]'
        ep = cp + '/TransportEquipment[1]'
        ss, cs, source, es, target = (schema(p) for p in
            (sp, cp, cp + '/containerIndicator[1]', ep, ep + '/containerIdentificationNumber[1]'))
        formula = ('IF Consignment.containerIndicator = "0" THEN '
                   'Consignment.TransportEquipment.containerIdentificationNumber cannot be used '
                   'ELSE IF Consignment.containerIndicator = "1" '
                   'at least one Consignment.TransportEquipment.containerIdentificationNumber is required')
        binding = (spec.get('id') == 'ex-ie515-3.10'
                   and ss.get('min') == ss.get('max') == cs.get('min') == cs.get('max') == 1
                   and source.get('min') == 0 and source.get('max') == 1
                   and source.get('source_page') == 133 and source.get('rules') == ['R752LT']
                   and source.get('facets') == {'base': 'boolean', 'pattern': ['0|1']}
                   and es.get('min') == 0 and es.get('max') == 9999
                   and target.get('min') == 0 and target.get('max') == 1
                   and target.get('source_page') == 139 and target.get('rules') == ['R753LT']
                   and target.get('facets') == {'base': 'string', 'maxLength': '17',
                       'pattern': ['[!-~][ -~]{1,}[!-~]|[!-~]{1,2}']}
                   and formula in re.sub(r'\s+', ' ', spec.get('rules', {}).get('R753LT') or ''))

        def clear(n, s):
            allowed = {c['tag']: c for c in s.get('children', [])}
            children = n.get('children', [])
            return (not n.get('text', '') and all(c['tag'] in allowed for c in children)
                    and all(len(rows(n, tag)) <= c['max'] for tag, c in allowed.items())
                    and all(clear(c, allowed[c['tag']]) if allowed[c['tag']].get('children')
                            else not c.get('children') for c in children))

        def nonblank(n):
            return (any(ch not in ' \t\r\n' for ch in n.get('text', ''))
                    or any(nonblank(c) for c in n.get('children', [])))

        from lxml import etree
        native, lock = _container_number_schema()
        ships = rows(tree, 'GoodsShipment')
        root_clear = clear(tree, spec['tree']) and len(ships) == 1
        for si, ship in enumerate(ships or [{}], 1):
            ship_path = f'Declaration/GoodsShipment[{si}]'
            cons = rows(ship, 'Consignment')
            ship_clear = root_clear and clear(ship, ss) and len(cons) == 1
            for ci, con in enumerate(cons or [{}], 1):
                con_path = ship_path + f'/Consignment[{ci}]'
                leaves = rows(con, 'containerIndicator')
                raw = leaves[0].get('text', '') if len(leaves) == 1 and not leaves[0].get('children') else ''
                lexical = re.sub(r'[ \t\r\n]+', ' ', raw).strip(' ')
                mode = lexical if lexical in {'0', '1'} else None
                con_clear = binding and ship_clear and bool(cons) and clear(con, cs)
                equipments = rows(con, 'TransportEquipment')
                witnessed = False
                blank_unknown = False
                for ei, equipment in enumerate(equipments or [{}], 1):
                    path = con_path + f'/TransportEquipment[{ei}]/containerIdentificationNumber[1]'
                    numbers = rows(equipment, 'containerIdentificationNumber')
                    text = numbers[0].get('text', '') if len(numbers) == 1 else ''
                    used = bool(numbers) and nonblank(numbers[0])
                    row_clear = con_clear and (not equipments or clear(equipment, es))
                    blank = bool(equipments) and not nonblank(equipment)
                    blank_unknown |= blank
                    valid = False
                    if row_clear and numbers:
                        try:
                            node = etree.Element('number');node.text = text
                            with lock:
                                valid = native.validate(node)
                        except ValueError:
                            # XML-illegal input is a content error, never a
                            # witness and never an unhandled draft-check error.
                            valid = False
                    witnessed |= row_clear and valid
                    status = ('pending' if not row_clear or mode is None or blank or numbers and not used else
                              'prohibited' if mode == '0' else 'constraint')
                    item = condition(path, 'R753LT', status,
                        'Žinomas konteinerio požymis0 draudžia deklaruotą netuščią konteinerio numerį.' if status == 'prohibited' else
                        'Žinomai1 šakai tikrinamas šis numeris; tinkamas liudytojas atitinka tikrą XSD tipą.' if status == 'constraint' else
                        'R753 reikia žinomo0/1 šaltinio ir aiškios struktūros. Tuščios grupės naudojimas ir šaltinio nebuvimo ELSE neaktyvinti.')
                    if status == 'prohibited' and used:
                        issue(item, 'Pagal R753LT konteinerio numerio deklaruoti negalima, kai požymis0.')
                    if row_clear and mode is not None and numbers and not valid:
                        issue(item, 'Konteinerio numeris neatitinka savo XSD tipo: iki17 simbolių ir nustatytas tekstinis formatas; tai nėra tinkamas R753 liudytojas.')
                if mode != '0':
                    status = ('pending' if not con_clear or mode is None or blank_unknown and not witnessed else 'required')
                    item = condition(con_path + '/TransportEquipment/containerIdentificationNumber', 'R753LT', status,
                        'Žinomas požymis1 reikalauja bent vieno tinkamo konteinerio numerio šiame krovinyje.' if status == 'required' else
                        'R753 kolekcijos išvada pending: nežinomas šaltinis, neaiški struktūra ar nepatvirtintas tuščios grupės naudojimas; ELSE draudimas neaktyvintas.')
                    if status == 'required' and not witnessed:
                        issue(item, 'Pagal R753LT šiame krovinyje trūksta bent vieno tinkamo konteinerio numerio.')

    def tax_payment_prohibition():
        """R686 positive OR only, after the full original CCI exception gate."""
        from decimal import Decimal
        from lxml import etree
        sp0 = 'Declaration/GoodsShipment[1]'
        ip0 = sp0 + '/GoodsItem[1]'
        tp0 = ip0 + '/DutiesAndTaxes[1]'
        op0 = 'Declaration/CustomsOfficeOfPresentation[1]'
        ss, its, tax, proc, request, office, ref, kind, amount, mop = (
            schema(p) for p in (sp0, ip0, tp0, ip0 + '/Procedure[1]',
                ip0 + '/Procedure[1]/requestedProcedure[1]', op0,
                op0 + '/referenceNumber[1]', tp0 + '/taxType[1]',
                tp0 + '/payableTaxAmount[1]', tp0 + '/methodOfPayment[1]'))
        formula = re.sub(r'\s+', ' ', spec.get('rules', {}).get('R686LT', ''))
        positive = ('IF GoodsItem.DutiesAndTaxes.payableTaxAmount = "0" OR '
                    'GoodsItem.Procedure.requestedProcedure starts with "5", "7" OR '
                    'GoodsItem.Procedure.requestedProcedure = "48" THEN '
                    'GoodsItem.DutiesAndTaxes.methodOfPayment cannot be used')
        exception = ('When Declaration.CustomsOfficeOfPresentation.referenceNumber exists '
                     'AND its 1..2 characters <> "LT" (i.e. this is CCI case) then this rule does not '
                     'check methodOfPayment for DutiesAndTaxes, where taxType = "B00", "100" (VAT or excise) '
                     'or exists ccQualifier <> "LT" (other country related duties/taxes).')
        binding = (positive in formula and exception in formula
                   and ss['min'] == ss['max'] == office['min'] == office['max'] == 1
                   and its['min'] == 1 and its['max'] == 999
                   and tax['min'] == 0 and tax['max'] == 99
                   and proc['min'] == proc['max'] == request['min'] == request['max'] == 1
                   and request.get('source_page') == 142 and request.get('codelist') == '446COM'
                   and request.get('facets') == {'base': 'string', 'length': '2'}
                   and ref['min'] == ref['max'] == 1 and ref.get('source_page') == 129
                   and ref.get('codelist') == 'COL' and ref.get('facets') == {'base': 'string', 'length': '8'}
                   and kind['min'] == kind['max'] == amount['min'] == amount['max'] == 1
                   and kind.get('source_page') == amount.get('source_page') == mop.get('source_page') == 148
                   and kind.get('codelist') == '9CMP' and kind.get('facets') == {'base': 'string', 'length': '3'}
                   and amount.get('facets') == {'base': 'decimal', 'totalDigits': '16', 'fractionDigits': '2', 'minInclusive': '0'}
                   and mop['min'] == 0 and mop['max'] == 1 and mop.get('codelist') == '439COM'
                   and mop.get('facets') == {'base': 'string', 'length': '1'}
                   and 'R686LT' in mop.get('rules', []))
        try:
            codes, missing = _available_dated_lists({'COL', '9CMP', '446COM'}, date.today().isoformat())
        except (OSError, sqlite3.Error):
            codes, missing = {}, ['snapshot']
        unavailable = set(missing) | set(unavailable_lists)

        def clear(n, s):
            allowed = {c['tag']: c for c in s['children']}
            children = n.get('children', [])
            return (not n.get('text', '') and all(c['tag'] in allowed for c in children)
                    and all(len(rows(n, tag)) <= c['max'] for tag, c in allowed.items())
                    and all(not c.get('children') for c in children if not allowed[c['tag']]['children']))

        def code(n, tag, ident):
            entries = rows(n, tag)
            raw = entries[0].get('text', '') if len(entries) == 1 and not entries[0].get('children') else None
            return raw if ident not in unavailable and 'snapshot' not in unavailable and raw in codes.get(ident, set()) else None

        offices = rows(tree, 'CustomsOfficeOfPresentation')
        root_clear = binding and clear(tree, spec['tree'])
        office_code = (code(offices[0], 'referenceNumber', 'COL')
                       if root_clear and len(offices) == 1 and clear(offices[0], office) else None)
        ships = rows(tree, 'GoodsShipment')
        for si, shipment in enumerate(ships, 1):
            sp = 'Declaration/GoodsShipment[' + str(si) + ']'
            items = rows(shipment, 'GoodsItem')
            ship_clear = root_clear and len(ships) == 1 and clear(shipment, ss) and 1 <= len(items) <= 999
            for gi, item in enumerate(items, 1):
                ip = sp + '/GoodsItem[' + str(gi) + ']'
                item_clear = ship_clear and clear(item, its)
                procedures = rows(item, 'Procedure')
                requested = (code(procedures[0], 'requestedProcedure', '446COM')
                             if item_clear and len(procedures) == 1 and clear(procedures[0], proc) else None)
                for ti, row in enumerate(rows(item, 'DutiesAndTaxes'), 1):
                    tp = ip + '/DutiesAndTaxes[' + str(ti) + ']'
                    path = tp + '/methodOfPayment[1]'
                    row_clear = item_clear and clear(row, tax)
                    tax_type = code(row, 'taxType', '9CMP') if row_clear else None
                    # The original IE515 profile/XSD has no ccQualifier slot.
                    # A foreign non-VAT/excise row cannot therefore be confirmed
                    # non-exempt. Missing/unknown office is never assumed LT.
                    applicable = row_clear and office_code is not None and office_code.startswith('LT')
                    exempt = (row_clear and office_code is not None and not office_code.startswith('LT')
                              and tax_type in {'B00', '100'})
                    values = rows(row, 'payableTaxAmount')
                    zero = False
                    if row_clear and len(values) == 1 and not values[0].get('children'):
                        native, lock = _payable_tax_amount_schema()
                        n = etree.Element('amount')
                        try:
                            n.text = values[0].get('text', '')
                            with lock:
                                valid = native.validate(n)
                            zero = valid and Decimal(n.text.strip(' \t\r\n')) == 0
                        except ValueError:
                            zero = False
                    witness = zero or requested is not None and (requested.startswith(('5', '7')) or requested == '48')
                    targets = rows(row, 'methodOfPayment')
                    used = len(targets) == 1 and any(not c.isspace() for c in targets[0].get('text', ''))
                    absent = not targets
                    status = ('optional' if exempt else 'prohibited' if applicable and witness and (used or absent) else 'pending')
                    reason = ('CCI pateikimo įstaiga ne LT ir galiojanti šios eilutės PVM/akcizo rūšis: R686 mokėjimo būdo netikrina; tai nėra viso mokesčio tinkamumo patvirtinimas.' if exempt else
                              'Patvirtinta LT pateikimo įstaiga; tos pačios mokesčio eilutės tinkama mokėtina suma yra 0 arba tos pačios prekės galiojanti prašoma procedūra prasideda 5/7 arba lygi48. Mokėjimo būdas nepildomas.' if status == 'prohibited' else
                              'R686 teigiamas draudimas nepatvirtintas: reikia aiškaus taikymo be CCI išimties, vieno patikimo OR liudytojo ir aiškaus lauko naudojimo. Nežinomas ccQualifier, įstaiga ar netinkami duomenys nelaikomi LT/nuliu/false; sudėtingas ELSE ir tuščio lauko politika nevykdomi.')
                    result = condition(path, 'R686LT', status, reason)
                    if status == 'prohibited' and used:
                        issue(result, 'Pagal R686 šios mokesčio eilutės mokėjimo būdo pildyti negalima. ' + reason)

    def additional_procedure_order():
        """Full R1162p507-508/direct142: national firstchar digits go last."""
        sp = 'Declaration/GoodsShipment[1]'
        ip = sp + '/GoodsItem[1]'
        ap = ip + '/AdditionalProcedure[1]'
        ss, its, aps, seqs, codespec = (schema(p) for p in
            (sp, ip, ap, ap + '/sequenceNumber[1]', ap + '/additionalProcedure[1]'))
        formula = ("Elements of 'AdditionalProcedure' collection, where 'additionalProcedure' starts with digit "
                   'should be put at the end of collection.')
        binding = (spec.get('id') == 'ex-ie515-3.10'
                   and ss.get('min') == ss.get('max') == 1
                   and its.get('min') == 1 and its.get('max') == 999
                   and aps.get('min') == 0 and aps.get('max') == 99
                   and [c['tag'] for c in aps.get('children', [])] == ['sequenceNumber', 'additionalProcedure']
                   and seqs.get('min') == seqs.get('max') == 1 and seqs.get('source_page') == 142
                   and seqs.get('facets') == {'base': 'integer', 'totalDigits': '5'}
                   and codespec.get('min') == codespec.get('max') == 1
                   and codespec.get('source_page') == 142 and codespec.get('codelist') == '8CMP'
                   and codespec.get('facets') == {'base': 'string', 'length': '3'}
                   and codespec.get('rules') == ['R1162LT']
                   and formula in re.sub(r'\s+', ' ', spec.get('rules', {}).get('R1162LT') or ''))
        try:
            codes, missing = _available_dated_lists({'8CMP'}, date.today().isoformat())
        except (OSError, sqlite3.Error):
            codes, missing = {}, {'8CMP'}
        blocked = set(missing) | set(unavailable_lists)

        def clear(n, s):
            allowed = {c['tag']: c for c in s.get('children', [])}
            children = n.get('children', [])
            return (not n.get('text', '') and all(c['tag'] in allowed for c in children)
                    and all(len(rows(n, tag)) <= c['max'] for tag, c in allowed.items())
                    and all(not c.get('children') for c in children
                            if not allowed[c['tag']].get('children')))

        ships = rows(tree, 'GoodsShipment')
        root_clear = clear(tree, spec['tree']) and len(ships) == 1
        for si, ship in enumerate(ships, 1):
            ship_path = f'Declaration/GoodsShipment[{si}]'
            items = rows(ship, 'GoodsItem')
            ship_clear = root_clear and clear(ship, ss) and 1 <= len(items) <= 999
            for ii, item in enumerate(items, 1):
                item_path = ship_path + f'/GoodsItem[{ii}]'
                procedures = rows(item, 'AdditionalProcedure')
                collection_clear = binding and ship_clear and clear(item, its)
                kinds = []
                for procedure in procedures:
                    leaves = rows(procedure, 'additionalProcedure')
                    raw = leaves[0].get('text', '') if len(leaves) == 1 and not leaves[0].get('children') else ''
                    valid = (collection_clear and clear(procedure, aps)
                             and not {'8CMP', 'snapshot'} & blocked
                             and len(raw) == 3 and raw in codes.get('8CMP', set()))
                    kinds.append('national' if valid and '0' <= raw[0] <= '9' else
                                 'eu' if valid and 'A' <= raw[0] <= 'Z' else None)
                for pi, kind in enumerate(kinds):
                    path = item_path + f'/AdditionalProcedure[{pi + 1}]/additionalProcedure[1]'
                    later_eu = [j for j in range(pi + 1, len(kinds)) if kinds[j] == 'eu']
                    uncertain_tail = any(k is None for k in kinds[pi + 1:])
                    status = ('pending' if kind is None else 'optional' if kind == 'eu' else
                              'constraint' if later_eu or not uncertain_tail else 'pending')
                    item = condition(path, 'R1162LT', status,
                        'Žinomas nacionalinis8CMP kodas turi būti po visų ES raidinių kodų šios prekės kolekcijoje; tvarka tikrinama, nekeičiama.' if status == 'constraint' else
                        'Žinomas ES raidinis kodas; nacionalinių kodų galo sąlyga vertinama atskiroms nacionalinėms eilutėms.' if status == 'optional' else
                        'R1162 eiliškumui reikia tikslaus aktyvaus8CMP kodo ir aiškios struktūros; nežinoma vėlesnė eilutė nėra patvirtinta nacionalinio kodo pabaiga.')
                    if status == 'constraint' and later_eu:
                        witness = item_path + f'/AdditionalProcedure[{later_eu[0] + 1}]/additionalProcedure[1]'
                        issue(item, 'Nacionalinis papildomos procedūros kodas pateiktas prieš vėlesnį ES raidinį kodą (' + witness + '); pagal R1162LT jis turi būti kolekcijos gale.')

    def delivery_terms_prohibition():
        """OriginalR745p454/direct132: positive and proven-false predicates; no required ELSE."""
        sp0 = 'Declaration/GoodsShipment[1]'
        ip0 = sp0 + '/GoodsItem[1]'
        pp0 = ip0 + '/Procedure[1]'
        ss, its, ps, ts = (schema(p) for p in (sp0, ip0, pp0, sp0 + '/DeliveryTerms[1]'))
        formula = ('IF Declaration.additionalDeclarationType = "B", "C", "E", "F" OR '
                   'Declaration.declarationType = "CO" AND exists GoodsItem.Procedure.requestedProcedure = "76", "77" '
                   'THEN Declaration.GoodsShipment.DeliveryTerms cannot be used')
        binding = (spec.get('id') == 'ex-ie515-3.10'
                   # The original direct group p132 and full rule p454 are
                   # explicit bindings: this profile omits both catalog and
                   # group rule metadata. Do not invent them in the profile.
                   and (spec.get('rules', {}).get('R745LT') is None or
                        formula in re.sub(r'\s+', ' ', spec['rules']['R745LT']))
                   and ss.get('min') == ss.get('max') == 1
                   and its.get('min') == 1 and its.get('max') == 999
                   and ps.get('min') == ps.get('max') == 1
                   and ts.get('min') == 0 and ts.get('max') == 1
                   and [s['tag'] for s in ts['children']] ==
                       ['incotermCode', 'unLocode', 'country', 'location', 'text']
                   and ts['children'][0].get('source_page') == 132
                   and ts['children'][0].get('codelist') == '436COM'
                   and ts['children'][0].get('facets') == {'base': 'string', 'length': '3'})
        try:
            codes, missing = _available_dated_lists({'17CMP', '426COM', '446COM'}, date.today().isoformat())
        except (OSError, sqlite3.Error):
            codes, missing = {}, ['snapshot']
        combination_messages = {
            (('R971LT',), 'Procedūra nesuderinama su deklaracijos tipu ir papildomu tipu (30LT).'),
            (('R1163LT',), 'Ankstesnė procedūra nesuderinama su šios prekės prašoma procedūra (20LT).'),
        }
        source_invalid = {i['path'] for i in existing_issues
                          if (tuple(i.get('rules', [])), i.get('message')) not in combination_messages}

        def code(node, parent, tag, ident, facets, page):
            path = parent + '/' + tag + '[1]'
            s, leaves = schema(path), rows(node, tag)
            if (s.get('min') != 1 or s.get('max') != 1
                    or s.get('source_page') != page or s.get('codelist') != ident
                    or s.get('facets') != facets or len(leaves) != 1
                    or leaves[0].get('children') or path in source_invalid
                    or parent + '/' + tag in source_invalid
                    or {ident, 'snapshot'} & (set(missing) | set(unavailable_lists))):
                return None
            raw = leaves[0].get('text', '')
            return raw if raw in codes.get(ident, set()) else None

        root_clear = not tree.get('text') and 'Declaration' not in invalid
        ad = code(tree, 'Declaration', 'additionalDeclarationType', '17CMP',
                  {'base': 'string', 'length': '1'}, 124) if root_clear else None
        dt = code(tree, 'Declaration', 'declarationType', '426COM',
                  {'base': 'string', 'maxLength': '5'}, 124) if root_clear else None
        witnesses = ['Declaration/additionalDeclarationType[1]'] if ad in {'B', 'C', 'E', 'F'} else []
        ships = rows(tree, 'GoodsShipment')
        for i, ship in enumerate(ships or [{}], 1):
            sp = 'Declaration/GoodsShipment[' + str(i) + ']'
            ship_clear = (root_clear and bool(ships) and len(ships) == 1 and not ship.get('text')
                          and all(c['tag'] in {s['tag'] for s in ss['children']} for c in ship.get('children', []))
                          and sp not in invalid and 'Declaration/GoodsShipment' not in invalid)
            current = list(witnesses)
            items = rows(ship, 'GoodsItem')
            co_all_non_warehouse = ship_clear and 0 < len(items) <= 999
            if dt == 'CO' and ship_clear and 0 < len(items) <= 999:
                for j, item in enumerate(items, 1):
                    ip = sp + '/GoodsItem[' + str(j) + ']'
                    groups = rows(item, 'Procedure')
                    pp = ip + '/Procedure[1]'
                    clear = (not item.get('text') and len(groups) == 1 and not groups[0].get('text')
                             and all(c['tag'] in {s['tag'] for s in its['children']} for c in item.get('children', []))
                             and all(c['tag'] in {s['tag'] for s in ps['children']} for c in groups[0].get('children', []))
                             and ip not in invalid and sp + '/GoodsItem' not in invalid
                             and pp not in invalid and ip + '/Procedure' not in invalid)
                    raw = code(groups[0], pp, 'requestedProcedure', '446COM',
                               {'base': 'string', 'length': '2'}, 142) if clear else None
                    if raw is None or raw in {'76', '77'}:
                        co_all_non_warehouse = False
                    if raw in {'76', '77'}:
                        current.append('Declaration/declarationType[1] AND ' + pp + '/requestedProcedure[1]')
            predicate_false = (ad is not None and ad not in {'B', 'C', 'E', 'F'}
                               and dt is not None and (dt != 'CO' or co_all_non_warehouse))
            groups = rows(ship, 'DeliveryTerms')
            for k, terms in enumerate(groups or [{}], 1):
                path = sp + '/DeliveryTerms[' + str(k) + ']'
                fields = terms.get('children', [])
                tags = [c['tag'] for c in fields]
                clear = (ship_clear and len(groups) <= 1 and not terms.get('text')
                         and len(tags) == len(set(tags))
                         and set(tags) <= {s['tag'] for s in ts['children']}
                         and all(not c.get('children') for c in fields))
                used = any(any(not ch.isspace() for ch in c.get('text', '')) for c in fields)
                status = ('prohibited' if binding and current and clear and (used or not groups) else
                          'optional' if binding and predicate_false and clear else 'pending')
                result = condition(path, 'R745LT', status,
                    'Aiškus teigiamas R745LT liudytojas draudžia pristatymo sąlygų grupę: ' + ', '.join(current) + '.'
                    if status == 'prohibited' else
                    'Pagal žinomus galiojančius kodus R745LT draudimo sąlyga netenkinama. Pristatymo grupę galima naudoti; jos privalomumas iš šios taisyklės neatsiranda. Įvestiems grupės laukams atskirai taikoma R746LT.'
                    if status == 'optional' else
                    'R745LT draudimo sąlyga nepatvirtinta ir nepaneigta: reikia galiojančių šaltinių, aiškios grupės struktūros ir, CO atveju, visų susijusių prašomų procedūrų. Nežinomi duomenys nėra neigiama sąlyga; privalomumas nekuriamas.')
                if status == 'prohibited' and used:
                    issue(result, 'Pagal R745LT šios pristatymo sąlygų grupės naudoti negalima.')

    def transaction_common_positive_prohibition():
        """R736p450451 common positive OR only; no date/ELSE activation."""
        sp0 = 'Declaration/GoodsShipment[1]'
        ip0 = sp0 + '/GoodsItem[1]'
        pp0 = ip0 + '/Procedure[1]'
        ss, its, ps = (schema(p) for p in (sp0, ip0, pp0))
        source_type = 'Declaration/additionalDeclarationType[1]'
        branch = ('IF Declaration.additionalDeclarationType = "B", "C", "E", "F" OR '
                  'exists GoodsItem.Procedure.requestedProcedure = "76", "77" OR '
                  'exists GoodsItem.Procedure.previousProcedure = "76", "77" THEN')
        text = re.sub(r'\s+', ' ', spec.get('rules', {}).get('R736LT', '').split('//')[0])
        binding = (ss.get('min') == ss.get('max') == 1
                   and its.get('min') == 1 and its.get('max') == 999
                   and ps.get('min') == ps.get('max') == 1
                   and text.count(branch) == 2
                   and 'THEN Declaration.GoodsShipment.GoodsItem.natureOfTransaction cannot be used IF' in text
                   and branch + ' Declaration.GoodsShipment.natureOfTransaction, Declaration.GoodsShipment.GoodsItem.natureOfTransaction cannot be used' in text)
        for path, page in [(sp0 + '/natureOfTransaction[1]', 129), (ip0 + '/natureOfTransaction[1]', 141)]:
            s = schema(path)
            binding = (binding and s.get('min') == 0 and s.get('max') == 1
                       and s.get('source_page') == page and s.get('codelist') == '7CMP'
                       and s.get('facets') == {'base': 'string', 'maxLength': '2'}
                       and 'R736LT' in s.get('rules', []))
        try:
            codes, missing = _available_dated_lists({'17CMP', '445COM', '446COM'}, date.today().isoformat())
        except (OSError, sqlite3.Error):
            codes, missing = {}, ['snapshot']

        # A separate combination-rule failure does not make the exact member
        # of this source's own list unknown. Keep its diagnostic untouched.
        combination_messages = {
            ('R971LT', 'Procedūra nesuderinama su deklaracijos tipu ir papildomu tipu (30LT).'),
            ('R1163LT', 'Ankstesnė procedūra nesuderinama su šios prekės prašoma procedūra (20LT).'),
        }
        source_invalid = {i['path'] for i in existing_issues
                          if (tuple(i.get('rules', [])), i.get('message')) not in
                          {( (rule,), message) for rule, message in combination_messages}}

        def code(node, parent, tag, ident, length, page):
            path = parent + '/' + tag + '[1]'
            s, leaves = schema(path), rows(node, tag)
            if (s.get('min') != 1 or s.get('max') != 1
                    or s.get('source_page') != page or s.get('codelist') != ident
                    or s.get('facets') != {'base': 'string', 'length': str(length)}
                    or len(leaves) != 1 or leaves[0].get('children')
                    or path in source_invalid or parent + '/' + tag in source_invalid
                    or {ident, 'snapshot'} & (set(missing) | set(unavailable_lists))):
                return None
            raw = leaves[0].get('text', '')
            return raw if len(raw) == length and raw in codes.get(ident, set()) else None

        root_clear = not tree.get('text') and 'Declaration' not in invalid
        ad = code(tree, 'Declaration', 'additionalDeclarationType', '17CMP', 1, 124) if root_clear else None
        witnesses = [source_type] if ad in {'B', 'C', 'E', 'F'} else []
        ships = rows(tree, 'GoodsShipment')
        for i, ship in enumerate(ships, 1):
            sp = 'Declaration/GoodsShipment[' + str(i) + ']'
            ship_clear = (root_clear and len(ships) == 1 and not ship.get('text')
                          and all(c['tag'] in {s['tag'] for s in ss['children']} for c in ship.get('children', []))
                          and sp not in invalid and 'Declaration/GoodsShipment' not in invalid)
            items = rows(ship, 'GoodsItem')
            for j, item in enumerate(items, 1):
                ip = sp + '/GoodsItem[' + str(j) + ']'
                item_clear = (ship_clear and len(items) <= 999 and not item.get('text')
                              and all(c['tag'] in {s['tag'] for s in its['children']} for c in item.get('children', []))
                              and ip not in invalid and sp + '/GoodsItem' not in invalid)
                groups = rows(item, 'Procedure')
                pp = ip + '/Procedure[1]'
                clear = (item_clear and len(groups) == 1 and not groups[0].get('text')
                         and all(c['tag'] in {s['tag'] for s in ps['children']} for c in groups[0].get('children', []))
                         and pp not in invalid and ip + '/Procedure' not in invalid)
                if clear:
                    for tag, ident in [('requestedProcedure', '446COM'), ('previousProcedure', '445COM')]:
                        raw = code(groups[0], pp, tag, ident, 2, 142)
                        if raw in {'76', '77'}:
                            witnesses.append(pp + '/' + tag + '[1]')
        positive = binding and bool(witnesses)

        shipment_binding = (binding and
                            'ELSE IF Declaration.GoodsShipment.natureOfTransaction is used THEN Declaration.GoodsShipment.GoodsItem.natureOfTransaction cannot be used (on any item)' in text)
        try:
            transaction_codes, transaction_missing = _available_dated_lists({'7CMP'}, date.today().isoformat())
        except (OSError, sqlite3.Error):
            transaction_codes, transaction_missing = {}, ['snapshot']

        def shipment_use(ship, parent, clear):
            leaves = rows(ship, 'natureOfTransaction')
            path = parent + '/natureOfTransaction[1]'
            return (shipment_binding and clear and len(leaves) == 1
                    and not leaves[0].get('children')
                    and path not in invalid and parent + '/natureOfTransaction' not in invalid
                    and not {'7CMP', 'snapshot'} & (set(transaction_missing) | set(unavailable_lists))
                    and 0 < len(leaves[0].get('text', '')) <= 2
                    and leaves[0].get('text', '') in transaction_codes.get('7CMP', set()))

        def target(node, parent, clear, shipment_known=False):
            leaves = rows(node, 'natureOfTransaction')
            for k, leaf in enumerate(leaves or [{}], 1):
                path = parent + '/natureOfTransaction[' + str(k) + ']'
                used = bool(leaves) and any(not c.isspace() for c in leaf.get('text', ''))
                absent = not leaves
                status = ('prohibited' if (positive or shipment_known) and clear and len(leaves) <= 1
                          and not leaf.get('children') and (used or absent) else 'pending')
                result = condition(path, 'R736LT', status,
                                   'Aiškus teigiamas R736LT liudytojas draudžia operacijos pobūdį siuntoje ir prekėse: ' + ', '.join(witnesses) + '.'
                                   if status == 'prohibited' else
                                   'Bendrai R736LT daliai reikia bent vieno aiškaus galiojančio B/C/E/F arba 76/77 liudytojo ir aiškaus lauko naudojimo. Be liudytojo datos ar ELSE šaka nepasirenkama.')
                if shipment_known and not positive and status == 'prohibited':
                    result['reason'] = ('Aiškus tikslus galiojantis siuntos 7CMP operacijos pobūdis draudžia '
                                        'šio lauko naudojimą visose prekėse pagal bendrą R736LT išvadą.')
                if status == 'prohibited' and used:
                    issue(result, 'Pagal bendrą teigiamą R736LT sąlygą šio operacijos pobūdžio lauko pildyti negalima.'
                          if positive else 'Kai operacijos pobūdis aiškiai naudojamas siuntoje, prekės lygiu šio lauko pildyti negalima (R736LT).')

        for i, ship in enumerate(ships or [{}], 1):
            sp = 'Declaration/GoodsShipment[' + str(i) + ']'
            clear_ship = (root_clear and bool(ships) and len(ships) == 1 and not ship.get('text')
                          and all(c['tag'] in {s['tag'] for s in ss['children']} for c in ship.get('children', []))
                          and sp not in invalid and 'Declaration/GoodsShipment' not in invalid)
            target(ship, sp, clear_ship)
            known_shipment = shipment_use(ship, sp, clear_ship)
            items = rows(ship, 'GoodsItem')
            for j, item in enumerate(items or [{}], 1):
                ip = sp + '/GoodsItem[' + str(j) + ']'
                clear_item = (clear_ship and bool(items) and len(items) <= 999 and not item.get('text')
                              and all(c['tag'] in {s['tag'] for s in its['children']} for c in item.get('children', []))
                              and ip not in invalid and sp + '/GoodsItem' not in invalid)
                target(item, ip, clear_item, known_shipment)


    def presentation_office_role():
        """Original R1030 p500 bound to the existing IE515 p129 field."""
        parent = 'Declaration/CustomsOfficeOfPresentation[1]'
        target = parent + '/referenceNumber[1]'
        ps, rs = schema(parent), schema(target)
        binding = (ps.get('min') == ps.get('max') == 1
                   and rs.get('min') == rs.get('max') == 1
                   and rs.get('source_page') == 129 and rs.get('codelist') == 'COL'
                   and rs.get('facets') == {'base': 'string', 'length': '8'}
                   and 'R1030LT' in rs.get('description', ''))
        codes, missing = _available_dated_lists({'COL'}, date.today().isoformat())
        available = not {'COL', 'snapshot'} & (set(missing) | set(unavailable_lists))
        groups = rows(tree, 'CustomsOfficeOfPresentation')
        for i, group in enumerate(groups or [{}], 1):
            pp = 'Declaration/CustomsOfficeOfPresentation[' + str(i) + ']'
            leaves = rows(group, 'referenceNumber')
            clear = (binding and available and len(groups) == 1 and not group.get('text')
                     and set(c['tag'] for c in group.get('children', [])) <= {'referenceNumber'}
                     and pp not in invalid and 'Declaration/CustomsOfficeOfPresentation' not in invalid)
            for j, entry in enumerate(leaves or [{}], 1):
                path = pp + '/referenceNumber[' + str(j) + ']'
                raw = entry.get('text', '')
                known = (clear and len(leaves) == 1 and not entry.get('children')
                         and path not in invalid and pp + '/referenceNumber' not in invalid
                         and len(raw) == 8 and raw in codes.get('COL', set()))
                state = 'unknown'
                if known:
                    state = (_r969_presentation_role(raw, date.today().isoformat(), unavailable_lists)
                             if raw.startswith('LT') else
                             _r1030_foreign_office(raw, date.today().isoformat(), unavailable_lists))
                status = 'constraint' if state in {'present', 'absent'} else 'pending'
                item = condition(path, 'R1030LT', status,
                                 'Esamas LT pateikimo muitinės kodas turi turėti 94LT code1/code2=9PI ryšį; esamas ne LT kodas turi būti taikomame 520COM kodų rinkinyje. Tik šio ryšio atitiktis, ne teisių ar visos deklaracijos patvirtinimas.'
                                 if status == 'constraint' else
                                 'R1030LT reikia vieno galiojančio raw COL pateikimo kodo ir taikomų šakos duomenų: LT 94LT/56, ne LT 520COM. Trūkstami, netaikomi, neaiškūs ar dubliuoti duomenys lieka pending ir nepasirenka ELSE.')
                if state == 'absent':
                    issue(item, 'R1030LT pateikimo muitinės LT kodui neįrodytas privalomas 9PI vaidmuo taikomame vientisame vaidmenų rinkinyje arba ne LT kodo nėra taikomame vientisame 520COM rinkinyje.')


    def location_office_presentation_country():
        """R1034 p501: known presentation office controls existing location prefix.

        No existence/group choice, trim, country equality or R1035 exit policy.
        Catalog omission is bound by direct p136 description and original XSD.
        """
        presentation = 'Declaration/CustomsOfficeOfPresentation[1]'
        control = presentation + '/referenceNumber[1]'
        ship = 'Declaration/GoodsShipment[1]'
        con = ship + '/Consignment[1]'
        loc = con + '/LocationOfGoods[1]'
        office = loc + '/CustomsOffice[1]'
        target = office + '/referenceNumber[1]'
        ps, cs, ls, os, rs = (schema(p) for p in (presentation, control, loc, office, target))
        binding = (ps.get('min') == ps.get('max') == 1
                   and cs.get('min') == cs.get('max') == 1
                   and cs.get('source_page') == 129 and cs.get('codelist') == 'COL'
                   and cs.get('facets') == {'base': 'string', 'length': '8'}
                   and all(schema(p).get('min') == schema(p).get('max') == 1 for p in (ship, con))
                   and ls.get('min') == os.get('min') == 0 and ls.get('max') == os.get('max') == 1
                   and rs.get('min') == rs.get('max') == 1
                   and rs.get('source_page') == 136 and rs.get('codelist') == 'COL'
                   and rs.get('facets') == {'base': 'string', 'length': '8'}
                   and 'R1034LT' in rs.get('description', ''))
        codes, missing = _available_dated_lists({'COL'}, date.today().isoformat())
        available = not {'COL', 'snapshot'} & (set(missing) | set(unavailable_lists))
        groups = rows(tree, 'CustomsOfficeOfPresentation')
        refs = rows(groups[0], 'referenceNumber') if len(groups) == 1 else []
        raw = refs[0].get('text', '') if len(refs) == 1 else None
        known_control = (binding and available and len(groups) == len(refs) == 1
                         and not groups[0].get('text') and not refs[0].get('children')
                         and set(c['tag'] for c in groups[0].get('children', [])) <= {'referenceNumber'}
                         and all(p not in invalid for p in (presentation, control,
                             'Declaration/CustomsOfficeOfPresentation',
                             presentation + '/referenceNumber'))
                         and raw in codes.get('COL', set()) and len(raw) == 8)

        def walk(node, parent, tags, clear):
            tag, *rest = tags
            entries = rows(node, tag)
            for i, entry in enumerate(entries or [{}], 1):
                path = parent + '/' + tag + '[' + str(i) + ']'
                unambiguous = (clear and len(entries) == 1 and path not in invalid
                               and parent + '/' + tag not in invalid)
                if rest:
                    yield from walk(entry, path, rest, unambiguous and not entry.get('text', ''))
                else:
                    yield path, entry, unambiguous

        for path, entry, clear in walk(tree, 'Declaration',
                ['GoodsShipment', 'Consignment', 'LocationOfGoods', 'CustomsOffice', 'referenceNumber'], True):
            value = entry.get('text', '')
            known_target = (binding and available and clear and not entry.get('children')
                            and len(value) == 8 and value in codes.get('COL', set()))
            status = 'constraint' if known_control and known_target else 'pending'
            item = condition(path, 'R1034LT', status,
                             'Kai pateikimo muitinės kodas prasideda LT, esamas vietos muitinės kodas turi prasidėti LT ir negali prasidėti LT00; kai pateikimo kodas ne LT, vietos kodas negali prasidėti LT. Tikrinami tik šie prefiksai; ne abiejų užsienio šalių lygybė ar grupių naudojimas.'
                             if status == 'constraint' else
                             'R1034LT reikia vieno esamo galiojančio COL pateikimo kodo ir aiškaus esamo vietos kodo. Trūkstami, tušti, netinkami ar dubliuoti duomenys nepasirenka ELSE ir lieka pending; kitos buvimo bei grupių naudojimo taisyklės išlieka atskiros.')
            if status == 'constraint':
                valid = (value.startswith('LT') and not value.startswith('LT00')
                         if raw.startswith('LT') else not value.startswith('LT'))
                if not valid:
                    issue(item, 'R1034LT vietos muitinės kodo prefiksas neatitinka pateikimo muitinės LT / ne LT šakos arba yra draudžiamas LT00 prefiksas.')



    def authorisation_levels():
        """R614's explicit type/reference pair across levels and >=2 items.

        Raw xs:string identity only; MLS validity and holder rights are separate.
        The one-item all-item repetition boundary is not inferred from R1037.
        """
        root_path = 'Declaration/Authorisation[1]'
        item_path = 'Declaration/GoodsShipment[1]/GoodsItem[1]/Authorisation[1]'

        def pinned(path, code, type_page, reference_page):
            group = schema(path)
            ts, rs = schema(path + '/type[1]'), schema(path + '/referenceNumber[1]')
            return (group.get('min') == 0 and group.get('max') == 9
                    and ts.get('min') == ts.get('max') == rs.get('min') == rs.get('max') == 1
                    and ts.get('source_page') == type_page and rs.get('source_page') == reference_page
                    and ts.get('codelist') == code and ts.get('facets') == {'base': 'string', 'maxLength': '4'}
                    and rs.get('facets') == {'base': 'string', 'maxLength': '35', 'pattern': ['[ -~]{1,35}']})

        binding = (pinned(root_path, '412COM', 125, 125)
                   and pinned(item_path, '486COM', 145, 146)
                   and 'R614LT' in schema(item_path).get('rules', [])
                   and schema('Declaration/GoodsShipment[1]').get('min') == 1
                   and schema('Declaration/GoodsShipment[1]').get('max') == 1
                   and schema('Declaration/GoodsShipment[1]/GoodsItem[1]').get('min') == 1
                   and schema('Declaration/GoodsShipment[1]/GoodsItem[1]').get('max') == 999)
        codes, missing = _available_dated_lists({'412COM', '486COM'}, date.today().isoformat())

        def entries(parent, path, code):
            documents = rows(parent, 'Authorisation')
            result = []
            for i, doc in enumerate(documents, 1):
                pp = path + f'/Authorisation[{i}]'
                types, references = rows(doc, 'type'), rows(doc, 'referenceNumber')
                key = None
                if (len(documents) <= 9 and not doc.get('text', '')
                        and set(n['tag'] for n in doc.get('children', []))
                        <= {'sequenceNumber', 'type', 'referenceNumber', 'holderOfAuthorisation'}
                        and len(types) == len(references) == 1
                        and not types[0].get('children') and not references[0].get('children')):
                    t, r = types[0].get('text', ''), references[0].get('text', '')
                    if (t in codes.get(code, set()) and len(t) <= 4
                            and code not in missing and code not in unavailable_lists
                            and 'snapshot' not in unavailable_lists and r.strip()
                            and re.fullmatch(r'[ -~]{1,35}', r)
                            and not any(p in invalid for p in [pp + '/type', pp + '/type[1]',
                                                              pp + '/referenceNumber', pp + '/referenceNumber[1]'])):
                        key = (t, r)  # No trim/case folding of either identity part.
                result.append((pp, key))
            return result

        common = entries(tree, 'Declaration', '412COM')
        common_keys = {key: path for path, key in common if key is not None}
        common_unknown = any(key is None for _, key in common)
        shipments = rows(tree, 'GoodsShipment')
        for si, shipment in enumerate(shipments, 1):
            sp = f'Declaration/GoodsShipment[{si}]'
            goods = rows(shipment, 'GoodsItem')
            item_entries = [entries(item, sp + f'/GoodsItem[{gi}]', '486COM')
                            for gi, item in enumerate(goods, 1)]
            keys = [{key for _, key in es if key is not None} for es in item_entries]
            unknown = [any(key is None for _, key in es) for es in item_entries]
            shared = set.intersection(*keys) if len(keys) >= 2 else set()
            structure = binding and len(shipments) == 1 and 1 <= len(goods) <= 999
            for es in item_entries:
                for path, key in es:
                    matches = common_keys.get(key) if key is not None else None
                    repeated = key in shared if key is not None else False
                    possible_shared = (len(keys) == 1 or all(key in ks or u for ks, u in zip(keys, unknown)))
                    uncertain = (not structure or key is None or
                                 not matches and not repeated and (common_unknown or possible_shared))
                    item = condition(path + '/referenceNumber[1]', 'R614LT',
                                     'pending' if uncertain else 'constraint',
                                     'Tas pats originalus leidimo rūšies ir numerio derinys negali būti deklaracijos ir prekės lygiuose ar kartotis visose bent dviejose prekėse. Eilės numeris ir leidimo turėtojas šios tapatybės nekeičia; duomenys automatiškai neperkeliami.' if not uncertain else
                                     'R614LT palyginimui reikia originalių ryšių ir aiškių rūšies/numerio porų; trūkstami, tušti, netinkami ar dubliuoti raktų laukai nėra žinoma leidimo tapatybė. Vienos prekės visų prekių kartojimo riba ir nepatikslintos kitos eilutės lieka pending.')
                    if not uncertain and matches:
                        issue(item, 'Šis leidimo rūšies ir numerio derinys jau yra deklaracijos lygyje: ' + matches + '. R614LT neleidžia kartoti jo prie prekės.')
                    elif not uncertain and repeated:
                        issue(item, 'Tas pats leidimo rūšies ir numerio derinys kartojasi visose ' + str(len(goods)) + ' prekėse; R614LT numato deklaracijos lygį. Nieko automatiškai neperkeliama.')

    def representative_declarant_identifiers():
        """R675's two direct xs:string values, not an EORI identity comparator.

        IEH*/IE4* exceptions do not apply to this IE515 profile. No trimming,
        case folding, external validity check or optional group-use decision.
        """
        representatives = rows(tree, 'Representative')
        if not representatives:
            return
        declarants = rows(tree, 'Declarant')
        pattern = r'[A-Z]{2}[!-~]{1,15}'

        def pinned(tag, page, minimum):
            parent = schema('Declaration/' + tag + '[1]')
            identifier = schema('Declaration/' + tag + '[1]/identificationNumber[1]')
            return (parent.get('min') == minimum and parent.get('max') == 1
                    and identifier.get('min') == identifier.get('max') == 1
                    and identifier.get('source_page') == page
                    and identifier.get('facets') == {'base': 'string', 'maxLength': '17', 'pattern': [pattern]}
                    and (tag != 'Representative' or 'R675LT' in identifier.get('rules', [])))

        def raw_identifier(parent, path):
            entries = rows(parent, 'identificationNumber')
            if len(entries) != 1 or entries[0].get('children') or parent.get('text', ''):
                return None
            raw = entries[0].get('text', '')
            if (re.fullmatch(pattern, raw) is None
                    or path + '/identificationNumber[1]' in invalid
                    or path + '/identificationNumber' in invalid):
                return None
            return raw

        binding = pinned('Declarant', 127, 1) and pinned('Representative', 128, 0)
        declarant = (raw_identifier(declarants[0], 'Declaration/Declarant[1]')
                     if len(declarants) == 1 else None)
        for ri, representative in enumerate(representatives, 1):
            parent = f'Declaration/Representative[{ri}]'
            value = raw_identifier(representative, parent) if len(representatives) == 1 else None
            ready = binding and declarant is not None and value is not None
            for ii, _ in enumerate(rows(representative, 'identificationNumber') or [{}], 1):
                item = condition(parent + f'/identificationNumber[{ii}]', 'R675LT',
                                 'constraint' if ready else 'pending',
                                 'Representative ir Declarant identificationNumber originalios XML reikšmės negali tiksliai sutapti. EORI galiojimas MPR ir BAP atstovavimo teisės tikrinami atskirai.' if ready else
                                 'R675LT palyginimui reikia abiejų originalių vienintelių sintaksiškai tinkamų identifikatorių ir vienintelių tėvų; trūkstami, tušti, netinkami ar dubliuoti duomenys nėra žinomos lygios ar nelygios reikšmės.')
                if ready and value == declarant:
                    issue(item, 'Atstovo identifikatorius tiksliai sutampa su deklaranto identifikatoriumi; R675LT to neleidžia. Reikšmės automatiškai nekeičiamos.')

    def representative_status():
        """Direct p.128/483 status restriction, separate from representation rights.

        Only original raw singleton values and the existing classifier day are
        used. Missing reference nodes select the explicit ELSE; blank/invalid
        or repeated nodes never stand in for absence. No group-use policy.
        """
        representatives = rows(tree, 'Representative')
        if not representatives:
            return  # Optional parent absence never creates a required status.
        rp = 'Declaration/Representative[1]'
        op = 'Declaration/CustomsOfficeOfPresentation[1]'
        rs, ss, os, ref = (schema(p) for p in (rp, rp + '/status[1]', op, op + '/referenceNumber[1]'))
        pinned = (rs.get('min') == 0 and rs.get('max') == 1 and rs.get('source_page') == 128
                  and ss.get('min') == ss.get('max') == 1 and ss.get('source_page') == 128
                  and ss.get('rules') == ['R972LT'] and ss.get('codelist') == '450COM'
                  and ss.get('facets') == {'base': 'string', 'length': '1'}
                  and os.get('min') == os.get('max') == 1
                  and ref.get('min') == ref.get('max') == 1 and ref.get('source_page') == 129
                  and ref.get('codelist') == 'COL'
                  and ref.get('facets') == {'base': 'string', 'length': '8'})
        codes, missing = _available_dated_lists({'450COM', 'COL'}, date.today().isoformat())
        offices = rows(tree, 'CustomsOfficeOfPresentation')
        branch = 'unknown'
        if not offices:
            branch = 'else'
        elif len(offices) == 1 and not offices[0].get('text', ''):
            references = rows(offices[0], 'referenceNumber')
            if set(c['tag'] for c in offices[0].get('children', [])) <= {'referenceNumber'}:
                if not references:
                    branch = 'else'
                elif len(references) == 1 and not references[0].get('children'):
                    raw = references[0].get('text', '')
                    path = op + '/referenceNumber[1]'
                    if (len(raw) == 8 and raw == raw.strip() and raw in codes.get('COL', set())
                            and 'COL' not in missing and 'COL' not in unavailable_lists
                            and 'snapshot' not in unavailable_lists
                            and path not in invalid and op + '/referenceNumber' not in invalid):
                        branch = 'else' if raw[:2] == 'LT' else 'foreign'
        for ri, representative in enumerate(representatives, 1):
            parent = f'Declaration/Representative[{ri}]'
            entries = rows(representative, 'status')
            shape = (len(representatives) == 1 and not representative.get('text', '')
                     and set(c['tag'] for c in representative.get('children', []))
                     <= {'identificationNumber', 'status', 'ContactPerson'})
            for si, entry in enumerate(entries or [{}], 1):
                path = parent + f'/status[{si}]'
                raw = entry.get('text', '')
                known_status = (len(entries) == 1 and not entry.get('children') and len(raw) == 1
                                and raw == raw.strip() and raw in codes.get('450COM', set())
                                and '450COM' not in missing and '450COM' not in unavailable_lists
                                and 'snapshot' not in unavailable_lists
                                and path not in invalid and parent + '/status' not in invalid)
                ready = pinned and shape and known_status and branch != 'unknown'
                reason = ('Kai pateikimo įstaigos kodo pirmi du simboliai nėra LT, R972LT leidžia tik statusą 2.'
                          if branch == 'foreign' else
                          'Kai pateikimo įstaigos nuorodos mazgo nėra arba galiojantis kodas prasideda LT, R972LT leidžia statusą 2 arba 3.')
                item = condition(path, 'R972LT', 'constraint' if ready else 'pending', reason if ready else
                                 'R972LT šakai reikia originalaus ryšio, vienintelio galiojančio nepakeisto statuso ir aiškios pateikimo įstaigos nuorodos būsenos; tušti, netinkami ar dubliuoti duomenys nėra absence. Atstovavimo teisės ir EORI tikrinami atskirai.')
                if ready and raw not in ({'2'} if branch == 'foreign' else {'2', '3'}):
                    issue(item, 'Statusas neatitinka R972LT leistinų reikšmių. ' + reason)

    def required_contact_person_collection():
        # R1168 p508; explicit root party groups p120/127/128.
        # LocationOfGoods.ContactPerson p138 belongs to R654, not this rule.
        fields = ('sequenceNumber', 'name', 'phoneNumber', 'eMailAddress')

        def single_filled(node, tag):
            entries = rows(node, tag)
            return (len(entries) == 1 and not entries[0].get('children')
                    and bool(entries[0].get('text', '').strip()))

        def full_contact(node):
            return (not node.get('text') and len(node.get('children', [])) == 4
                    and all(single_filled(node, tag) for tag in fields))

        def pinned(tag, page):
            parent = schema('Declaration/' + tag + '[1]')
            group = schema('Declaration/' + tag + '[1]/ContactPerson')
            children = group.get('children', [])
            return (parent.get('min') == (1 if tag == 'Declarant' else 0)
                    and parent.get('max') == 1 and group.get('min') == 0
                    and group.get('max') == 9
                    and tuple(c['tag'] for c in children) == fields
                    and all(c.get('min') == c.get('max') == 1
                            and c.get('source_page') == page for c in children)
                    and (tag != 'Representative' or all(
                        schema('Declaration/Representative[1]/' + field + '[1]').get('min') ==
                        schema('Declaration/Representative[1]/' + field + '[1]').get('max') == 1
                        and schema('Declaration/Representative[1]/' + field + '[1]').get('source_page') == 128
                        for field in ('identificationNumber', 'status'))))

        representatives = rows(tree, 'Representative')
        binding = pinned('Declarant', 127) and pinned('Representative', 128)
        rep_state = 'absent' if not representatives else 'unknown'
        if len(representatives) == 1 and binding:
            rep = representatives[0]
            tags = [c['tag'] for c in rep.get('children', [])]
            # A clearly populated original party is declared, not an EORI
            # validity conclusion. Partial/contact-only/empty inputs stay unknown.
            if (not rep.get('text') and set(tags) <= {'identificationNumber', 'status', 'ContactPerson'}
                    and single_filled(rep, 'identificationNumber') and single_filled(rep, 'status')
                    and len(rows(rep, 'ContactPerson')) <= 9):
                rep_state = 'declared'
        for tag in ('Declarant', 'Representative'):
            parents = rows(tree, tag)
            selected = tag == ('Representative' if rep_state == 'declared' else 'Declarant')
            for pi, parent in enumerate(parents or [{}], 1):
                path = f'Declaration/{tag}[{pi}]/ContactPerson'
                contacts = rows(parent, 'ContactPerson')
                if (not binding or rep_state == 'unknown' or len(parents) > 1
                        or len(contacts) > 9 or selected and not parents):
                    status = 'pending'
                elif not selected:
                    status = 'optional'
                elif contacts and not any(full_contact(c) for c in contacts):
                    status = 'pending'
                else:
                    status = 'required'
                reason = (
                    'R1168 reikia bent vienos ContactPerson grupės šioje kolekcijoje; tai nereikalauja kiekvienos eilutės ar jos turinio tinkamumo.'
                    if status == 'required' else
                    'Šiai kolekcijai R1168 minimumo nenustato ir jos nedraudžia; kito asmens kontaktas pasirinktos kolekcijos nepakeičia.'
                    if status == 'optional' else
                    'R1168 minimumui reikia aiškios Representative pateikimo būsenos ir originalaus ryšio; tušti / daliniai / dubliuoti canonical duomenys nėra declared true/false ar tinkamas kontaktas.')
                c = condition(path, 'R1168LT', status, reason)
                if status == 'required' and not contacts:
                    issue(c, 'Privaloma pateikti bent vieną ContactPerson grupę šioje kolekcijoje. ' + reason)

    c512_additional_type()
    c513_presentation()
    c513_authorisation()
    c512_authorisation()
    c514_authorisation()
    location_office_r()
    location_office_presentation_country()
    presentation_office_role()
    destination_country_common_levels()
    export_country_common_levels()
    transaction_common_positive_prohibition()
    common_item_transaction()
    common_item_destination_country()
    destination_codelist_selection()
    delivery_terms_prohibition()
    warehouse_positive_prohibition()
    active_border_correspondence()
    container_indicator_requirement()
    container_number_requirement()
    additional_procedure_order()
    tax_payment_prohibition()
    common_item_export_country()
    authorisation_levels()
    representative_declarant_identifiers()
    representative_status()
    required_contact_person_collection()

    def location_identification(consignment, parent):
        # Full p.433-435: seven ELSE IF branches, with no terminal ELSE.
        # ContactPerson is prohibited only for V. additionalIdentifier belongs
        # to separate R655; target content/registry validity is not inferred.
        selected_by_code = {'U': 'unLocode', 'Y': 'authorisationNumber',
                            'V': 'CustomsOffice', 'W': 'GNSS', 'X': 'EconomicOperator',
                            'Z': 'Address', 'T': 'PostcodeAddress'}
        locations = rows(consignment, 'LocationOfGoods')
        for index, location_node in enumerate(locations, 1):
            lp = parent + f'/LocationOfGoods[{index}]'
            code = departure_code(location_node, lp, 'qualifierOfIdentification') if len(locations) == 1 else None
            selected = selected_by_code.get(code)
            for tag in (*selected_by_code.values(), 'ContactPerson'):
                entries = rows(location_node, tag)
                s = schema(lp + '/' + tag + '[1]')
                is_group = bool(s['children'])
                if selected is None:
                    status = 'pending'
                    reason = ('Reikia vieno galiojančio 447COM pasirinkimo kodo ir tinkamos LocationOfGoods pateikimo būsenos; '
                              'trūkstamas, netinkamas ar dubliuotas kodas nėra patvirtintas ELSE.' if code is None else
                              'Šiam žinomam pasirinkimo kodui oficiali R654 šaka neaprašyta; kriterijus neturi bendro ELSE.')
                elif tag == 'ContactPerson':
                    status = 'prohibited' if code == 'V' else 'optional'
                    reason = ('Pasirinkus V, ContactPerson grupės naudoti negalima.' if code == 'V' else
                              'Ši R654 šaka ContactPerson nereikalauja ir nedraudžia; kitos kontaktinių duomenų taisyklės lieka atskiros.')
                elif tag == selected:
                    status = 'pending' if len(entries) > 1 else 'required'
                    reason = ('Dubliuotas pasirinktas laukas ar grupė nepatvirtina tinkamos pateikimo būsenos.' if len(entries) > 1 else
                              f'Pasirinkus {code}, reikia {tag}; jo turinio ir registrinės atitikties ši buvimo sąlyga nepatvirtina.')
                else:
                    status = 'prohibited'
                    reason = f'Pasirinkus {code}, identifikavimo būdas {tag} negali būti naudojamas.'
                target = condition(lp + '/' + tag + '[1]', 'R654LT', status, reason)
                if status == 'required' and (not entries if is_group else not value(location_node, tag)):
                    issue(target, ('Privaloma pateikti grupę. ' if is_group else 'Privaloma užpildyti. ') + reason)
                elif status == 'prohibited':
                    for target_index, entry in enumerate(entries, 1):
                        if is_group or entry.get('text', '').strip():
                            issue(target | {'path': lp + f'/{tag}[{target_index}]'},
                                  ('Šios grupės naudoti negalima. ' if is_group else 'Šio lauko pildyti negalima. ') + reason)

    def location_additional_identifier(consignment, parent):
        # R655's unparenthesised OR/negation and prose differ for one source.
        # Both absent and both filled agree in either interpretation. Empty
        # groups/blank dependencies are not silently classified as provided.
        # Presence never certifies authorisation, EORI/MPR or field content.
        locations = rows(consignment, 'LocationOfGoods')
        for index, location_node in enumerate(locations, 1):
            lp = parent + f'/LocationOfGoods[{index}]'
            operators = rows(location_node, 'EconomicOperator')
            authorisations = rows(location_node, 'authorisationNumber')
            operator_state = 'absent' if not operators else 'unknown'
            if len(operators) == 1:
                ids = rows(operators[0], 'identificationNumber')
                if len(ids) == 1 and ids[0].get('text', '').strip():
                    operator_state = 'provided'
            authorisation_state = ('absent' if not authorisations else
                                   'provided' if len(authorisations) == 1
                                   and authorisations[0].get('text', '').strip() else 'unknown')
            if len(locations) != 1:
                status, reason = 'pending', 'Dubliuota LocationOfGoods grupė nepatvirtina R655 taikymo būsenos.'
            elif operator_state == authorisation_state == 'absent':
                status, reason = ('prohibited', 'Nepateikta nei EconomicOperator grupė, nei authorisationNumber laukas; '
                                  'abi R655 neigimo interpretacijos draudžia additionalIdentifier.')
            elif operator_state == authorisation_state == 'provided':
                status, reason = ('optional', 'Abu identifikavimo duomenys pateikti; vien R655 papildomo identifikatoriaus '
                                  'nereikalauja ir nedraudžia. R654, turinio ir registrinės taisyklės lieka atskiros.')
            else:
                status, reason = ('pending', 'Reikia oficialiai patikslinti R655 OR/neigimo ryšį vienam pateiktam šaltiniui '
                                  'ir pateikimo reikšmę tuštiems ar dubliuotiems priklausomybės duomenims; politika nepasirenkama.')
            target = condition(lp + '/additionalIdentifier[1]', 'R655LT', status, reason)
            if status == 'prohibited':
                for target_index, entry in enumerate(rows(location_node, 'additionalIdentifier'), 1):
                    if entry.get('text', '').strip():
                        issue(target | {'path': lp + f'/additionalIdentifier[{target_index}]'},
                              'Šio lauko pildyti negalima. ' + reason)

    def phone_formats():
        # Only the three explicit IE515 bindings (p.127/128/138). This is the
        # full raw business format on p.509, not a generic E.164, country,
        # numbering-plan, normalisation or actual-phone registry policy.
        bound = {'Declaration/Declarant/ContactPerson',
                 'Declaration/Representative/ContactPerson',
                 'Declaration/GoodsShipment/Consignment/LocationOfGoods/ContactPerson'}
        criterion = ('phoneNumber must much pattern: \\+370[0-9]{8}\n'
                     'Only Lithuanian phone number: +370 plus 8 digits, without spaces i.e. +370xxxxxxxx is acceptable.')

        def visit(node, parent, ambiguous=False):
            if re.sub(r'\[\d+\]', '', parent) in bound:
                entries = rows(node, 'phoneNumber')
                path = parent + '/phoneNumber[1]'
                definition = schema(path)
                facets = definition.get('facets', {})
                raw = entries[0].get('text', '') if len(entries) == 1 else ''
                pinned = (facets.get('base') == 'string' and facets.get('maxLength') == '35'
                          and facets.get('pattern') == [r'\S(.|\r|\n)*\S|\S']
                          and 'R1189LT' in definition.get('rules', [])
                          and spec.get('rules', {}).get('R1189LT') == criterion)
                status = 'pending' if ambiguous or len(entries) != 1 or not raw.strip() or not pinned else 'constraint'
                item = condition(path, 'R1189LT', status,
                    'Formato išvadai reikia vieno užpildyto lauko, nedubliuoto protėvio ir tikslaus originalaus R1189 ryšio; trūkstamas numeris nėra tinkamas numeris.' if status == 'pending' else
                    'Visas nepakeistas numeris turi būti +370 ir tiksliai aštuoni ASCII skaitmenys, be tarpų; tai ne tikro numerio, ryšio ar visų telefono taisyklių patvirtinimas.')
                if status == 'constraint' and re.fullmatch(r'\+370[0-9]{8}', raw) is None:
                    issue(item, 'Telefono numeris neatitinka R1189: reikia +370 ir aštuonių skaitmenų be tarpų. ' + item['reason'])
            for tag in ('Declarant', 'Representative', 'GoodsShipment', 'Consignment', 'LocationOfGoods', 'ContactPerson'):
                entries = rows(node, tag)
                for index, entry in enumerate(entries, 1):
                    path = parent + f'/{tag}[{index}]'
                    if re.sub(r'\[\d+\]', '', path) not in schemas:
                        continue
                    duplicate = schema(path).get('max') == 1 and len(entries) > 1
                    visit(entry, path, ambiguous or duplicate)

        visit(tree, 'Declaration')

    phone_formats()

    def email_formats():
        bound = {'Declaration/Declarant/ContactPerson',
                 'Declaration/Representative/ContactPerson',
                 'Declaration/GoodsShipment/Consignment/LocationOfGoods/ContactPerson'}

        def visit(node, parent, ambiguous=False):
            if re.sub(r'\[\d+\]', '', parent) in bound:
                entries = rows(node, 'eMailAddress')
                path = parent + '/eMailAddress[1]'
                facets = schema(path).get('facets', {})
                raw = entries[0].get('text', '') if len(entries) == 1 else ''
                pinned = (facets.get('base') == 'string'
                          and facets.get('maxLength') == '256'
                          and facets.get('pattern') == [EMAIL_PATTERN])
                valid = None
                if not ambiguous and len(entries) == 1 and raw.strip() and pinned:
                    try:
                        from lxml import etree
                        native, lock = _email_pattern_schema()
                        element = etree.Element('email')
                        element.text = raw
                        with lock:
                            valid = native.validate(element)
                    except (ImportError, OSError, ValueError):
                        pass  # Unavailable engine or non-XML input cannot grant PASS.
                    except Exception as exc:
                        if not exc.__class__.__module__.startswith('lxml.'):
                            raise
                item = condition(path, 'R597LT', 'pending' if valid is None else 'constraint',
                    'Formato išvadai reikia vieno užpildyto XML pateikiamo lauko, nedubliuoto protėvio, tikslaus schemos ryšio ir prieinamo native XSD vykdytojo; trūkstamas laukas nėra tinkamas adresas.' if valid is None else
                    'Tikrinama tik originali R597 XSD išraiška be trim ar griežtesnės el. pašto politikos; ilgis, tikras paštas ir pristatymas vertinami atskirai.')
                if valid is False:
                    issue(item, 'El. paštas neatitinka originalios R597 XSD išraiškos. ' + item['reason'])
            for tag in ('Declarant', 'Representative', 'GoodsShipment', 'Consignment', 'LocationOfGoods', 'ContactPerson'):
                entries = rows(node, tag)
                for index, entry in enumerate(entries, 1):
                    path = parent + f'/{tag}[{index}]'
                    if re.sub(r'\[\d+\]', '', path) not in schemas:
                        continue
                    duplicate = schema(path).get('max') == 1 and len(entries) > 1
                    visit(entry, path, ambiguous or duplicate)

        visit(tree, 'Declaration')

    email_formats()

    def gnss_formats():
        # Explicit bindings only. No trim, numeric coercion, hemisphere inference,
        # generic XSD regex translation, or replacement of native XML validation.
        bound = 'Declaration/GoodsShipment/Consignment/LocationOfGoods/GNSS'
        definitions = [
            ('latitude', 'R598LT', r'[+-]?([0-8]?[0-9]\.[0-9]{5,7}|90.000000?0?)',
             r'[0-8]?[0-9]\.[0-9]{5,7}', '90'),
            ('longitude', 'R599LT', r'[+-]?((0?[0-9]?|1[0-7])[0-9]\.[0-9]{5,7}|180.000000?0?)',
             r'(0?[0-9]?|1[0-7])[0-9]\.[0-9]{5,7}', '180')]

        def visit(node, parent, ambiguous=False):
            plain = re.sub(r'\[\d+\]', '', parent)
            if plain == bound:
                for tag, rule, pattern, ordinary, endpoint in definitions:
                    entries = rows(node, tag)
                    path = parent + '/' + tag + '[1]'
                    facets = schema(path).get('facets', {})
                    raw = entries[0].get('text', '') if len(entries) == 1 else ''
                    pinned = (facets.get('base') == 'string'
                              and facets.get('maxLength') == '17'
                              and facets.get('pattern') == [pattern])
                    status = 'pending' if ambiguous or len(entries) != 1 or not raw.strip() or not pinned else 'constraint'
                    reason = ('Formato išvadai reikia vieno užpildyto lauko, nedubliuotos grupės ir tikslaus originalios schemos ryšio; trūkstama reikšmė nėra nulis.' if status == 'pending' else
                              'Tikrinamas tik nepakeistos GNSS reikšmės formatas pagal R598/R599; tai ne tikros vietos ar viso dokumento patvirtinimas.')
                    valid = False
                    if status == 'constraint':
                        body = raw[1:] if raw.startswith(('+', '-')) else raw
                        edge = re.fullmatch(endpoint + r'([^\r\n])0{5,7}', body)
                        valid = re.fullmatch(ordinary, body) is not None or bool(edge and edge[1] == '.')
                        if edge and edge[1] != '.':
                            status = 'pending'
                            reason = ('Originalios schemos 90/180 šakos taškas neekranuotas ir priima kitą skirtuką; teisingo geografinio formato išvadai reikia oficialaus išaiškinimo. Reikšmė netaisoma.')
                    item = condition(path, rule, status, reason)
                    if status == 'constraint' and not valid:
                        issue(item, 'GNSS reikšmės formatas neatitinka šio lauko aiškios R598/R599 šakos. ' + reason)
            for tag in ('GoodsShipment', 'Consignment', 'LocationOfGoods', 'GNSS'):
                entries = rows(node, tag)
                for index, entry in enumerate(entries, 1):
                    path = parent + f'/{tag}[{index}]'
                    if re.sub(r'\[\d+\]', '', path) not in schemas:
                        continue
                    duplicate = schema(path).get('max') == 1 and len(entries) > 1
                    visit(entry, path, ambiguous or duplicate)

        visit(tree, 'Declaration')

    gnss_formats()

    def address_postcodes():
        # Explicit p.126/127/134/135/137/146/147 bindings only. Country
        # must be known in its own base list before evaluating non-membership
        # of an exception list. Optional does not mean postcode/house forbidden.
        address_paths = ('Declaration/Exporter/Address', 'Declaration/Declarant/Address',
                         'Declaration/GoodsShipment/Consignment/Consignor/Address',
                         'Declaration/GoodsShipment/Consignment/Consignee/Address',
                         'Declaration/GoodsShipment/Consignment/LocationOfGoods/Address',
                         'Declaration/GoodsShipment/GoodsItem/Consignor/Address',
                         'Declaration/GoodsShipment/GoodsItem/Consignee/Address')
        bound = {p: ('postcode', 'R720LT', '515COM') for p in address_paths}
        bound['Declaration/GoodsShipment/Consignment/LocationOfGoods/PostcodeAddress'] = (
            'houseNumber', 'R721LT', '513COM')
        base_lists = {schema(p + '/country[1]')['codelist'] for p in bound}
        try:
            codes, missing = _available_dated_lists(base_lists | {'515COM', '513COM'}, date.today().isoformat())
        except (OSError, sqlite3.Error):
            codes, missing = {}, sorted(base_lists | {'515COM', '513COM'})
        unavailable = set(unavailable_lists) | set(missing)

        def walk(s, n, path, duplicate_ancestor=False):
            binding = bound.get(re.sub(r'\[\d+\]', '', path))
            if binding:
                tag, rule, exception_list = binding
                base_list = schema(path + '/country[1]')['codelist']
                country = departure_code(n, path, 'country')
                entries = rows(n, tag)
                uncertain = (duplicate_ancestor or len(entries) > 1 or country is None
                             or len(country) != 2 or base_list in unavailable
                             or exception_list in unavailable or 'snapshot' in unavailable
                             or country not in codes.get(base_list, set()))
                status = ('pending' if uncertain else 'optional' if country in codes[exception_list] else 'required')
                reason = ('Reikia vienos galiojančios šio adreso šalies, prieinamų jos ir išimties žinynų bei tinkamos vienkartinių laukų struktūros.'
                          if uncertain else
                          f'Šalis {country} yra {exception_list}; ši taisyklė {tag} nereikalauja ir nedraudžia.'
                          if status == 'optional' else
                          f'Patikrinta šalis {country} nėra {exception_list}; reikia užpildyti šio adreso {tag}.')
                field(n, path, tag, rule, status, reason)
            for cs in s['children']:
                children = rows(n, cs['tag'])
                duplicate = duplicate_ancestor or (cs.get('max') == 1 and len(children) > 1)
                for i, cn in enumerate(children, 1):
                    walk(cs, cn, path + f"/{cs['tag']}[{i}]", duplicate)
        walk(spec['tree'], tree, 'Declaration')

    root = 'Declaration'
    address_postcodes()
    party_names_and_addresses(tree, root)
    authorisation_holders(tree, root)
    dt = known(tree, 'declarationType', root)
    additional = known(tree, 'additionalDeclarationType', root)
    # For the new group-presence rule, a trimmed or duplicate raw type is not
    # proof of a valid one-character code. Leave existing rules unchanged.
    additional_nodes = rows(tree, 'additionalDeclarationType')
    carrier_additional = additional if (
        len(additional_nodes) == 1 and additional is not None
        and additional_nodes[0].get('text', '') == additional
        and len(additional) == 1) else None
    field(tree, root, 'security', 'R724LT',
          'pending' if dt is None else 'prohibited' if dt == 'CO' else 'required',
          'Užpildykite galiojantį deklaracijos tipą.' if dt is None else
          'Kai deklaracijos tipas CO, saugos duomenys nepildomi.' if dt == 'CO' else
          'Kai deklaracijos tipas nėra CO, reikia saugos kodo.')
    amount_used = bool(value(tree, 'totalAmountInvoiced'))  # Zero is a declared value.
    field(tree, root, 'invoiceCurrency', 'R725LT', 'required' if amount_used else 'prohibited',
          'Nurodžius bendrą sąskaitos sumą, reikia valiutos.' if amount_used else
          'Valiuta pildoma tik nurodžius bendrą sąskaitos sumą.')
    currency_used = bool(value(tree, 'invoiceCurrency'))
    field(tree, root, 'exchangeRate', 'R726LT', 'optional' if currency_used else 'prohibited',
          'Valiuta nurodyta; ši taisyklė kurso nereikalauja.' if currency_used else
          'Valiutos kursas pildomas tik nurodžius sąskaitos valiutą.')
    field(tree, root, 'internalCurrencyUnit', 'R967LT', 'prohibited',
          'Šioje Lietuvos muitinei skirtoje EX formoje vidinis valiutos vienetas nepildomas.')
    group = condition(root + '/DeferredPayments', 'R967LT', 'prohibited',
                      'Šioje Lietuvos muitinei skirtoje EX formoje atidėto mokėjimo grupė nepildoma.')
    for number, _ in enumerate(rows(tree, 'DeferredPayments'), 1):
        issue(group | {'path': root + f'/DeferredPayments[{number}]'},
              'Šios grupės naudoti negalima. ' + group['reason'])

    presentation = known(child(tree, 'CustomsOfficeOfPresentation'), 'referenceNumber',
                         root + '/CustomsOfficeOfPresentation[1]')
    exit_office = known(child(tree, 'CustomsOfficeOfExit'), 'referenceNumber',
                        root + '/CustomsOfficeOfExit[1]')
    for shipment_number, shipment in enumerate(rows(tree, 'GoodsShipment'), 1):
        sp = root + f'/GoodsShipment[{shipment_number}]'
        procedures = [known(child(goods, 'Procedure'), 'requestedProcedure',
                            sp + f'/GoodsItem[{i}]/Procedure[1]')
                      for i, goods in enumerate(rows(shipment, 'GoodsItem'), 1)]
        complete_procedures = bool(procedures) and all(p is not None for p in procedures)
        # R759 level exclusivity and R760 all-item equality are distinct rules.
        consignments = rows(shipment, 'Consignment')
        source_ucr = ucr(consignments[0], sp + '/Consignment[1]') if len(consignments) == 1 else ('unknown', None)
        item_ucrs = [(goods, sp + f'/GoodsItem[{i}]', ucr(goods, sp + f'/GoodsItem[{i}]'))
                     for i, goods in enumerate(rows(shipment, 'GoodsItem'), 1)]
        for goods, gp, _ in item_ucrs:
            level = condition(gp + '/referenceNumberUCR[1]', 'R759LT',
                'pending' if source_ucr[0] == 'unknown' else 'prohibited' if source_ucr[0] == 'valid' else 'optional',
                'Siuntos UCR būsena nepatvirtinta; lygių draudimo šaka nepasirenkama.' if source_ucr[0] == 'unknown' else
                'Kai Consignment UCR pateiktas, GoodsItem UCR naudoti negalima.' if source_ucr[0] == 'valid' else
                'Consignment UCR nenaudojamas; ši R759LT taisyklė prekės UCR nereikalauja.')
            if level['status'] == 'prohibited' and value(goods, 'referenceNumberUCR'):
                issue(level, 'UCR negali būti pateiktas abiejuose lygiuose. ' + level['reason'])
        known_ucrs = {state[1] for _, _, state in item_ucrs if state[0] == 'valid'}
        if len(known_ucrs) > 1:
            equality_status, equality_reason = 'optional', 'Bent dvi patvirtintos prekių UCR reikšmės skiriasi; jos nėra vienodos visose prekėse.'
        elif item_ucrs and all(state[0] == 'unused' for _, _, state in item_ucrs):
            equality_status, equality_reason = 'optional', 'Prekių UCR nenaudojami; tušti laukai nelaikomi vienodomis UCR reikšmėmis.'
        elif len(item_ucrs) == 1 and item_ucrs[0][2][0] == 'valid':
            equality_status, equality_reason = 'pending', 'R760LT aprašas nepatikslina vienos prekės UCR atvejo; reikia autoritetingo šios ribos paaiškinimo.'
        elif len(item_ucrs) >= 2 and all(state[0] == 'valid' for _, _, state in item_ucrs):
            equality_status, equality_reason = 'constraint', 'Visose prekėse ta pati UCR reikšmė negalima; bendras UCR pateikiamas Consignment lygyje.'
        else:
            equality_status, equality_reason = 'pending', 'Ne visų prekių UCR reikšmės patvirtintos; trūkstamos, tuščios ar netinkamos reikšmės nepadaro jų vienodomis.'
        for _, gp, _ in item_ucrs:
            equality = condition(gp + '/referenceNumberUCR[1]', 'R760LT', equality_status, equality_reason)
            if equality_status == 'constraint':
                issue(equality, 'Ta pati UCR reikšmė pateikta visose šios siuntos prekėse. ' + equality_reason)
        for terms_number, terms in enumerate(rows(shipment, 'DeliveryTerms'), 1):
            tp = sp + f'/DeliveryTerms[{terms_number}]'
            incoterm = known(terms, 'incotermCode', tp)
            field(terms, tp, 'text', 'R746LT',
                  'pending' if incoterm is None else 'required' if incoterm == 'XXX' else 'prohibited',
                  'Užpildykite galiojantį pristatymo sąlygų kodą.' if incoterm is None else
                  'Kai pristatymo sąlygų kodas XXX, reikia paaiškinimo.' if incoterm == 'XXX' else
                  'Kai pristatymo sąlygų kodas nėra XXX, paaiškinimo tekstas nepildomas.')
            alternatives = {}
            for tag in ('unLocode', 'location', 'country'):
                alternatives[tag] = field(terms, tp, tag, 'R746LT',
                    'pending' if incoterm is None else 'optional' if incoterm == 'XXX' else 'alternative',
                    'Užpildykite galiojantį pristatymo sąlygų kodą.' if incoterm is None else
                    'Kai kodas XXX, ši taisyklė vietos duomenų nereikalauja.' if incoterm == 'XXX' else
                    'Nurodykite UN/LOCODE arba vietovę kartu su šalimi.')
            if incoterm and incoterm != 'XXX' and not value(terms, 'unLocode'):
                location, country = value(terms, 'location'), value(terms, 'country')
                if not location or not country:
                    missing = 'country' if location else 'location' if country else 'unLocode'
                    issue(alternatives[missing], 'Trūksta pristatymo vietos duomenų: nurodykite UN/LOCODE arba vietovę kartu su šalimi.')

        # IE515 has GoodsItem, not ConsignmentItem. Reference targets belong
        # to this GoodsShipment; one valid matching witness proves existence
        # even when another target is unknown. No uniqueness policy is implied.
        target_numbers = [goods_number(goods, sp + f'/GoodsItem[{i}]')
                          for i, goods in enumerate(rows(shipment, 'GoodsItem'), 1)]
        known_target_numbers = {n for n in target_numbers if n is not None}
        targets_complete = bool(target_numbers) and all(n is not None for n in target_numbers)
        # R637 applies to GoodsItem iterations of this GoodsShipment only.
        # A known gap or duplicate proves a violation independently of unknown
        # siblings; a matching number cannot prove uniqueness against them.
        for item_number, number in enumerate(target_numbers, 1):
            duplicates = ([i for i, n in enumerate(target_numbers, 1)
                           if n == number and i != item_number] if number is not None else [])
            mismatch = number is not None and number != item_number
            numbering = condition(sp + f'/GoodsItem[{item_number}]/goodsItemNumber[1]', 'R637LT',
                'constraint' if number is not None and (mismatch or duplicates or targets_complete) else 'pending',
                f'Šios GoodsShipment prekių numeriai turi būti unikalūs ir nuoseklūs nuo1, didėjant po1 kiekvienai GoodsItem iteracijai; šios prekės numeris turi būti {item_number}. Numeriai ir tvarka automatiškai nekeičiami.' if number is not None and (mismatch or duplicates or targets_complete) else
                'Numeracijai reikia schemą atitinkančio prekės numerio; sutampančio numerio unikalumui patvirtinti reikia ir kitų šios siuntos numerių. Trūkstamas ar netinkamas numeris nėra žinoma reikšmė.')
            if mismatch:
                issue(numbering, f'Prekės numeris neatitinka šios GoodsItem iteracijos numerio {item_number}. Numeriai automatiškai nekeičiami.')
            if duplicates:
                issue(numbering, 'Prekės numeris kartojasi su šios siuntos GoodsItem iteracijomis: ' + ', '.join(map(str, duplicates)) + '. Numeriai automatiškai nekeičiami.')
        departure_type = departure_code(tree, root, 'declarationType')
        departure_procedures = [departure_code(child(goods, 'Procedure'), sp + f'/GoodsItem[{i}]/Procedure[1]', 'requestedProcedure')
                                if len(rows(goods, 'Procedure')) == 1 else None
                                for i, goods in enumerate(rows(shipment, 'GoodsItem'), 1)]
        for consignment_number, consignment in enumerate(rows(shipment, 'Consignment'), 1):
            cp = sp + f'/Consignment[{consignment_number}]'
            location_identification(consignment, cp)
            location_additional_identifier(consignment, cp)
            # Reuse the raw-singleton, classifier-checked additional-type guard.
            # D/E/F exempt presence only; this rule never prohibits the group.
            location = condition(cp + '/LocationOfGoods[1]', 'R770LT',
                'pending' if carrier_additional is None else 'optional' if carrier_additional in {'D', 'E', 'F'} else 'required',
                'Vietos grupės sąlygai reikia galiojančio papildomo deklaracijos tipo.' if carrier_additional is None else
                'Kai papildomas deklaracijos tipas D, E arba F, ši taisyklė vietos grupės nereikalauja; jos naudoti nedraudžiama.' if carrier_additional in {'D', 'E', 'F'} else
                'Kai galiojantis papildomas deklaracijos tipas nėra D, E arba F, reikia prekių buvimo vietos grupės; jos turinys tikrinamas atskirai.')
            if location['status'] == 'required' and not rows(consignment, 'LocationOfGoods'):
                issue(location, 'Privaloma pateikti prekių buvimo vietos grupę. ' + location['reason'])
            mode_nodes = rows(consignment, 'inlandModeOfTransport')
            mode_absent = not mode_nodes or (len(mode_nodes) == 1 and not mode_nodes[0].get('text', '').strip())
            departure_mode = departure_code(consignment, cp, 'inlandModeOfTransport')
            status, reason = departure_status(mode_absent, departure_mode, departure_type, departure_procedures)
            departure = condition(cp + '/DepartureTransportMeans[1]', 'R771LT', status, reason)
            transport = rows(consignment, 'DepartureTransportMeans')
            if status == 'required' and not transport:
                issue(departure, 'Privaloma pateikti išvykimo transporto grupę. ' + reason)
            elif status == 'prohibited':
                for transport_number, _ in enumerate(transport, 1):
                    issue(departure | {'path': cp + f'/DepartureTransportMeans[{transport_number}]'},
                          'Šios išvykimo transporto grupės naudoti negalima. ' + reason)
            # R774 compares each declared identification type; it does not
            # establish R773 requiredness or any transitional-period policy.
            for transport_number, means in enumerate(transport, 1):
                mp = cp + f'/DepartureTransportMeans[{transport_number}]'
                types = rows(means, 'typeOfIdentification')
                type_absent = not types or (len(types) == 1 and not types[0].get('text', '').strip())
                identification_type = departure_code(means, mp, 'typeOfIdentification')
                if type_absent:
                    correspondence_status, correspondence_reason = 'optional', 'R774 lygina tik deklaruotą identifikavimo tipą; jo nepateikimas nėra žinomas kodas ir šio lauko privalomumas čia nevertinamas.'
                elif departure_mode is not None and departure_mode not in {'1', '2', '3', '4', '8'}:
                    correspondence_status, correspondence_reason = 'optional', 'Žinoma transporto rūšis nėra1/2/3/4/8; R774 atitikties sąlyga netaikoma, lauko tinkamumas tikrinamas atskirai.'
                elif departure_mode is None or identification_type is None:
                    correspondence_status, correspondence_reason = 'pending', 'Atitikčiai reikia galiojančių, vieną kartą pateiktų transporto rūšies ir identifikavimo tipo kodų; trūkstamas ar netinkamas kodas nėra patvirtinta atitiktis.'
                else:
                    correspondence_status, correspondence_reason = 'constraint', 'Transporto rūšims1/2/3/4/8 kiekvieno deklaruoto identifikavimo tipo pirmasis simbolis turi sutapti su transporto rūšimi.'
                correspondence = condition(mp + '/typeOfIdentification[1]', 'R774LT',
                                           correspondence_status, correspondence_reason)
                if correspondence_status == 'constraint' and identification_type[0] != departure_mode[0]:
                    issue(correspondence, 'Identifikavimo tipo pirmasis simbolis nesutampa su transporto rūšimi. ' + correspondence_reason)
            # R1029 governs group presence, not Carrier content. The catalog/XSD
            # already checks identificationNumber when a Carrier group exists.
            carrier = condition(cp + '/Carrier[1]', 'R1029LT',
                'pending' if carrier_additional is None else 'required' if carrier_additional == 'D' else 'optional',
                'Užpildykite galiojantį papildomą deklaracijos tipą.' if carrier_additional is None else
                'Kai papildomas deklaracijos tipas D, reikia vežėjo grupės.' if carrier_additional == 'D' else
                'Ši R1029LT taisyklė vežėjo grupės nereikalauja, kai papildomas tipas nėra D.')
            if carrier['status'] == 'required' and not rows(consignment, 'Carrier'):
                issue(carrier, 'Privaloma pateikti vežėjo grupę. ' + carrier['reason'])
            # R761 is a separate A-type requirement; optional/pending here is
            # only this rule's conclusion, never overall Carrier validity.
            carrier_a = condition(cp + '/Carrier[1]', 'R761LT',
                'pending' if carrier_additional is None else 'required' if carrier_additional == 'A' else 'optional',
                'Užpildykite galiojantį papildomą deklaracijos tipą.' if carrier_additional is None else
                'Kai papildomas deklaracijos tipas A, reikia vežėjo grupės.' if carrier_additional == 'A' else
                'Ši R761LT taisyklė vežėjo grupės nereikalauja, kai papildomas tipas nėra A.')
            if carrier_a['status'] == 'required' and not rows(consignment, 'Carrier'):
                issue(carrier_a, 'Privaloma pateikti vežėjo grupę. ' + carrier_a['reason'])
            if additional in SIMPLIFIED:
                border_status, border_reason = 'prohibited', 'Kai papildomas deklaracijos tipas B, C, E arba F, transporto rūšis pasienyje nepildoma.'
            elif additional is None or dt is None or (dt == 'CO' and not complete_procedures):
                border_status, border_reason = 'pending', 'Reikia galiojančių deklaracijos ir papildomo tipų; tipui CO – ir visų prekių prašomų procedūrų.'
            elif dt == 'CO' and all(p in {'10', '76', '77'} for p in procedures):
                border_status, border_reason = 'optional', 'Tipas CO, visų prekių prašomos procedūros 10, 76 arba 77; ši taisyklė lauko nereikalauja.'
            else:
                border_status, border_reason = 'required', 'Pagal deklaracijos tipą ir procedūras reikia transporto rūšies pasienyje.'
            field(consignment, cp, 'modeOfTransportAtBorder', 'R754LT', border_status, border_reason)

            if additional in SIMPLIFIED:
                inland_status, inland_reason = 'prohibited', 'Kai papildomas deklaracijos tipas B, C, E arba F, vidaus transporto rūšis nepildoma.'
            elif presentation and exit_office and presentation == exit_office:
                inland_status, inland_reason = 'prohibited', 'Pateikimo ir išvežimo muitinės įstaigos sutampa; vidaus transporto rūšis nepildoma.'
            elif not presentation or not exit_office:
                inland_status, inland_reason = 'pending', 'Užpildykite galiojančius pateikimo ir išvežimo muitinės įstaigų kodus.'
            elif additional is None or dt is None or (dt == 'CO' and not complete_procedures):
                inland_status, inland_reason = 'pending', 'Reikia galiojančių deklaracijos ir papildomo tipų; tipui CO – ir visų prekių prašomų procedūrų.'
            elif dt == 'CO' and all(p == '10' for p in procedures):
                inland_status, inland_reason = 'prohibited', 'Tipas CO ir visų prekių prašoma procedūra 10; vidaus transporto rūšis nepildoma.'
            elif dt == 'CO' and all(p in {'76', '77'} for p in procedures):
                inland_status, inland_reason = 'optional', 'Tipas CO, visų prekių prašomos procedūros 76 arba 77; ši taisyklė lauko nereikalauja.'
            else:
                inland_status, inland_reason = 'required', 'Pateikimo ir išvežimo įstaigos skiriasi; pagal deklaracijos tipą ir procedūras reikia vidaus transporto rūšies.'
            field(consignment, cp, 'inlandModeOfTransport', 'R755LT', inland_status, inland_reason)

            for equipment_number, equipment in enumerate(rows(consignment, 'TransportEquipment'), 1):
                ep = cp + f'/TransportEquipment[{equipment_number}]'
                containers = rows(equipment, 'containerIdentificationNumber')
                # This rule asks whether a container identifier is declared,
                # not whether its text passes every separate format/business check.
                container_declared = None if len(containers) > 1 else bool(value(equipment, 'containerIdentificationNumber'))
                number = seal_number(equipment, ep)
                if container_declared is True or (number is not None and number > 0):
                    zero_status, zero_reason = 'optional', 'R766LT nedraudžia nulio, kai konteinerio numeris deklaruotas; patvirtintas teigiamas plombų kiekis taip pat nepažeidžia nulio draudimo.'
                elif container_declared is None or number is None:
                    zero_status, zero_reason = 'pending', 'Nulio draudimui patikrinti reikia patvirtintos konteinerio numerio pateikimo būsenos ir galiojančio plombų kiekio; trūkstamas ar netinkamas kiekis nėra 0.'
                else:
                    zero_status, zero_reason = 'constraint', 'Kai konteinerio numeris nedeklaruotas, plombų kiekis 0 negalimas.'
                zero = condition(ep + '/numberOfSeals[1]', 'R766LT', zero_status, zero_reason)
                if zero_status == 'constraint' and number == 0:
                    issue(zero, 'Transporto įranga be konteinerio numerio negali turėti plombų kiekio 0.')
                seal = condition(ep + '/Seal[1]', 'R767LT',
                    'pending' if number is None else 'required' if number > 0 else 'prohibited',
                    'Plombų grupės sąlygai reikia galiojančio kiekio; trūkstamas ar netinkamas kiekis nelaikomas 0.' if number is None else
                    'Kai plombų kiekis teigiamas, reikia bent vienos Seal grupės; jos turinys tikrinamas atskirai.' if number > 0 else
                    'Kai plombų kiekis 0, Seal grupės naudoti negalima.')
                seals = rows(equipment, 'Seal')
                if seal['status'] == 'required' and not seals:
                    issue(seal, 'Privaloma pateikti plombų grupę. ' + seal['reason'])
                elif seal['status'] == 'prohibited':
                    for seal_number_index, _ in enumerate(seals, 1):
                        issue(seal | {'path': ep + f'/Seal[{seal_number_index}]'},
                              'Plombų grupės naudoti negalima, kai jų kiekis 0.')

                # Only one declared container exempts GoodsReference presence.
                # Multiple equipment rows independently require each group;
                # container format and reference content are separate checks.
                reference_status = ('required' if len(rows(consignment, 'TransportEquipment')) > 1
                                    else 'pending' if container_declared is None
                                    else 'optional' if container_declared else 'required')
                reference = condition(ep + '/GoodsReference[1]', 'R768LT', reference_status,
                    'Konteinerio numerio pateikimo būsena nepatvirtinta; prekių nuorodų išimtis nepasirenkama.' if reference_status == 'pending' else
                    'Prekių nuorodų grupę galima praleisti, kai yra tik viena transporto įranga su deklaruotu konteinerio numeriu.' if reference_status == 'optional' else
                    'Kiekvienai transporto įrangai reikia prekių nuorodų grupės, išskyrus vienos įrangos su konteinerio numeriu atvejį; grupės turinys tikrinamas atskirai.')
                if reference_status == 'required' and not rows(equipment, 'GoodsReference'):
                    issue(reference, 'Privaloma pateikti prekių nuorodų grupę. ' + reference['reason'])

                for reference_number, goods_reference in enumerate(rows(equipment, 'GoodsReference'), 1):
                    rp = ep + f'/GoodsReference[{reference_number}]'
                    number = goods_number(goods_reference, rp)
                    exists = number is not None and number in known_target_numbers
                    reference_known = number is not None and (exists or targets_complete)
                    target = condition(rp + '/goodsItemNumber[1]', 'R769LT',
                        'constraint' if reference_known else 'pending',
                        'Nuoroda turi rodyti į egzistuojantį šios siuntos prekės numerį; formatas ir prekių numerių kitos taisyklės vertinami atskirai.' if reference_known else
                        'Nuorodai patikrinti reikia schemą atitinkančio nuorodos numerio ir patvirtinto sutampančio prekės numerio arba visų šios siuntos prekių numerių; trūkstami ar netinkami numeriai nėra patvirtintas neegzistavimas.')
                    if reference_known and not exists:
                        issue(target, 'Nurodytas prekės numeris neegzistuoja šios siuntos prekėse. ' + target['reason'])

    coverage = {'profile_id': spec['id'], 'rules': list(PAGES), 'complete': False,
                'source': 'iMDAS-CLIENT-IS-EN v3.10, III tomas', 'source_url': spec['source_url'],
                'pending_fields': sum(c['status'] == 'pending' for c in conditions)}
    return issues, conditions, coverage
