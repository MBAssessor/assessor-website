"""Read-only dated supplementary-unit associations from the existing snapshot.

Not a classifier, not R1028 requiredness, not permission to submit. The local
snapshot's exact bytes are identified in every result; freshness is not claimed.
No invoice unit alias, conversion, or caller-provided conditions are trusted.
"""
from contextlib import closing
from datetime import date
import hashlib
import json
from pathlib import Path
import re
import sqlite3

# Resolve the shared data artifact directly. Some deployed catalog revisions
# include this snapshot without the Desktop-only commodity-validator module.
SNAPSHOT = Path(__file__).resolve().parents[2] / 'customs/reference/imdas-20260925.sqlite'


def _day(value):
    if type(value) is not str or date.fromisoformat(value).isoformat() != value:
        raise ValueError('shipment_reference_date_invalid')
    return value


def _interval(start, end):
    if type(start) is not str or type(end) is not str:
        raise ValueError('reference_interval_invalid')
    if start:
        _day(start)
    if end:
        _day(end)
    if start and end and start > end:
        raise ValueError('reference_interval_invalid')


def _active(start, end, on):
    return (not start or start <= on) and (not end or end >= on)


def _table(db, name, kind):
    metadata = db.execute('SELECT kind,count FROM lists WHERE id=?', (name,)).fetchone()
    if (metadata is None or metadata[0] != kind or type(metadata[1]) is not int
            or not 1 <= metadata[1] <= 100000):
        raise ValueError('reference_list_unavailable')
    rows = db.execute('SELECT code,valid_from,valid_to,attributes FROM entries WHERE list_id=?',
                      (name,)).fetchall()
    if len(rows) != metadata[1]:
        raise ValueError('reference_list_incomplete')
    parsed = []
    for code, start, end, raw in rows:
        _interval(start, end)
        attributes = json.loads(raw)
        if type(code) is not str or not code or type(attributes) is not dict:
            raise ValueError('reference_row_invalid')
        if ('validFrom' in attributes and attributes['validFrom'] != start
                or 'validTo' in attributes and attributes['validTo'] != end):
            raise ValueError('reference_dates_inconsistent')
        parsed.append((code, start, end, attributes))
    return parsed


def lookup_requirements(lines, *, on=None, destination=None):
    """Return line_id -> {state,code,date,unit,source} for reviewed 8/10-digit codes.

    `optional` means one dated, known export unit association exists. It does not
    decide whether the declaration type requires that unit. `prohibited` is
    emitted only after an internally complete, valid active correlation table
    proves no applicable association. All missing/corrupt/ambiguous cases are
    unknown. Rows without a usable CN code are omitted, never padded/guessed.
    """
    on = _day(date.today().isoformat() if on is None else on)
    if (type(lines) is not list or len(lines) > 200
            or destination is not None and (type(destination) is not str
                or not re.fullmatch(r'[A-Z]{2}', destination))):
        raise ValueError('shipment_reference_input_invalid')
    result, seen = {}, set()
    for row in lines:
        if (type(row) is not dict or type(row.get('line_id')) is not str
                or not row['line_id'] or row['line_id'] in seen):
            raise ValueError('shipment_reference_line_invalid')
        identity = row['line_id']; seen.add(identity)
        code = row.get('hs_code')
        if type(code) is str and re.fullmatch(r'[0-9]{8}(?:[0-9]{2})?', code):
            result[identity] = {'state': 'unknown', 'code': code[:8] + '00',
                                'date': on, 'unit': None, 'source': 'unavailable'}
    if not result:
        return result
    try:
        before = SNAPSHOT.stat()
        with SNAPSHOT.open('rb') as source:
            digest = hashlib.file_digest(source, 'sha256').hexdigest()
        for value in result.values():
            value['source'] = digest
        with closing(sqlite3.connect(SNAPSHOT.resolve().as_uri() + '?mode=ro', uri=True)) as db:
            db.execute('PRAGMA query_only=ON')
            db.execute('BEGIN')
            correlations = _table(db, '46LT', 'Correlation')
            # 24CMP is the existing AES measurement-unit list; 228NOV/473COM
            # describe other contexts and are not substitutes for missing AES.
            units = _table(db, '24CMP', 'SimpleItem')
            known_units = set()
            for code, start, end, attributes in units:
                if attributes.get('code') != code:
                    raise ValueError('reference_unit_invalid')
                if _active(start, end, on):
                    known_units.add(code)
            if not known_units:
                return result
            active = []
            for _, start, end, attributes in correlations:
                code = attributes.get('code1')
                direction = attributes.get('code6')
                if type(code) is not str or not re.fullmatch(r'[0-9]{10}', code) or direction not in {'0', '1'}:
                    raise ValueError('reference_correlation_invalid')
                if direction == '0':
                    continue
                unit, country = attributes.get('code2'), attributes.get('code4', '')
                if (type(unit) is not str or not unit or unit != unit.strip()
                        or type(country) is not str
                        or country != '' and not re.fullmatch(r'[A-Z]{2}', country)):
                    raise ValueError('reference_correlation_invalid')
                if _active(start, end, on):
                    active.append((code, unit, country))
            if not active:
                return result
            for value in result.values():
                applicable, uncertain = set(), False
                for code, unit, country in active:
                    if code != value['code']:
                        continue
                    if country and destination is None:
                        uncertain = True
                    elif country == '' or country == destination:
                        if unit in known_units:
                            applicable.add(unit)
                        else:
                            uncertain = True
                if not uncertain and len(applicable) == 1:
                    value.update(state='optional', unit=next(iter(applicable)))
                elif not uncertain and not applicable:
                    value['state'] = 'prohibited'
        after = SNAPSHOT.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise ValueError('reference_snapshot_changed')
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError):
        for value in result.values():
            value.update(state='unknown', unit=None)
    return result
