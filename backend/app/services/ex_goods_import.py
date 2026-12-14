"""Read-only EX goods file parsing and preview. Does not create or update records."""
from app.services.ex_goods_groups import group_field,normalize_group_value,validate_group_slots,CATALOG as GROUP_CATALOG
import json
import base64, hashlib
from typing import Literal
import re
import unicodedata
from decimal import Decimal
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictBool
from app.services.party_import import FileIn, MAX_BYTES, MAX_ROWS, parse_file

FIELDS = {
    'goods_number': 'Prekės numeris', 'description': 'Prekės aprašymas',
    'commodity_code': 'Prekės kodas', 'origin': 'Kilmės šalis',
    'gross_mass': 'Bruto masė', 'net_mass': 'Neto masė',
    'statistical_value': '46 · Statistinė vertė (EUR)', 'invoice_amount': '42 · Faktūrinė vertė', 'supplementary_units': 'Papildomas kiekis',
    'package_type': 'Pakuotės rūšis', 'package_count': 'Pakuočių skaičius',
    'package_marks': 'Ženklai ir numeriai', 'requested_procedure': 'Prašoma procedūra',
    'previous_procedure': 'Ankstesnė procedūra',
}
DECIMALS = {'gross_mass': (16, 6, False), 'net_mass': (16, 6, True),
            'supplementary_units': (16, 6, True), 'invoice_amount': (16, 2, False), 'statistical_value': (16, 2, False)}
WARNING = ('Importas papildo juodraštį. Klasifikatorių, procedūrų derinių ir kitų muitinės '
           'taisyklių patikrą atlikite deklaracijoje prieš ją naudodami.')


class GoodsFileIn(FileIn):
    first_row_is_header: StrictBool = True


class GoodsTableIn(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    rows: list[list[str]] = Field(min_length=1, max_length=MAX_ROWS)
    mapping: dict[str, StrictInt]
    data_start_row: Literal[1, 2] = 2
    constants: dict[str,str] = Field(default_factory=dict,max_length=60)
    row_numbers: list[StrictInt] | None = None


def fail(message):
    raise HTTPException(422, message)


def decimal_value(value, field):
    digits, fraction, positive = DECIMALS[field]
    if not re.fullmatch(r'[0-9]+(?:[.,][0-9]+)?', value):
        raise ValueError(f'{FIELDS[field]}: įrašykite skaičių be tūkstančių skirtukų ir eksponentės.')
    value = value.replace(',', '.')
    whole, _, rest = value.partition('.')
    whole = whole.lstrip('0') or '0'
    rest = rest.rstrip('0')
    canonical = whole + ('.' + rest if rest else '')
    if len(rest) > fraction or len((whole + rest).lstrip('0') or '0') > digits:
        raise ValueError(f'{FIELDS[field]}: leidžiama iki {digits} skaitmenų ir {fraction} po kablelio.')
    if positive and Decimal(canonical) <= 0:
        raise ValueError(f'{FIELDS[field]} turi būti daugiau už nulį.')
    return canonical


def normalize_goods(values):
    if not isinstance(values, dict) or any(k not in FIELDS and not group_field(k) for k in values):
        raise ValueError('Nežinomas importo laukas.')
    if any(not isinstance(v, str) for v in values.values()):
        raise ValueError('Importo reikšmės turi būti tekstinės.')
    data = {k: v.strip() for k, v in values.items() if v.strip()}
    for key in ('description', 'commodity_code'):
        if not data.get(key):
            raise ValueError(f'{FIELDS[key]}: privaloma reikšmė.')
    for key in ('description', 'package_marks'):
        if len(data.get(key, '')) > 512:
            raise ValueError(f'{FIELDS[key]}: leidžiama iki 512 simbolių.')
    # Formatting punctuation may be removed, but no numeric coercion/padding can
    # recreate leading zeroes lost in a source spreadsheet.
    data['commodity_code'] = re.sub(r'[.\s]', '', data['commodity_code'])
    if not re.fullmatch(r'[0-9]{8}', data['commodity_code']):
        raise ValueError('Prekės kodą turi sudaryti tiksliai 8 skaitmenys; išsaugokite pradžios nulius.')
    if 'goods_number' in data and not re.fullmatch(r'[1-9][0-9]{0,4}', data['goods_number']):
        raise ValueError('Prekės numeris turi būti nuo 1 iki 99999, be pradžios nulių.')
    for key in ('origin', 'package_type'):
        if key in data:
            data[key] = data[key].upper()
            if not re.fullmatch(r'[A-Z]{2}' if key == 'origin' else r'[A-Z0-9]{2}', data[key]):
                raise ValueError(f'{FIELDS[key]}: reikia dviejų kodo simbolių.')
    if 'package_count' in data:
        if not re.fullmatch(r'[0-9]{1,8}', data['package_count']):
            raise ValueError('Pakuočių skaičius: leidžiamas sveikas skaičius nuo 0 iki 99999999.')
        data['package_count'] = str(int(data['package_count']))
    if any(k in data for k in ('package_count', 'package_marks')) and 'package_type' not in data:
        raise ValueError('Nurodykite pakuotės rūšį kartu su jos skaičiumi arba ženklais.')
    for key in ('requested_procedure', 'previous_procedure'):
        if key in data and not re.fullmatch(r'[0-9]{2}', data[key]):
            raise ValueError(f'{FIELDS[key]}: reikia dviejų skaitmenų.')
    if ('requested_procedure' in data) != ('previous_procedure' in data):
        raise ValueError('Prašomą ir ankstesnę procedūras pateikite kartu, pvz., 10 ir 00.')
    for key in data:
        if group_field(key):data[key]=normalize_group_value(key,data[key])
    validate_group_slots(data)
    for key in DECIMALS:
        if key in data:
            data[key] = decimal_value(data[key], key)
    # R907LT compares individual masses only when gross mass is positive.
    # R908LT allows zero gross/packages for another item in shared packaging.
    if ('net_mass' in data and 'gross_mass' in data and Decimal(data['gross_mass']) > 0
            and Decimal(data['net_mass']) > Decimal(data['gross_mass'])):
        raise ValueError('Neto masė negali viršyti bruto masės.')
    return data


def preview_goods_table(payload):
    rows, mapping = payload.rows, payload.mapping
    constants=payload.constants
    if any(k not in FIELDS and not group_field(k) for k in constants) or set(constants)&set(mapping) or any(not v.strip() or len(v)>512 for v in constants.values()):fail('Konstantos netinkamos arba tas pats laukas susietas ir su stulpeliu, ir su konstanta.')
    if len(json.dumps(rows, ensure_ascii=False).encode()) > 750000:
        fail('Lentelė per didelė; padalinkite failą.')
    if any((k not in FIELDS and not group_field(k)) or type(v) is not int or v < 0 or v >= 60 for k, v in mapping.items()):
        fail('Netinkamas stulpelių susiejimas.')
    if len(set(mapping.values())) != len(mapping):
        fail('Vienas stulpelis negali būti susietas su keliais laukais.')
    if any(len(r) > 60 or any(len(c) > 10000 for c in r) for r in rows):
        fail('Leidžiama iki 60 stulpelių ir 10000 simbolių langelyje.')
    if payload.row_numbers is not None and (len(payload.row_numbers)!=len(rows) or any(not 1<=n<=1048576 for n in payload.row_numbers)):fail('Netinkami šaltinio eilučių numeriai.')
    items, seen = [], set()
    for index, row in enumerate(rows):
        item = {'index': index, 'row': payload.row_numbers[index] if payload.row_numbers is not None else index + payload.data_start_row, 'status': 'invalid', 'message': ''}
        try:
            if any(v >= len(row) for v in mapping.values()):
                raise ValueError('Eilutėje trūksta susieto stulpelio.')
            data = normalize_goods({**{k: row[v] for k, v in mapping.items()},**constants})
            number = data.get('goods_number')
            if number and number in seen:
                raise ValueError('Prekės numeris šiame faile pasikartoja.')
            if number:
                seen.add(number)
            item.update(status='valid', data=data)
        except ValueError as exc:
            item['message'] = str(exc)
        items.append(item)
    return {'items': items, 'counts': {'valid': sum(i['status'] == 'valid' for i in items),
                                    'invalid': sum(i['status'] == 'invalid' for i in items)},
            'warnings': [WARNING]}


def parse_goods_file(payload: GoodsFileIn):
    if payload.filename.rsplit('.', 1)[-1].lower() not in ('xlsx', 'csv', 'tsv'):
        fail('Prekėms palaikomi .xlsx, .csv ir .tsv failai. Seną .xls išsaugokite kaip .xlsx arba CSV.')
    table = parse_file(payload, allow_decimal_cells=True, first_row_is_header=getattr(payload,'first_row_is_header',True))  # Reuses ZIP/XML, formula, macro and path checks.
    def norm(value):
        return re.sub(r'[^a-z0-9]', '', unicodedata.normalize('NFKD', value.casefold()).encode('ascii', 'ignore').decode())
    aliases = {norm(key): key for key in FIELDS}
    aliases.update({norm(value): key for key, value in FIELDS.items()})
    aliases.update({norm(label): key for key, labels in {
        'goods_number': ['Eil. Nr.', 'Goods item number'],
        'description': ['Description of goods', 'Aprašymas'],
        'commodity_code': ['KN kodas', 'Commodity code', 'HS code'],
        'origin': ['Country of origin'], 'gross_mass': ['Gross mass', 'Bruto svoris'],
        'net_mass': ['Net mass', 'Neto svoris'], 'invoice_amount': ['Invoice amount', 'Faktūrinė vertė'], 'statistical_value': ['Statistical value', 'Statistinė vertė'],
        'supplementary_units': ['Supplementary units'], 'package_type': ['Type of packages'],
        'package_count': ['Number of packages'], 'package_marks': ['Shipping marks'],
    }.items() for label in labels})
    mapping = {}
    for index, header in enumerate(table['headers']):
        key = aliases.get(norm(header)) or (header.strip() if group_field(header.strip()) else None)
        if key and key not in mapping:
            mapping[key] = index
    warnings = [*table['warnings'], WARNING,
                'Excel kodus su pradžios nuliais pateikite tekstu. Skaitiniai kiekiai nuskaitomi be apvalinimo; formulės neimportuojamos.']
    return {**table, 'source':{'name':payload.filename,'sha256':hashlib.sha256(base64.b64decode(payload.content,validate=True)).hexdigest()}, 'mapping': mapping, 'fields': FIELDS, 'group_catalog': GROUP_CATALOG, 'warnings': warnings,
            'preview': preview_goods_table(GoodsTableIn(rows=table['rows'], mapping=mapping,data_start_row=table['data_start_row'],row_numbers=table['row_numbers'])),
            'limits': {'bytes': MAX_BYTES, 'rows': MAX_ROWS, 'columns': 60, 'goods_per_declaration': 999}}
