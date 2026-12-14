"""Allowlisted indexed import groups from the existing EX schema, never arbitrary paths."""
from pathlib import Path
import json,re
from datetime import date
CATALOG=json.loads(Path(__file__).with_name('ex_goods_groups.json').read_text(encoding='utf-8'))
def group_field(key):
    p=key.split(':')
    if len(p) not in (4,6) or p[0]!='group' or p[1] not in CATALOG:return None
    g=CATALOG[p[1]]
    if not re.fullmatch(r'[1-9]\d*',p[2]) or int(p[2])>g['max']:return None
    nested=p[3]=='TaxBase'
    if nested and (len(p)!=6 or not re.fullmatch(r'[1-9]\d*',p[4]) or int(p[4])>g['base_max']) or not nested and len(p)!=4:return None
    name='TaxBase/'+p[5] if nested else p[3]
    if name not in g['fields']:return None
    return dict(tag=p[1],slot=int(p[2]),base=int(p[4]) if nested else None,field=p[5] if nested else p[3],definition=g['fields'][name])
def normalize_group_value(key,value):
    field=group_field(key)
    if not field:raise ValueError('Nežinomas grupės laukas.')
    f=field['definition']['facets']
    if len(value)>int(f.get('maxLength',512)) or 'length' in f and len(value)!=int(f['length']):raise ValueError('Netinkamas grupės lauko simbolių skaičius.')
    if f.get('base') in ('decimal','integer','nonNegativeInteger','positiveInteger'):
        if not re.fullmatch(r'[0-9]+(?:[.,][0-9]+)?',value):raise ValueError('Grupės lauke reikia neneigiamo skaičiaus.')
        a,_,b=value.replace(',','.').partition('.');a=a.lstrip('0') or '0';b=b.rstrip('0')
        if len(b)>int(f.get('fractionDigits',6 if f['base']=='decimal' else 0)) or len((a+b).lstrip('0'))>int(f.get('totalDigits',16)):raise ValueError('Netinkamas grupės skaitmenų skaičius.')
        if f.get('minExclusive')=='0' and not any(c in '123456789' for c in a+b):raise ValueError('Suma turi būti didesnė už nulį.')
        return a+('.'+b if b else '')
    if f.get('base')=='date' and date.fromisoformat(value).isoformat()!=value:raise ValueError('Netinkama data.')
    if any(ord(c)<32 and c not in '\r\n\t' or ord(c)==127 for c in value):raise ValueError('Neleistini valdymo simboliai.')
    return value
def validate_group_slots(data):
    fields=[v for k in data if (v:=group_field(k))];groups={}
    for f in fields:groups.setdefault(f['tag'],set()).add(f['slot'])
    for tag,slots in groups.items():
        if max(slots)!=len(slots):raise ValueError('Grupės įrašai turi eiti iš eilės nuo 1.')
        for slot in slots:
            prefix=f'group:{tag}:{slot}:'
            for name,d in CATALOG[tag]['fields'].items():
                if '/' not in name and d['required'] and not data.get(prefix+name):raise ValueError('Trūksta privalomo grupės lauko: '+d['label'])
            if tag=='DutiesAndTaxes':
                bases={f['base'] for f in fields if f['tag']==tag and f['slot']==slot and f['base']}
                if not bases or max(bases)!=len(bases):raise ValueError('Mokesčio pagrindai turi eiti iš eilės nuo 1.')
                for base in bases:
                    p=prefix+f'TaxBase:{base}:';amount=data.get(p+'amount');quantity=data.get(p+'quantity');unit=data.get(p+'measurementUnitAndQualifier')
                    if bool(amount)==bool(quantity) or bool(quantity)!=bool(unit):raise ValueError('Mokesčio pagrindui reikia sumos arba kiekio su matavimo vienetu.')
                    for name,d in CATALOG[tag]['fields'].items():
                        if name.startswith('TaxBase/') and d['required'] and not data.get(p+name[8:]):raise ValueError('Trūksta privalomo mokesčio pagrindo lauko: '+d['label'])
