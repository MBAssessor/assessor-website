"""Resolve an already reviewed delivery place through dated official UN/LOCODE.

No fuzzy city matching, exporter-address fallback, country default or Save.
"""
from copy import deepcopy
from datetime import date
from hashlib import sha256
import sqlite3
from app.services import customs_code_validation
from app.domain.preparation.declaration_proposal import _set_leaf

VERSION='reviewed_delivery_place_unique_unlocode_country_v1'
PATH=('GoodsShipment','DeliveryTerms','country')

def unique_country(rows):
    if not rows or any(not isinstance(code,str) or len(code)!=5 or not code.isascii()
                       or not code.isalnum() or not code[:2].isalpha() or code!=code.upper()
                       for code in rows):return None
    countries={code[:2] for code in rows}
    return next(iter(countries)) if len(countries)==1 else None

def lookup_country(place, *, snapshot=None, day=None):
    if not isinstance(place,str) or not place or place!=place.strip() or len(place)>35:return None
    path=snapshot or customs_code_validation.BASE/'imdas-20260925.sqlite'
    day=day or date.today().isoformat()
    try:
        with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as db:
            rows=db.execute("""SELECT DISTINCT code FROM entries e WHERE list_id='484COM'
              AND (valid_from='' OR valid_from<=?) AND (valid_to='' OR valid_to>=?)
              AND EXISTS (SELECT 1 FROM json_each(e.attributes,'$.details') p
                WHERE json_extract(p.value,'$.code')='Name'
                AND json_extract(p.value,'$.value')=? COLLATE NOCASE)""",(day,day,place)).fetchall()
            codes=[r[0] for r in rows];country=unique_country(codes)
            if not country or not db.execute("""SELECT 1 FROM entries WHERE list_id='505COM' AND code=?
              AND (valid_from='' OR valid_from<=?) AND (valid_to='' OR valid_to>=?) LIMIT 1""",(country,day,day)).fetchone():return None
        return {'country':country,'place':place,'unlocodes':sorted(codes),'list_id':'484COM',
                'country_list_id':'505COM','on':day,'snapshot_sha256':sha256(path.read_bytes()).hexdigest()}
    except (OSError,sqlite3.Error,TypeError,ValueError):return None

def augment_proposal(proposal, reviewed_fields):
    place=reviewed_fields.get('incoterm_place');term=reviewed_fields.get('incoterm')
    if not place or not term:return proposal
    found=lookup_country(place.get('value'))
    if found is None:return proposal
    from app.services.customs_forms import profile,inspect
    result=deepcopy(proposal);tree=result['declaration'];node=tree
    for tag in PATH:
        matches=[n for n in node.get('children',[]) if n['tag']==tag]
        node=matches[0] if len(matches)==1 else {}
    if node.get('text','') not in ('',found['country']):return proposal
    _set_leaf(tree,profile(proposal['profile_id'])['tree'],PATH,found['country'])
    result['delivery_location']={'status':'proposed','fields':[{'field':'delivery_country',
        'path':'Declaration/'+'/'.join(PATH),'value':found['country'],
        'source':{'rule':VERSION,'reviewed_place':deepcopy(place),'reviewed_incoterm':deepcopy(term),
                  'reference':found}}],'ready_for_submission':False}
    result['inspection']=inspect(proposal['profile_id'],tree)
    return result
