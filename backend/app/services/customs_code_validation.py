"""Dated classifier checks; incomplete drafts remain saveable."""
import json,sqlite3
from pathlib import Path
from datetime import date
from contextlib import closing
BASE=Path(__file__).resolve().parents[1]/'customs/reference'

def validate_codes(spec,tree):
    ntks='national-transit-control-system-ntks' in spec.get('source_url','')
    snapshot=BASE/('ntks-20260925.sqlite' if ntks else 'imdas-20260925.sqlite')
    issues=[];unchecked=set();checked=0;day=date.today().isoformat()
    if not snapshot.is_file():return [],{'checked_values':0,'unavailable_lists':['snapshot'],'on':day}
    mapping_path=BASE/'ntks-mapping-20260925.json'
    mapping=json.loads(mapping_path.read_text(encoding='utf8'))['mapping'] if ntks and mapping_path.is_file() else {}
    def value(n,tag):return next((c.get('text','').strip() for c in n.get('children',[]) if c['tag']==tag),'')
    def child(n,tag):return next((c for c in n.get('children',[]) if c['tag']==tag),{})
    declaration=child(tree,'Declaration') or tree
    from app.services.ex_conditional_validation import _r744_destination_binding
    r744_destination = _r744_destination_binding(spec)
    with closing(sqlite3.connect(snapshot.as_uri()+'?mode=ro',uri=True)) as db:
        kinds=dict(db.execute('SELECT id,kind FROM lists'));cache={};relations={}
        def valid(code,v):
            key=(code,v)
            if key not in cache:cache[key]=bool(db.execute("SELECT 1 FROM entries WHERE list_id=? AND code=? AND (valid_from='' OR valid_from<=?) AND (valid_to='' OR valid_to>=?) LIMIT 1",(code,v,day,day)).fetchone())
            return cache[key]
        def relation(code,context):
            if code not in kinds:unchecked.add(code);return True
            if code not in relations:relations[code]=[json.loads(row[0]) for row in db.execute("SELECT attributes FROM entries WHERE list_id=? AND (valid_from='' OR valid_from<=?) AND (valid_to='' OR valid_to>=?)",(code,day,day))]
            return any(all(a.get(k)==v for k,v in context.items()) for a in relations[code])
        def walk(s,n,path,goods=None):
            nonlocal checked
            if s['tag']=='GoodsItem':goods=n
            if s['children']:
                for cs in s['children']:
                    for i,cn in enumerate(c for c in n.get('children',[]) if c['tag']==cs['tag']):walk(cs,cn,path+'/'+cs['tag']+f'[{i+1}]',goods)
                return
            # R744 is the sole membership check for these two bound fields.
            # Static419 is not equivalent: e.g.503 contains RS while419 does not.
            if r744_destination and s.get('path') in {
                'IE515.Declaration.GoodsShipment.countryOfDestination',
                'IE515.Declaration.GoodsShipment.GoodsItem.countryOfDestination',
            }:return
            v=n.get('text','').strip();original=s.get('codelist');code=mapping.get(original,original)
            def issue(message,rule=None):issues.append({'path':path,'label':s['label'],'message':message,'de':s.get('de'),'rules':[rule] if rule else s['rules']})
            if not v:return
            if code and code!='-':
                if code not in kinds or kinds[code]=='Correlation':unchecked.add(original)
                else:
                    checked+=1
                    if not valid(code,v):issue(f'Kodas {v} negalioja žinyne {original} patikros dieną {day}.')
            if ntks or goods is None:return
            proc=child(goods,'Procedure');requested=value(proc,'requestedProcedure');previous=value(proc,'previousProcedure')
            if s['tag']=='requestedProcedure' and 'R971LT' in s['rules']:
                dt=value(declaration,'declarationType');additional=value(declaration,'additionalDeclarationType')
                if dt and additional and not relation('30LT',{'code1':dt,'code2':additional,'code3':v}):issue('Procedūra nesuderinama su deklaracijos tipu ir papildomu tipu (30LT).','R971LT')
            if s['tag']=='previousProcedure' and 'R1163LT' in s['rules'] and requested:
                if not relation('20LT',{'code1':requested,'code2':v}):issue('Ankstesnė procedūra nesuderinama su šios prekės prašoma procedūra (20LT).','R1163LT')
            if s['tag']=='additionalProcedure' and 'R1163LT' in spec['rules'] and requested and previous:
                if not relation('20LT',{'code1':requested,'code2':previous,'code3':v}):issue('Papildoma procedūra nesuderinama su šios prekės procedūrų deriniu (20LT).','R1163LT')
        walk(spec['tree'],tree,'Declaration')
    return issues,{'checked_values':checked,'unavailable_lists':sorted(unchecked),'on':day}
