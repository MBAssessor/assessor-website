"""IE515 R1199LT, iMDAS 3.10 volume III p.510, field p.149.

Only 24CMP tax-base units are covered. Every actual tax/base is inspected,
independently of tax type. This module never changes declaration data.
"""
from contextlib import closing
from datetime import date
import json
import re
import sqlite3

from app.services.ex_goods_validation import FieldChecks, SNAPSHOT, dated_lists, rows, value

PAGES = {'R1199LT': [510]}


def unit_flags(day):
    """Return active unit -> national flag; missing/invalid metadata is unknown."""
    try:
        if not SNAPSHOT.is_file():
            return None
        with closing(sqlite3.connect(SNAPSHOT.as_uri() + '?mode=ro', uri=True)) as db:
            catalog = db.execute("SELECT kind,count FROM lists WHERE id='24CMP'").fetchone()
            if not catalog or catalog[0] != 'SimpleItem' or not catalog[1]:
                return None
            if db.execute("SELECT count(*) FROM entries WHERE list_id='24CMP'").fetchone()[0] != catalog[1]:
                return None
            entries = db.execute("SELECT code,attributes FROM entries WHERE list_id='24CMP' AND (valid_from='' OR valid_from<=?) AND (valid_to='' OR valid_to>=?)", (day, day)).fetchall()
        if not entries:
            return None
        flags = {}
        for code, raw in entries:
            item = json.loads(raw)
            if not isinstance(item, dict) or item.get('code') != code:
                return None
            if not isinstance(code, str) or not re.fullmatch(r'[A-Z0-9]{1,4}', code):
                return None
            flag = item.get('national', '0')
            if flag not in ('0', '1') or (code in flags and flags[code] != flag):
                return None
            flags[code] = flag
        return flags
    except (OSError, sqlite3.Error, ValueError, TypeError):
        return None


def validate_national_units(spec, tree, existing_issues=(), unavailable_lists=()):
    if spec['id'] != 'ex-ie515-3.10':
        return [], [], {'rules': [], 'complete': False, 'notes': []}
    checks = FieldChecks(spec, existing_issues, unavailable_lists, PAGES)
    day = date.today().isoformat()
    fields = []
    for si, shipment in enumerate(rows(tree, 'GoodsShipment'), 1):
        for gi, item in enumerate(rows(shipment, 'GoodsItem'), 1):
            for ti, tax in enumerate(rows(item, 'DutiesAndTaxes'), 1):
                for bi, base in enumerate(rows(tax, 'TaxBase'), 1):
                    if value(base, 'measurementUnitAndQualifier'):
                        parent = f'Declaration/GoodsShipment[{si}]/GoodsItem[{gi}]/DutiesAndTaxes[{ti}]/TaxBase[{bi}]'
                        fields.append((base, parent))
    missing = set()
    if fields:
        try:
            codes, absent = dated_lists({'COL'}, day)
        except (OSError, sqlite3.Error):
            codes, absent = {}, ['COL']
        missing.update(absent)
        checks.unavailable.update(absent)
        offices = rows(tree, 'CustomsOfficeOfPresentation')
        office = checks.known(offices[0], 'Declaration/CustomsOfficeOfPresentation[1]', 'referenceNumber') if len(offices) == 1 and len(rows(offices[0], 'referenceNumber')) == 1 else None
        if office not in codes.get('COL', set()) or not re.fullmatch(r'[A-Z]{2}[A-Z0-9]{6}', office or ''):
            office = None
        flags = None if {'24CMP', 'snapshot'} & checks.unavailable else unit_flags(day)
        if flags is None:
            missing.add('24CMP')
        for base, parent in fields:
            path = parent + '/measurementUnitAndQualifier[1]'
            unit = checks.known(base, parent, 'measurementUnitAndQualifier') if len(rows(base, 'measurementUnitAndQualifier')) == 1 else None
            if flags is None or unit not in flags:
                status = 'pending'
                reason = 'Nacionalinio vieneto ribojimui patikrinti reikia galiojančio 24CMP kodo ir patikimų jo national požymio duomenų.'
            elif flags[unit] != '1':
                status = 'optional'
                reason = 'Šis 24CMP vienetas nepažymėtas nacionaliniu; R1199LT jo neriboja. Kitos vieneto taikymo taisyklės tikrinamos atskirai.'
            elif office is None:
                status = 'pending'
                reason = 'Nacionalinio 24CMP vieneto taikymui nustatyti reikia vienos galiojančios prekių pateikimo muitinės įstaigos (COL).'
            elif office.startswith('LT'):
                status = 'optional'
                reason = 'Prekių pateikimo muitinės įstaiga yra Lietuvoje; R1199LT nacionalinio vieneto nedraudžia.'
            else:
                status = 'prohibited'
                reason = f'Prekių pateikimo muitinės įstaiga {office} yra ne Lietuvoje. Nacionaliniu (national=1) pažymėtas 24CMP vienetas {unit} negali būti naudojamas.'
            condition = checks.condition(path, 'R1199LT', status, reason)
            if status == 'prohibited':
                checks.issue(condition, reason + ' Patikrinkite pateikimo įstaigą ir šios mokesčio bazės vienetą.')
    return checks.issues, checks.conditions, {
        'rules': list(PAGES), 'complete': False, 'on': day,
        'unavailable_lists': sorted(missing),
        'pending_fields': sum(c['status'] == 'pending' for c in checks.conditions),
        'notes': ['Kai prekių pateikimo muitinės įstaiga ne Lietuvoje, tikrinamas kiekvienos mokesčio bazės 24CMP vieneto nacionalinis požymis. Duomenys automatiškai nekeičiami.'] if fields else [],
    }
