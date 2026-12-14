"""Detect stale local EX MIF results. This is not a customs tariff validator."""
from decimal import Decimal, InvalidOperation, localcontext, ROUND_HALF_UP

def validate_mif(identifier, tree):
    if identifier != 'ex-ie515-3.10':return []
    def child(n,tag):return next((c for c in n.get('children',[]) if c['tag']==tag),{})
    def value(n,tag):return child(n,tag).get('text','')
    def mif(n):return n.get('paper_data',{}).get('mif') or {}
    def number(v):
        n=Decimal(v)
        if not n.is_finite() or n<0:raise InvalidOperation
        return n
    def rows(n):return {r['code']:r for r in mif(n).get('rows',[])}
    def money(v):return v.quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
    def euro(row):
        if row.get('allocated_eur') is not None:return number(row['allocated_eur'])
        rate=number(row['rate'])
        if not rate or row['currency']=='EUR' and rate!=1:raise InvalidOperation
        return money(number(row['amount'])/rate)
    def amounts(n):return {code:euro(row) for code,row in rows(n).items()}
    items=[n for n in child(tree,'GoodsShipment').get('children',[]) if n['tag']=='GoodsItem']
    issues=[]
    for i,g in enumerate(items,1):
        source=g.get('paper_data',{}).get('statistical_value_source') or {}
        if source.get('state')=='active' and (source.get('value')!=value(g,'statisticalValue') or mif(g)):
            issues.append({'path':f'Declaration/GoodsShipment[1]/GoodsItem[{i}]/statisticalValue[1]','label':'46 · Importo šaltinis','message':'Statistinė vertė nesutampa su importuotu šaltiniu arba turi prieštaringą MĮF rezultatą. Peržiūrėkite 46 laukelį.','de':None,'rules':[],'source':'ex-paper-import'})
    if not mif(tree) and not any(mif(g) for g in items):return issues
    def issue(i,message):issues.append({'path':f'Declaration/GoodsShipment[1]/GoodsItem[{i}]/statisticalValue[1]','label':'46 · MĮF','message':message,'de':None,'rules':[],'source':'ex-paper-mif'})
    with localcontext() as context:
        context.prec=60
        expected={}
        currency=value(tree,'invoiceCurrency');rate=(mif(tree).get('invoice_quote') or {}).get('rate') or ('1' if currency=='EUR' else '')
        day=mif(tree).get('valuation_date','')
        if any(row.get('allocated_eur') is not None for row in mif(tree).get('rows',[])):issue(1,'Bendroje MĮF negalima nurodyti prekės paskirstytos sumos.')
        if not mif(tree).get('distribute') and any(row.get('allocated_eur') is not None for g in items for row in mif(g).get('rows',[])):issue(1,'Pakeistas MĮF dalijimo režimas; perskaičiuokite prekes.')
        all_rows=[row for node in [tree,*items] for row in mif(node).get('rows',[])]
        for row in all_rows:
            basis=row.get('review_basis') or ''
            try:
                reviewed=(row.get('review_state')==('confirmed_zero' if number(row['amount'])==0 else 'known')
                          and 3<=len(basis.strip())<=500 and not any(ord(c)<32 or ord(c)==127 for c in basis))
            except (InvalidOperation,ValueError,KeyError):reviewed=False
            if not reviewed:
                issue(1,'MĮF išlaidų suma ar jos pagrindas nepatvirtinti. Nežinomos išlaidos nėra 0; peržiūrėkite 01EK ir 02EK.')
                break
        foreign=currency!='EUR' or any(row['currency']!='EUR' for row in all_rows)
        if foreign:
            try:
                from app.services.ex_currency_rates import rates_on,check_quote
                rates=rates_on(day)
                if not check_quote(currency,rate,day,mif(tree).get('invoice_quote'),rates):raise ValueError()
                if any(not check_quote(row['currency'],row['rate'],day,row.get('quote'),rates) for row in all_rows):raise ValueError()
            except (ValueError,InvalidOperation):
                issue(1,'MĮF valiuta, kurso data arba kursas neatitinka 92LT žinyno. Atverkite bendrą MĮF ir pritaikykite kursus.')
        def invoice_eur(amount):return euro({'amount':amount,'currency':currency,'rate':rate})
        if mif(tree).get('distribute'):
            try:
                totals=amounts(tree)
                for code,key,base in [('01EK','grossMass',mif(tree).get('gross','')),('02EK','invoice_amount',value(tree,'totalAmountInvoiced'))]:
                    amount=totals[code];den=number(base) if key=='grossMass' else invoice_eur(base)
                    weights=[number(value(g,key)) if key=='grossMass' else invoice_eur(g.get('paper_data',{}).get('values',{}).get(key,'')) for g in items]
                    if amount and not den:raise InvalidOperation
                    allocated=[((w/den).quantize(Decimal('.0000000001'),rounding=ROUND_HALF_UP)*amount).quantize(Decimal('.01'),rounding=ROUND_HALF_UP) if amount else Decimal(0) for w in weights]
                    row=rows(tree)[code];foreign_amounts=[money(v*number(row['rate'])) for v in allocated]
                    remainder=number(row['amount'])-sum(foreign_amounts)
                    if code=='02EK' and foreign_amounts and remainder:
                        foreign_amounts[-1]+=remainder
                        allocated[-1]=money(foreign_amounts[-1]/number(row['rate']))
                    expected[code]=(row,foreign_amounts,allocated)
            except (InvalidOperation,ValueError,KeyError,ZeroDivisionError):
                issue(1,'MĮF paskirstymo kriterijai neužpildyti arba netinkami. Atverkite MĮF ir perskaičiuokite.')
        for i,g in enumerate(items,1):
            if not mif(g):
                if mif(tree).get('distribute'):issue(i,'Prekė pridėta po MĮF skaičiavimo. Perskaičiuokite paskirstymą.')
                continue
            try:
                source=mif(g)['calculated_from'];invoice=g.get('paper_data',{}).get('values',{}).get('invoice_amount','')
                current=amounts(g)
                stale=(currency!=source['currency'] or number(rate)!=number(source['rate']) or day!=source.get('valuation_date','') or number(value(g,'grossMass'))!=number(source['gross']) or number(invoice)!=number(source['invoice']))
                stale=stale or number(value(g,'statisticalValue'))!=(invoice_eur(invoice)+current['01EK']-current['02EK']).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
                stale=stale or any(number(rows(g)[c]['amount'])!=values[i-1] or current[c]!=eur_values[i-1] or rows(g)[c]['currency']!=row['currency'] or number(rows(g)[c]['rate'])!=number(row['rate']) for c,(row,values,eur_values) in expected.items())
                if stale:issue(i,'Po MĮF skaičiavimo pasikeitė vertė, masė, valiuta arba išlaidos. Atverkite MĮF ir perskaičiuokite 46 laukelį.')
            except (InvalidOperation,ValueError,KeyError,IndexError,ZeroDivisionError):issue(i,'MĮF rezultatui patikrinti trūksta duomenų. Atverkite MĮF ir perskaičiuokite.')
    return issues
