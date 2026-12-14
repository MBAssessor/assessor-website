"""Bounded local R1185LT value constraint; no value estimation or readiness."""
from decimal import Decimal, InvalidOperation
import hashlib
import re

from app.services.ex_goods_validation import FieldChecks, rows

RULE = 'R1185LT'
RULE_SHA256 = '0e2840e66dae947b20f69856a5787825264b09c247c8a16ac4b9ae52d09f0c9a'
FIELD_PAGES = {RULE: [141]}  # Field binding page, not an invented rule page.
TARGET = 'Declaration/GoodsShipment[1]/GoodsItem[1]/statisticalValue[1]'
FACETS = {'base': 'decimal', 'totalDigits': '16', 'fractionDigits': '2', 'minInclusive': '0'}


def _child(parent, tag):
    found = [n for n in parent.get('children', []) if n.get('tag') == tag]
    return found[0] if len(found) == 1 else {}


def _bound(spec):
    text = spec.get('rules', {}).get(RULE)
    try:
        if not isinstance(text, str) or hashlib.sha256(text.encode()).hexdigest() != RULE_SHA256:
            return False
    except UnicodeError:
        return False
    root = spec['tree']
    shipment = _child(root, 'GoodsShipment')
    item = _child(shipment, 'GoodsItem')
    field = _child(item, 'statisticalValue')
    return (spec.get('record_type') == 'EX' and root.get('path') == 'IE515.Declaration'
            and shipment.get('path') == 'IE515.Declaration.GoodsShipment'
            and shipment.get('min') == shipment.get('max') == 1
            and item.get('path') == 'IE515.Declaration.GoodsShipment.GoodsItem'
            and item.get('min') == 1 and item.get('max') == 999
            and field.get('path') == 'IE515.Declaration.GoodsShipment.GoodsItem.statisticalValue'
            and field.get('min') == 0 and field.get('max') == 1
            and field.get('source_page') == 141 and field.get('de') == '99 06 000 000'
            and field.get('rules') == ['R582LT', 'R905LT', RULE]
            and field.get('facets') == FACETS and field.get('children') == []
            and all(n.get('system') is False for n in (shipment, item, field)))


def _decimal(raw):
    # XML decimal lexical/value facets, never Python Unicode whitespace or
    # active Decimal context normalization. Keep the user's bytes unchanged.
    lexical = re.sub(r'[ \t\r\n]+', ' ', raw).strip(' ')
    if not re.fullmatch(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)', lexical):
        return None
    try:
        value = Decimal(lexical)
    except InvalidOperation:
        return None
    parts = value.as_tuple()
    digits, exponent = parts.digits, parts.exponent
    if any(digits):
        end = len(digits)
        while digits[end - 1] == 0:
            end -= 1
            exponent += 1
        fractional = max(0, -exponent)
        total = max(end + max(0, exponent), fractional)
        if fractional > 2 or total > 16:
            return None
    return value


def validate_statistical_conditions(spec, tree, existing_issues=(), unavailable_lists=()):
    if spec.get('id') != 'ex-ie515-3.10':
        return [], [], {'rules': [], 'complete': False, 'notes': []}
    checks = FieldChecks(spec, existing_issues, unavailable_lists, FIELD_PAGES)
    bound = _bound(spec)
    shipments = rows(tree, 'GoodsShipment')
    entries = [(f'Declaration/GoodsShipment[{sn}]/GoodsItem[{gi}]', item)
               for sn, shipment in enumerate(shipments, 1)
               for gi, item in enumerate(rows(shipment, 'GoodsItem'), 1)]
    if not entries:
        entries = [('Declaration/GoodsShipment[1]/GoodsItem[1]', None)]
    for parent, item in entries:
        path = parent + '/statisticalValue[1]'
        if re.sub(r'\[\d+\]', '', path) not in checks.schemas:
            path = parent if re.sub(r'\[\d+\]', '', parent) in checks.schemas else 'Declaration'
        fields = rows(item, 'statisticalValue') if item else []
        pending = (not bound or len(shipments) != 1 or item is None or len(fields) > 1)
        raw = fields[0].get('text', '') if len(fields) == 1 else ''
        pending = pending or (fields and (fields[0].get('children') or not isinstance(raw, str)))
        invalid = path in checks.invalid or parent + '/statisticalValue' in checks.invalid
        if pending or invalid:
            checks.condition(path, RULE, 'pending', 'Statistinės vertės taikymas arba reikšmė dar nepatikrinti.')
        elif not raw or not raw.strip(' \t\r\n'):
            checks.condition(path, RULE, 'optional', 'R1185 tikrina įvestą vertę; jos privalomumą atskirai tikrina R905.')
        else:
            number = _decimal(raw)
            condition = checks.condition(path, RULE, 'pending' if number is None else 'constraint',
                                         'Įvesta prekės statistinė vertė turi būti didesnė už nulį; vertė neapskaičiuojama.')
            if number is not None and number <= 0:
                checks.issue(condition, 'Prekės statistinė vertė turi būti didesnė už nulį.')
    return checks.issues, checks.conditions, {'rules': [RULE], 'complete': False,
        'notes': ['R1185 tikrina tik įvestos statistinės vertės teigiamumą; privalomumas, vertės nustatymas ir visa verslo aprėptis atskiri.']}
