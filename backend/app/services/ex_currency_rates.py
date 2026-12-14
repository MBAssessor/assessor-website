"""Date-bound customs rates from the existing immutable official 92LT snapshot."""
from contextlib import closing
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
import json
import sqlite3

SNAPSHOT = Path(__file__).resolve().parents[1] / 'customs/reference/imdas-20260925.sqlite'
SOURCE_URL = 'https://www.lrmuitine.lt/mport/other_files/AtviriDuom_klasifikatoriai/92LT.xml'

def rates_on(day, snapshot=SNAPSHOT):
    day = date.fromisoformat(str(day)).isoformat()
    if not snapshot.is_file():
        raise ValueError('Oficialus 92LT kursų žinynas nepasiekiamas.')
    with closing(sqlite3.connect(snapshot.as_uri()+'?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        source = db.execute('SELECT version,sha256 FROM lists WHERE id=?', ('92LT',)).fetchone()
        if not source:
            raise ValueError('92LT kursų žinyno kopijoje nėra.')
        rows = db.execute('SELECT attributes,valid_from,valid_to FROM entries WHERE list_id=? AND valid_from<=? AND valid_to>=?', ('92LT', day, day)).fetchall()
    result = {'EUR': {'currency':'EUR','rate':'1','date':day,'source':'EUR'}}
    for row in rows:
        data = json.loads(row['attributes'])
        currency, rate = data.get('currency',''), data.get('rateEUR','')
        try:
            valid = len(currency)==3 and currency.isascii() and currency.isalpha() and currency.isupper() and Decimal(rate).is_finite() and Decimal(rate)>0
        except (InvalidOperation, TypeError):
            valid = False
        if not valid or currency in result:
            raise ValueError('92LT kursų žinyne yra netinkamas arba besidubliuojantis įrašas.')
        result[currency] = {'currency':currency,'rate':format(Decimal(rate),'f'),'date':day,'source':'92LT',
            'valid_from':row['valid_from'],'valid_to':row['valid_to'],'version':source['version'],'sha256':source['sha256']}
    if len(result)==1:
        raise ValueError('Pasirinktai datai 92LT žinyne kursų nėra. Atnaujinkite oficialų žinyną arba pasirinkite tinkamą datą.')
    return {'date':day,'items':list(result.values()),'source_url':SOURCE_URL,'version':source['version']}

def check_quote(currency, rate, day, quote, rates):
    if currency=='EUR':
        return Decimal(rate)==1
    expected = next((r for r in rates['items'] if r['currency']==currency), None)
    return bool(expected and quote and quote.get('source')=='92LT' and quote.get('date')==day
        and quote.get('currency')==currency and Decimal(quote.get('rate','NaN'))==Decimal(rate)==Decimal(expected['rate'])
        and quote.get('valid_from')==expected['valid_from'] and quote.get('valid_to')==expected['valid_to'])
