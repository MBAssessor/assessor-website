"""Narrow IE515 cross-level checks from iMDAS III 3.10, pp. 428–430, 461.

TPendDate is not available from the authoritative runtime context. Matches for
R606LT–R608LT are therefore pending, never asserted as customs violations.
"""
from datetime import date
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re

from app.services.ex_goods_validation import FieldChecks, dated_lists


PAGES = {'R606LT': [428, 429], 'R607LT': [429], 'R608LT': [429, 430],
         'R610LT': [430], 'R611LT': [430], 'R765LT': [461]}
GROUPS = {
    'SupportingDocument': ('R606LT', ('type', 'referenceNumber'), 'referenceNumber',
                           ('measurementUnitAndQualifier', 'quantity', 'currency', 'amount',
                            'documentLineItemNumber')),
    'AdditionalInformation': ('R607LT', ('code', 'text'), 'code', ()),
    'AdditionalReference': ('R608LT', ('type', 'referenceNumber'), 'type', ()),
    'PreviousDocument': ('R610LT', ('type', 'referenceNumber'), 'referenceNumber',
                         ('typeOfPackages', 'numberOfPackages', 'measurementUnitAndQualifier',
                          'quantity', 'goodsItemIdentifier')),
    'AdditionalSupplyChainActor': ('R611LT', ('role', 'identificationNumber'),
                                   'identificationNumber', ()),
}
TP_RULES = {'R606LT', 'R607LT', 'R608LT'}
EXEMPT_REFERENCES = {'Y798', 'Y799', 'Y163', 'Y121'}
PROFILE_SHA256 = 'cf34693ecb68f27aa426f0316aa4a8ac1da2b3c03b865181c6c1caecaa8f9677'


def _children(node, tag):
    if not isinstance(node, dict) or not isinstance(node.get('children'), list):
        return None
    children = node['children']
    if any(not isinstance(child, dict) or not isinstance(child.get('tag'), str)
           for child in children):
        return None
    return [child for child in children if child['tag'] == tag]


def validate_cross_level_conditions(spec, tree, existing_issues=(), unavailable_lists=()):
    if not isinstance(spec, dict) or spec.get('id') != 'ex-ie515-3.10':
        return [], [], {'rules': [], 'complete': False, 'notes': []}
    def profile_pending(reason):
        conditions = [{'path': 'Declaration', 'label': 'IE515', 'de': None,
                       'rules': [rule], 'status': 'pending', 'reason': reason,
                       'source_pages': []} for rule in PAGES]
        return [], conditions, {'rules': list(PAGES), 'complete': False,
                                'notes': [reason], 'pending_fields': 1}

    try:
        digest = hashlib.sha256(json.dumps(spec, ensure_ascii=True, sort_keys=True,
                separators=(',', ':')).encode('utf-8')).hexdigest()
    except (TypeError, ValueError):
        return profile_pending('IE515 profilio kilmė ar struktūra nepatikima; palyginimas neatliktas.')
    if digest != PROFILE_SHA256:
        return profile_pending('IE515 profilio SHA-256 neatitinka oficialiai sutikrinto šaltinio; palyginimas neatliktas.')
    try:
        checks = FieldChecks(spec, existing_issues, unavailable_lists, PAGES)
    except (KeyError, TypeError, ValueError):
        return profile_pending('IE515 profilio struktūra netaisyklinga; palyginimas neatliktas.')

    key_paths = [parent + '/' + group + '/' + field
                 for group, (_, fields, _, _) in GROUPS.items()
                 for parent in ('Declaration/GoodsShipment',
                                'Declaration/GoodsShipment/GoodsItem')
                 for field in fields]
    key_paths.extend('Declaration/GoodsShipment/GoodsItem/' + group + '/' + field
                     for group, (_, _, _, specific) in GROUPS.items()
                     for field in specific)
    consignee_path = 'Declaration/GoodsShipment/GoodsItem/Consignee'
    key_paths.extend(consignee_path + '/' + field
                     for field in ('name', 'identificationNumber'))
    key_paths.extend(consignee_path + '/Address/' + field
                     for field in ('streetAndNumber', 'postcode', 'city', 'country'))
    identifiers = {checks.schemas[path].get('codelist') for path in key_paths}
    identifiers.discard(None)
    day = date.today().isoformat()
    codes, missing = dated_lists(identifiers, day)
    unavailable = set(unavailable_lists) | set(missing)
    checks.unavailable.update(unavailable)
    notes = ['R606LT–R608LT: autoritetinga TPendDate ir validavimo data nežinomos.']

    def pending(path, rule, explanation):
        checks.condition(path, rule, 'pending', explanation)

    def part(node, parent, tag):
        path = parent + '/' + tag + '[1]'
        schema = checks.schema(path)
        found = _children(node, tag)
        if found is None or len(found) > 1:
            return None, False
        if not found:
            return ('', True) if not schema.get('min') else (None, False)
        if not isinstance(found[0].get('children'), list) or found[0]['children']:
            return None, False
        raw = found[0].get('text', '')
        if not isinstance(raw, str):
            return None, False
        if not raw:
            return ('', True) if not schema.get('min') else (None, False)
        if path in checks.invalid or parent + '/' + tag in checks.invalid:
            return None, False
        classifier = schema.get('codelist')
        if classifier and (classifier in unavailable or 'snapshot' in unavailable or
                           raw not in codes.get(classifier, set())):
            return None, False
        facets = schema.get('facets') or {}
        if ('length' in facets and len(raw) != int(facets['length'])) or \
           ('maxLength' in facets and len(raw) > int(facets['maxLength'])):
            return None, False
        patterns = facets.get('pattern') or []
        if patterns and not any(re.fullmatch(pattern, raw) for pattern in patterns):
            return None, False
        if facets.get('base') in ('integer', 'int', 'positiveInteger', 'nonNegativeInteger'):
            if not re.fullmatch(r'[+-]?\d+', raw):
                return None, False
            number = int(raw)
            if ('totalDigits' in facets and len(str(abs(number))) > int(facets['totalDigits'])) or \
               ('minExclusive' in facets and number <= int(facets['minExclusive'])) or \
               ('minInclusive' in facets and number < int(facets['minInclusive'])):
                return None, False
            return str(number), True
        if facets.get('base') == 'decimal':
            if not re.fullmatch(r'[+-]?\d+(?:\.\d+)?', raw):
                return None, False
            try:
                number = Decimal(raw)
                if ('fractionDigits' in facets and max(0, -number.as_tuple().exponent) >
                        int(facets['fractionDigits'])) or \
                   ('totalDigits' in facets and len(number.normalize().as_tuple().digits) +
                        max(0, number.normalize().as_tuple().exponent) > int(facets['totalDigits'])) or \
                   ('minExclusive' in facets and number <= Decimal(facets['minExclusive'])) or \
                   ('minInclusive' in facets and number < Decimal(facets['minInclusive'])):
                    return None, False
            except InvalidOperation:
                return None, False
            return str(number), True
        return raw, True

    def identity(node, path, group, fields):
        if path in checks.invalid:
            pending(path, GROUPS[group][0], 'Grupė jau pažymėta netaisyklinga; sulyginti negalima.')
            return None
        parts = []
        for field in fields:
            value, valid = part(node, path, field)
            if not valid:
                pending(path + '/' + field + '[1]', GROUPS[group][0],
                        'Tapatybės laukas, schema arba klasifikatorius nepatikimas; sulyginti negalima.')
                return None
            parts.append(value)
        if group == 'AdditionalReference' and parts[0] in EXEMPT_REFERENCES:
            return None
        if group in ('SupportingDocument', 'PreviousDocument') and '/GoodsItem[' in path:
            for field in GROUPS[group][3]:
                present = _children(node, field)
                if present is None or len(present) > 1:
                    pending(path + '/' + field + '[1]', GROUPS[group][0],
                            'Prekei būdingų duomenų struktūra nepatikima.')
                    return None
                if present:
                    _, valid = part(node, path, field)
                    if not valid:
                        pending(path + '/' + field + '[1]', GROUPS[group][0],
                                'Prekei būdingo lauko reikšmė ar klasifikatorius nepatikimas.')
                        return None
                    if present[0].get('text'):
                        return None
        return tuple(parts)

    shipments = _children(tree, 'GoodsShipment')
    if shipments is None:
        pending('Declaration/GoodsShipment[1]', 'R610LT', 'Siuntų struktūra netaisyklinga.')
        shipments = []
    for shipment_index, shipment in enumerate(shipments, 1):
        ship_path = f'Declaration/GoodsShipment[{shipment_index}]'
        items = _children(shipment, 'GoodsItem')
        if items is None:
            pending(ship_path + '/GoodsItem[1]', 'R610LT', 'Prekių struktūra netaisyklinga.')
            continue
        for group, (rule, fields, anchor, _) in GROUPS.items():
            header = _children(shipment, group)
            if header is None:
                pending(ship_path + '/' + group + '[1]', rule, 'Siuntos grupės struktūra netaisyklinga.')
                continue
            header_keys = set()
            for index, row in enumerate(header, 1):
                key = identity(row, ship_path + f'/{group}[{index}]', group, fields)
                if key is not None:
                    header_keys.add(key)
            item_keys = []
            reliable = True
            for item_index, item in enumerate(items, 1):
                item_path = ship_path + f'/GoodsItem[{item_index}]'
                entries = _children(item, group)
                if entries is None:
                    pending(item_path + '/' + group + '[1]', rule, 'Prekės grupės struktūra netaisyklinga.')
                    reliable = False
                    item_keys.append(set())
                    continue
                keys = set()
                for index, row in enumerate(entries, 1):
                    path = item_path + f'/{group}[{index}]'
                    pending_before = len(checks.conditions)
                    key = identity(row, path, group, fields)
                    if any(c['status'] == 'pending' for c in checks.conditions[pending_before:]):
                        reliable = False
                    if key is None:
                        # Exempt and item-specific rows are intentionally excluded.
                        continue
                    keys.add(key)
                    if key in header_keys:
                        target = path + '/' + anchor + '[1]'
                        if rule in TP_RULES:
                            pending(target, rule, 'Sutampa siuntos ir prekės įrašai; reikia TPendDate sprendimo.')
                        else:
                            condition = checks.condition(target, rule, 'constraint',
                                'Tas pats įrašas negali būti siuntos ir prekės lygiu.')
                            checks.issue(condition, 'Įrašas kartojamas siuntos ir prekės lygiu.')
                item_keys.append(keys)
            if reliable and len(items) == 1 and rule in ('R610LT', 'R611LT'):
                for index, row in enumerate(_children(items[0], group) or [], 1):
                    path = ship_path + f'/GoodsItem[1]/{group}[{index}]'
                    key = identity(row, path, group, fields)
                    if key is not None and key not in header_keys:
                        pending(path + '/' + anchor + '[1]', rule,
                                'Vienos prekės „visose prekėse“ apimtis šaltinyje neapibrėžta.')
            if reliable and len(items) >= 2 and all(item_keys):
                common = set.intersection(*item_keys)
                for key in sorted(common):
                    if key in header_keys:
                        continue  # Cross-level findings already identify these rows.
                    for item_index, item in enumerate(items, 1):
                        entries = _children(item, group) or []
                        for index, row in enumerate(entries, 1):
                            path = ship_path + f'/GoodsItem[{item_index}]/{group}[{index}]'
                            if identity(row, path, group, fields) != key:
                                continue
                            target = path + '/' + anchor + '[1]'
                            if rule in TP_RULES:
                                pending(target, rule, 'Visose prekėse sutampa įrašas; reikia TPendDate sprendimo.')
                            else:
                                condition = checks.condition(target, rule, 'constraint',
                                    'Visoms prekėms bendras įrašas turi būti siuntos lygiu.')
                                checks.issue(condition, 'Tas pats įrašas kartojamas visose siuntos prekėse.')
                            break

        consignee_keys = []
        for item_index, item in enumerate(items, 1):
            item_path = ship_path + f'/GoodsItem[{item_index}]'
            parties = _children(item, 'Consignee')
            if parties is None or len(parties) > 1:
                pending(item_path + '/Consignee[1]', 'R765LT', 'Consignee grupės struktūra netaisyklinga.')
                consignee_keys.append(None)
                continue
            if not parties:
                consignee_keys.append(None)
                continue
            party_path = item_path + '/Consignee[1]'
            name, good_name = part(parties[0], party_path, 'name')
            identifier, good_id = part(parties[0], party_path, 'identificationNumber')
            addresses = _children(parties[0], 'Address')
            if addresses is None or len(addresses) > 1:
                good_address, address = False, ()
            elif not addresses:
                good_address, address = True, ()
            else:
                address_path = party_path + '/Address[1]'
                values = [part(addresses[0], address_path, field)
                          for field in ('streetAndNumber', 'postcode', 'city', 'country')]
                good_address = all(valid for _, valid in values)
                address = tuple(value for value, _ in values)
            complete = good_name and good_id and good_address and (
                (bool(identifier) and not name and not address) or
                (not identifier and bool(name) and bool(address)))
            if not complete or any(bad == party_path or bad.startswith(party_path + '/')
                                   for bad in checks.invalid):
                pending(party_path, 'R765LT', 'Consignee duomenys nepilni arba nepatikimi; visų prekių sutapimas nežinomas.')
                consignee_keys.append(None)
            else:
                consignee_keys.append((name, identifier, address))
        if len(items) == 1 and consignee_keys and consignee_keys[0] is not None:
            pending(ship_path + '/GoodsItem[1]/Consignee[1]', 'R765LT',
                    'Vienos prekės „visose prekėse“ reikšmė taisyklėje neapibrėžta.')
        if len(items) >= 2 and consignee_keys and all(key is not None for key in consignee_keys) \
           and len(set(consignee_keys)) == 1:
            for item_index in range(1, len(items) + 1):
                target = ship_path + f'/GoodsItem[{item_index}]/Consignee[1]'
                condition = checks.condition(target, 'R765LT', 'constraint',
                    'Visų prekių Consignee grupės sutampa; naudotinas Consignment lygis.')
                checks.issue(condition, 'Tas pats gavėjas nurodytas visose siuntos prekėse.')
    return checks.issues, checks.conditions, {
        'rules': list(PAGES), 'complete': False, 'on': day,
        'unavailable_lists': sorted(unavailable), 'notes': notes,
        'pending_fields': len({c['path'] for c in checks.conditions if c['status'] == 'pending'})}
