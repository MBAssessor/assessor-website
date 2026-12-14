"""Bind a proposal to unique references in the same saved declaration scope.

Repeat-group position and sequence numbers are not document identity. This
helper never edits a declaration, changes source numbers, or crosses item scope.
"""
from copy import deepcopy
import re

_PARENT = re.compile(r'(Declaration/GoodsShipment\[1\](?:/Consignment\[1\]|/GoodsItem\[[1-9][0-9]*\])?)/(SupportingDocument|TransportDocument)\[[1-9][0-9]?\]\Z')


def _leaf(node, tag):
    values = [c for c in node.get('children', []) if c.get('tag') == tag]
    return values[0].get('text') if len(values) == 1 and not values[0].get('children') else None


def _match(tree, path, code, number):
    match = _PARENT.fullmatch(path)
    if not match or not isinstance(code, str) or not isinstance(number, str):
        return None
    prefix, tag = match.groups()
    if (tag == 'TransportDocument') != prefix.endswith('/Consignment[1]'):
        return None
    parent = tree
    for segment in prefix.split('/')[1:]:
        name, _, index = segment.partition('[')
        values = [c for c in parent.get('children', []) if c.get('tag') == name]
        position = int(index.rstrip(']')) if index else 1
        if len(values) < position:
            return None
        parent = values[position-1]
    siblings = [c for c in parent.get('children', []) if c.get('tag') == tag]
    matches = [(i, n) for i, n in enumerate(siblings, 1)
               if _leaf(n, 'type') == code and _leaf(n, 'referenceNumber') == number]
    if len(matches) != 1:
        return None
    sequence = _leaf(matches[0][1], 'sequenceNumber')
    if not isinstance(sequence, str) or not re.fullmatch(r'[1-9][0-9]{0,4}', sequence):
        return None
    if sum(_leaf(n, 'sequenceNumber') == sequence for n in siblings) != 1:
        return None
    return f'{prefix}/{tag}[{matches[0][0]}]', sequence


def bind_report(report, saved):
    result = deepcopy(report)
    grouped = {}
    for item in result.get('fields', []):
        parent, _, name = item.get('path', '').rpartition('/')
        grouped.setdefault(parent, {}).setdefault(name, []).append(item.get('value'))
    for item in result.get('fields', []):
        parent, _, name = item.get('path', '').rpartition('/')
        identity = grouped[parent]
        code, number = identity.get('type', []), identity.get('referenceNumber', [])
        match = _match(saved, parent, code[0], number[0]) if len(code) == len(number) == 1 else None
        item['proposal_path'] = item['path']
        item['reference_binding_state'] = 'matched' if match else 'missing_or_ambiguous'
        if match:
            item['path'] = match[0] + '/' + name
            if name == 'sequenceNumber':
                item['proposal_value'] = item['value']
                item['value'] = match[1]
    for item in result.get('local_dates', []):
        value = item.get('value') or {}
        match = _match(saved, item.get('path', ''), value.get('type'), value.get('reference_number'))
        item['proposal_path'] = item['path']
        item['reference_binding_state'] = 'matched' if match else 'missing_or_ambiguous'
        if match:
            item['path'] = match[0]
    return result
