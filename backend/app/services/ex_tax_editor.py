"""Draft editor consistency only: totals and review after field 46 changes.

No tariff lookup, tax assessment or payable=calculated assumption. Existing
iMDAS R916/917/918/1130/1131 checks still validate the canonical tax bases.
"""
from decimal import Decimal, InvalidOperation, localcontext
import re


def _rows(n, tag):
    return [c for c in n.get('children', []) if c['tag'] == tag]


def _value(n, tag):
    return next((c.get('text', '') for c in _rows(n, tag)), '')


def _decimal(text):
    if not re.fullmatch(r'\d+(?:\.\d+)?', text):
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def validate_tax_editor(identifier, tree):
    if identifier != 'ex-ie515-3.10':
        return []
    issues = []
    def issue(path, code, message):
        issues.append({'path': path, 'label': '47 · Mokesčiai', 'message': message,
                       'de': None, 'rules': [], 'code': code})
    for si, shipment in enumerate(_rows(tree, 'GoodsShipment'), 1):
        for gi, goods in enumerate(_rows(shipment, 'GoodsItem'), 1):
            path = f'Declaration/GoodsShipment[{si}]/GoodsItem[{gi}]'
            taxes = _rows(goods, 'DutiesAndTaxes')
            if not taxes:
                continue
            values = [_decimal(_value(t, 'payableTaxAmount')) for t in taxes]
            total = _decimal(_value(goods, 'totalDutiesAndTaxesAmount'))
            if total is not None and all(v is not None for v in values):
                with localcontext() as ctx:
                    ctx.prec = 60
                    expected = sum(values, Decimal(0))
                if total != expected:
                    issue(path+'/totalDutiesAndTaxesAmount[1]', 'EX_TAX_TOTAL',
                          f'Bendra suma nesutampa su šios prekės mokėtinų mokesčių suma ({expected}). Atverkite 47 laukelį ir pritaikykite patikslintus duomenis.')
            review = goods.get('paper_data', {}).get('tax_review')
            if review is not None:
                before, now = review.get('statistical_value', ''), _value(goods, 'statisticalValue')
                a, b = _decimal(before), _decimal(now)
                if before != now and (a is None or b is None or a != b):
                    issue(path+'/DutiesAndTaxes', 'EX_TAX_REVIEW',
                          '46 laukelio vertė pasikeitė po mokesčių peržiūros. Patikrinkite 47 laukelio pagrindus ir sumas, tada pritaikykite juos iš naujo.')
    return issues
