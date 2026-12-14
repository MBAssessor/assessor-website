"""EX editor-only goods, invoice and manual cost sources, outside customs XML."""

import copy
import json
import re
from datetime import date, datetime
from uuid import UUID, uuid5

from fastapi import HTTPException


UNSET = object()
_PATH = re.compile(r"Declaration/GoodsShipment\[([1-9][0-9]*)\]/GoodsItem\[([1-9][0-9]*)\]\Z")
_AMOUNT = re.compile(r"[0-9]+(?:\.[0-9]+)?\Z")
_GOODS_KEYS = ('goods_identity_v1', 'mif_item_invoice_v1', 'mif_non_insurance_costs_v1')
FX_CONTEXT_KEY = 'valuation_fx_context_v1'
_KEYS = (*_GOODS_KEYS, FX_CONTEXT_KEY)
_SHIPMENT = 'Declaration/GoodsShipment[1]'


def goods_paths(tree):
    """Resolve only actual EX goods rows using their current indexed positions."""
    paths = {}
    shipment_index = 0
    for shipment in tree.get('children', []):
        if shipment.get('tag') != 'GoodsShipment':
            continue
        shipment_index += 1
        item_index = 0
        for item in shipment.get('children', []):
            if item.get('tag') != 'GoodsItem':
                continue
            item_index += 1
            paths[f'Declaration/GoodsShipment[{shipment_index}]/GoodsItem[{item_index}]'] = item
    return paths


def _uuid(value):
    try:
        result = UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        raise HTTPException(422, 'Netinkamas prekės tapatybės UUID.') from None
    if str(result) != str(value).lower():
        raise HTTPException(422, 'Prekės UUID turi būti pilnas standartinis UUID.')
    return str(result)


def _identities(tree, rows):
    if not isinstance(rows, list):
        raise HTTPException(422, 'Netinkamas EX prekių tapatybių sąrašas.')
    actual = goods_paths(tree)
    seen_ids, seen_paths, out = set(), set(), []
    for row in rows:
        if not isinstance(row, dict) or set(row) != {'goods_id', 'path'}:
            raise HTTPException(422, 'Netinkama EX prekės tapatybė.')
        gid, path = _uuid(row['goods_id']), row['path']
        if not isinstance(path, str) or not _PATH.fullmatch(path) or path not in actual:
            raise HTTPException(422, 'Prekės tapatybė turi rodyti esamą indeksuotą EX prekės kelią.')
        if gid in seen_ids or path in seen_paths:
            raise HTTPException(422, 'Pasikartojanti prekės tapatybė arba kelias.')
        seen_ids.add(gid)
        seen_paths.add(path)
        out.append({'goods_id': gid, 'path': path})
    if seen_paths != set(actual):
        raise HTTPException(422, 'Kiekvienai EX prekei reikia vienos tapatybės.')
    return out


def _invoices(rows, ids):
    if not isinstance(rows, list):
        raise HTTPException(422, 'Netinkamas MIF sąskaitų sąrašas.')
    seen, out = set(), []
    for row in rows:
        if not isinstance(row, dict) or set(row) != {'goods_id', 'invoice_amount_text'}:
            raise HTTPException(422, 'Netinkamas prekės MIF sąskaitos įrašas.')
        gid = _uuid(row['goods_id'])
        value = row['invoice_amount_text']
        if gid not in ids or gid in seen:
            raise HTTPException(422, 'MIF suma turi rodyti vieną esamą prekę.')
        if value is not None and (not isinstance(value, str) or len(value) > 200 or not _AMOUNT.fullmatch(value)):
            raise HTTPException(422, 'MIF suma turi būti tikslus neneigiamas dešimtainis tekstas.')
        seen.add(gid)
        out.append({'goods_id': gid, 'invoice_amount_text': value})
    return out


def _amount(value):
    if value is not None and (not isinstance(value, str) or len(value) > 200 or not _AMOUNT.fullmatch(value)):
        raise HTTPException(422, 'MIF papildomų išlaidų suma turi būti tikslus neneigiamas dešimtainis tekstas arba null.')
    return value


def _costs(tree, value, identities):
    """Validate the complete manual source without calculating or rebalancing it."""
    if not isinstance(value, dict) or set(value) != {'shipment_path', 'mode', 'lines'}:
        raise HTTPException(422, 'Netinkamas MIF ne draudimo išlaidų objektas.')
    shipments = [node for node in tree.get('children', []) if node.get('tag') == 'GoodsShipment']
    if len(shipments) != 1 or value['shipment_path'] != _SHIPMENT or value['mode'] != 'manual':
        raise HTTPException(422, 'Rankinės MIF išlaidos galimos tik vienai EX siuntai.')
    lines = value['lines']
    if not isinstance(lines, list) or len(lines) > 100:
        raise HTTPException(422, 'MIF išlaidų eilučių turi būti ne daugiau kaip 100.')
    valid_goods = {row['goods_id'] for row in identities if row['path'].startswith(_SHIPMENT + '/GoodsItem[')}
    seen_lines, clean_lines = set(), []
    for line in lines:
        if (not isinstance(line, dict) or not {'line_id', 'label', 'items'} <= set(line)
                or set(line) - {'line_id', 'label', 'total_amount_text', 'items'}):
            raise HTTPException(422, 'Netinkama MIF išlaidų eilutė.')
        line_id = _uuid(line['line_id'])
        label = line['label']
        items = line['items']
        if line_id in seen_lines or not isinstance(label, str) or not 1 <= len(label) <= 120 or not isinstance(items, list):
            raise HTTPException(422, 'Pasikartojantis ID, netinkamas aprašymas arba prekės išlaidų sąrašas.')
        seen_lines.add(line_id)
        seen_goods, clean_items = set(), []
        for item in items:
            if not isinstance(item, dict) or set(item) != {'goods_id', 'amount_text'}:
                raise HTTPException(422, 'Netinkamas prekės MIF išlaidų įrašas.')
            goods_id = _uuid(item['goods_id'])
            if goods_id not in valid_goods or goods_id in seen_goods:
                raise HTTPException(422, 'MIF išlaida turi rodyti vieną esamą tos siuntos prekę.')
            seen_goods.add(goods_id)
            clean_items.append({'goods_id': goods_id, 'amount_text': _amount(item['amount_text'])})
        clean_line = {'line_id': line_id, 'label': label, 'items': clean_items}
        if 'total_amount_text' in line:
            clean_line['total_amount_text'] = _amount(line['total_amount_text'])
        clean_lines.append(clean_line)
    return {'shipment_path': _SHIPMENT, 'mode': 'manual', 'lines': clean_lines}


def _movement_shape(item):
    """A moved old identity may retain its content; row ordinals are positional."""
    node = copy.deepcopy(item)
    node['children'] = [child for child in node.get('children', [])
                        if child.get('tag') not in ('goodsItemNumber', 'declarationGoodsItemNumber')]
    return node


def _reconcile_goods_metadata(tree, identities=UNSET, invoices=UNSET, costs=UNSET, old_meta=None, old_tree=None):
    """Return metadata keys to store, preserving omitted legacy values safely.

    The caller must run this on the canonical cleaned EX tree. A change to a
    known old goods row requires the client to state the complete identity map.
    """
    old_meta = old_meta or {}
    old_ids = old_meta.get('goods_identity_v1', UNSET)
    old_invoices = old_meta.get('mif_item_invoice_v1', UNSET)
    old_costs = old_meta.get('mif_non_insurance_costs_v1', UNSET)
    if all(value is UNSET for value in (identities, invoices, costs, old_ids, old_invoices, old_costs)):
        return {}
    if identities is UNSET:
        if old_ids is UNSET:
            raise HTTPException(422, 'MIF sumai reikia aiškių visų EX prekių tapatybių.')
        identities = old_ids
        if old_tree is not None and goods_paths(old_tree) != goods_paths(tree):
            raise HTTPException(409, 'Pakeistai prekių struktūrai atsiųskite visas atnaujintas tapatybes.')
    clean_ids = _identities(tree, identities)
    id_set = {row['goods_id'] for row in clean_ids}
    if old_ids is not UNSET and old_tree is not None:
        previous = _identities(old_tree, old_ids)
        previous_paths = {row['goods_id']: row['path'] for row in previous}
        if old_tree == tree and previous_paths != {row['goods_id']: row['path'] for row in clean_ids}:
            raise HTTPException(422, 'Nekintant deklaracijos medžiui esamų prekių tapatybių perrišti negalima.')
        before_items, after_items = goods_paths(old_tree), goods_paths(tree)
        previous_shapes = {}
        for prior in previous:
            shape = json.dumps(_movement_shape(before_items[prior['path']]), sort_keys=True, separators=(',',':'))
            previous_shapes.setdefault(shape, []).append(prior['goods_id'])
        for row in clean_ids:
            if row['goods_id'] not in previous_paths:
                continue
            shape = json.dumps(_movement_shape(after_items[row['path']]), sort_keys=True, separators=(',',':'))
            # A uniquely identifiable old row must keep its own identity on a move.
            # Other content edits, including an edited survivor after removal, remain valid.
            matches = previous_shapes.get(shape, [])
            if len(matches) == 1 and matches[0] != row['goods_id']:
                raise HTTPException(422, 'Prekės turinys atitinka kitą ankstesnę prekę. Atnaujinkite prekių tapatybių susiejimą.')
    result = {'goods_identity_v1': clean_ids}
    if invoices is UNSET:
        if old_invoices is not UNSET:
            if old_ids is UNSET:
                raise HTTPException(422, 'Ankstesnis MIF šaltinis neturi prekės tapatybės.')
            old_clean = _invoices(old_invoices, {_uuid(row['goods_id']) for row in old_ids})
            result['mif_item_invoice_v1'] = [row for row in old_clean if row['goods_id'] in id_set]
    else:
        result['mif_item_invoice_v1'] = _invoices(invoices, id_set)
    if costs is UNSET:
        if old_costs is not UNSET:
            if old_ids is UNSET or old_tree is None:
                raise HTTPException(422, 'Ankstesnėms MIF išlaidoms trūksta prekių tapatybių.')
            previous_costs = _costs(old_tree, old_costs, _identities(old_tree, old_ids))
            retained = copy.deepcopy(previous_costs)
            for line in retained['lines']:
                line['items'] = [item for item in line['items'] if item['goods_id'] in id_set]
            result['mif_non_insurance_costs_v1'] = _costs(tree, retained, clean_ids)
    else:
        result['mif_non_insurance_costs_v1'] = _costs(tree, costs, clean_ids)
    return result


def _copied_goods_metadata(meta, tree, request_id):
    """Copy the selected saved version, with deterministic new IDs for replay."""
    if not any(key in meta for key in _GOODS_KEYS):
        return {}
    if 'goods_identity_v1' not in meta:
        raise HTTPException(422, 'Šaltinio EX prekių tapatybių nėra.')
    source = _identities(tree, meta['goods_identity_v1'])
    replacements = {row['goods_id']: str(uuid5(request_id, row['goods_id'])) for row in source}
    result = {'goods_identity_v1': [{'goods_id': replacements[row['goods_id']], 'path': row['path']} for row in source]}
    if 'mif_item_invoice_v1' in meta:
        invoice_rows = _invoices(meta['mif_item_invoice_v1'], set(replacements))
        result['mif_item_invoice_v1'] = [
            {'goods_id': replacements[row['goods_id']], 'invoice_amount_text': row['invoice_amount_text']}
            for row in invoice_rows]
    if 'mif_non_insurance_costs_v1' in meta:
        costs = _costs(tree, meta['mif_non_insurance_costs_v1'], source)
        result['mif_non_insurance_costs_v1'] = {
            'shipment_path': _SHIPMENT, 'mode': 'manual',
            'lines': [
                {'line_id': str(uuid5(request_id, 'mif-non-insurance-line:' + line['line_id'])),
                 'label': line['label'],
                 **({'total_amount_text': line['total_amount_text']} if 'total_amount_text' in line else {}),
                 'items': [{'goods_id': replacements[item['goods_id']], 'amount_text': item['amount_text']}
                           for item in line['items']]}
                for line in costs['lines']
            ]
        }
    return result


def _invoice_currency(tree):
    nodes = [n for n in tree.get('children', []) if n.get('tag') == 'invoiceCurrency']
    if len(nodes) != 1 or nodes[0].get('children'):
        return None
    value = nodes[0].get('text')
    return value if isinstance(value, str) and re.fullmatch(r'[A-Z]{3}', value) else None


def _fx_date(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
        raise HTTPException(422, 'Preliminari kurso data turi būti YYYY-MM-DD.')
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise HTTPException(422, 'Netikra preliminari kurso data.') from None
    if parsed.year < 1900:
        raise HTTPException(422, 'Netinkama preliminari kurso data.')
    return parsed


def fx_selection(value, currency):
    """Normalize operator intent; a client quote is never an authority."""
    required = {'state', 'lookup_date', 'date_basis', 'currency'}
    if (not isinstance(value, dict) or not required <= value.keys()
            or value.keys() - required - {'quote'}):
        raise HTTPException(422, 'Netinkamas preliminarus kurso kontekstas.')
    if value['state'] != 'provisional' or value['date_basis'] not in ('expected_goods_presentation', 'preparation_day'):
        raise HTTPException(422, 'Galimas tik preliminarus parengimo arba numatomo prekių pateikimo datos kontekstas.')
    _fx_date(value['lookup_date'])
    if not currency or value['currency'] != currency:
        raise HTTPException(422, 'Kurso valiuta turi sutapti su vienintele sąskaitos valiuta.')
    if 'quote' in value and not isinstance(value['quote'], dict):
        raise HTTPException(422, 'Nežinomo kurso quote negali būti null; praleiskite jį.')
    return {key: value[key] for key in ('state', 'lookup_date', 'date_basis', 'currency')}


def _lookup_fx(currency, on):
    from app.services.customs_fx import lookup_rate
    return lookup_rate(currency, on=on)


def _verified_quote(quote, currency, on):
    """Bound the existing reader's response without contractual XML facets."""
    if not isinstance(quote, dict) or quote.get('available') is not True:
        return None
    if quote.get('currency') != currency or quote.get('on') != on or quote.get('quote_direction') != 'FOREIGN_CURRENCY_UNITS_PER_EUR':
        return None
    rate = quote.get('rate')
    source = quote.get('source')
    if (not isinstance(rate, str) or not re.fullmatch(r'(?:0|[1-9][0-9]*)(?:\.[0-9]+)?', rate)
            or not re.search(r'[1-9]', rate) or not isinstance(source, dict)):
        return None
    identity = (currency == 'EUR' and rate == '1' and source.get('rule') == 'EUR=1 identity'
                and source.get('url') is None and source.get('sha256') is None)
    official = (isinstance(source.get('url'), str) and re.match(r'https://(?:www\.)?lrmuitine\.lt/', source['url'])
                and isinstance(source.get('sha256'), str) and re.fullmatch(r'[a-f0-9]{64}', source['sha256']))
    if not (identity or official) or not isinstance(quote.get('version'), str) or not quote['version']:
        return None
    try:
        if not _fx_date(quote.get('valid_from')) <= _fx_date(on) <= _fx_date(quote.get('valid_to')):
            return None
        if not isinstance(quote.get('checked_at'), str) or datetime.fromisoformat(quote['checked_at'].replace('Z', '+00:00')).tzinfo is None:
            return None
    except (HTTPException, ValueError):
        return None
    return {key: copy.deepcopy(quote[key]) for key in (
        'rate', 'quote_direction', 'valid_from', 'valid_to', 'version', 'source', 'checked_at', 'on')}


def reconcile_ex_metadata(tree, identities=UNSET, invoices=UNSET, costs=UNSET,
                          old_meta=None, old_tree=None, *, valuation_fx_context=UNSET):
    result = _reconcile_goods_metadata(tree, identities, invoices, costs, old_meta, old_tree)
    old = (old_meta or {}).get(FX_CONTEXT_KEY, UNSET)
    currency = _invoice_currency(tree)
    if valuation_fx_context is UNSET:
        if old is not UNSET and currency:
            # A historical snapshot is retained only for its original selection.
            retained = copy.deepcopy(old)
            if retained.get('currency') != currency:
                retained['currency'] = currency
                retained.pop('quote', None)
            fx_selection(retained, currency)
            result[FX_CONTEXT_KEY] = retained
        return result
    selected = fx_selection(valuation_fx_context, currency)
    quote = _lookup_fx(currency, _fx_date(selected['lookup_date']))
    # lookup_rate validates the local immutable snapshot, provenance and today's
    # freshness. No client rate/hash, refresh, XML write or final valuation here.
    verified = _verified_quote(quote, currency, selected['lookup_date'])
    if verified is not None:
        selected['quote'] = verified
    result[FX_CONTEXT_KEY] = selected
    return result


def copied_ex_metadata(meta, tree, request_id):
    result = _copied_goods_metadata(meta, tree, request_id)
    if FX_CONTEXT_KEY in meta:
        result[FX_CONTEXT_KEY] = fx_selection(meta[FX_CONTEXT_KEY], _invoice_currency(tree))
    return result


def metadata_present(meta):
    return {key: meta[key] for key in _KEYS if key in meta}
