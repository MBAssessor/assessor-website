"""Official, immutable code snapshots and tenant-owned reusable party records."""
from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path
import json
import sqlite3
from functools import lru_cache
from typing import Literal
from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from app.core.deps import get_db, get_current_user
from app.api.v1.endpoints.record_templates import staff
from app.services.audit import log_event
from app.services.customs_fx import lookup_rate
from app.services.document_codelists import document_binding

from app.services import exporter_archive
from fastapi import Response
from fastapi.routing import APIRoute
from fastapi.exceptions import RequestValidationError
from urllib.parse import urlsplit

router=APIRouter(prefix='/reference-data',tags=['reference-data'])
from app.api.v1.endpoints import eori_checks
router.include_router(eori_checks.router)

_EXPORTER_HEADERS={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'}
class _ExporterRoute(APIRoute):
    def get_route_handler(self):
        handler=super().get_route_handler()
        async def protected(request):
            try:return await handler(request)
            except HTTPException as exc:
                exc.headers={**(exc.headers or {}),**_EXPORTER_HEADERS};raise
            except RequestValidationError as exc:
                raise HTTPException(422,'exporter_archive_validation_failed',headers=_EXPORTER_HEADERS) from exc
        return protected

_exporter_router=APIRouter(route_class=_ExporterRoute)

def _exporter_origin(request,action):
    origin=urlsplit(request.headers.get('origin',''));target=urlsplit(str(request.base_url))
    if (request.headers.get('x-exporter-archive-action')!=action or origin.scheme not in ('http','https')
            or origin.scheme!=target.scheme or origin.netloc!=target.netloc or origin.path or origin.query or origin.fragment):
        raise HTTPException(403,'exporter_archive_origin_required')

@_exporter_router.get('/parties/{party_id}/exporter_contract')
def exporter_contract(party_id:str,response:Response,db=Depends(get_db),current_user=Depends(get_current_user)):
    staff(current_user);response.headers.update(_EXPORTER_HEADERS)
    return exporter_archive.response(db,current_user.client_id,current_user.id,party_id)

@_exporter_router.post('/parties/{party_id}/exporter_contract/save')
def save_exporter_contract(party_id:str,payload:exporter_archive.SaveIn,request:Request,response:Response,
                           db=Depends(get_db),current_user=Depends(get_current_user)):
    staff(current_user);_exporter_origin(request,'save');response.headers.update(_EXPORTER_HEADERS)
    return exporter_archive.write(db,current_user.client_id,current_user.id,party_id,'save',payload.model_dump(mode='json'))

@_exporter_router.post('/parties/{party_id}/exporter_contract/confirm')
def confirm_exporter_contract(party_id:str,payload:exporter_archive.ConfirmIn,request:Request,response:Response,
                              db=Depends(get_db),current_user=Depends(get_current_user)):
    staff(current_user);_exporter_origin(request,'confirm');response.headers.update(_EXPORTER_HEADERS)
    return exporter_archive.write(db,current_user.client_id,current_user.id,party_id,'confirm',payload.model_dump(mode='json'))

class ExporterCheckIn(BaseModel):
    model_config=ConfigDict(extra='forbid')
    declaration:dict

@_exporter_router.post('/exporter/check')
def check_exporter_archive(payload:ExporterCheckIn,response:Response,db=Depends(get_db),current_user=Depends(get_current_user)):
    staff(current_user);response.headers.update(_EXPORTER_HEADERS)
    if len(json.dumps(payload.declaration).encode())>2_000_000:raise HTTPException(422,'exporter_archive_tree_too_large')
    return exporter_archive.check(db,current_user.client_id,payload.declaration,actor=current_user.id)

router.include_router(_exporter_router)
SNAPSHOT=Path(__file__).resolve().parents[3]/'customs/reference/imdas-20260925.sqlite'

@lru_cache(maxsize=1)
def usage_index():
    from app.services.customs_forms import profiles,profile
    index={}
    for p in profiles():
        spec=profile(p['id'])
        def walk(n):
            binding=document_binding(spec['id'],n['path'])
            code=binding[0] if binding else n.get('codelist')
            if code and code!='-':
                index.setdefault(code,[]).append({'profile_id':spec['id'],'record_type':spec['record_type'],
                    'message':spec['message'],'version':spec['version'],'mode':spec['mode'],'label':n['label'],
                    'path':n['path'],'de':n.get('de'),'status':n.get('status'),'min':n['min'],
                    'description':(n.get('description','')+(' · '+binding[1]+': taikoma, kai ccQualifier neužpildytas arba LT.' if binding else '')),'source_url':spec['source_url'],'source_page':n.get('source_page'),
                    'rules':[{'id':r,'text':spec['rules'].get(r,'Žr. muitinės instrukciją.')} for r in n['rules']]})
            for c in n['children']:walk(c)
        walk(spec['tree'])
    return index

@router.get('/usage/{list_id}')
def usage(list_id:str,current_user=Depends(get_current_user)):
    return {'items':usage_index().get(list_id,[]),'notice':'Ryšys pagal tikslų sąrašo kodą muitinės formų specifikacijose. Sąlygos rodomos iš instrukcijos; jos nėra visos automatiškai vykdomos.'}

def connection(snapshot=SNAPSHOT):
    if not snapshot.is_file():raise HTTPException(503,'Oficialių žinynų kopija dar neįdiegta.')
    db=sqlite3.connect(snapshot.as_uri()+'?mode=ro',uri=True)
    db.row_factory=sqlite3.Row
    return db

@router.get('/lists')
def lists(current_user=Depends(get_current_user)):
    with closing(connection()) as db:
        return {'items':[dict(r) for r in db.execute('SELECT * FROM lists ORDER BY name')],
                'provenance':json.loads(db.execute('SELECT json FROM provenance').fetchone()[0])}

@router.get('/lists/{list_id}')
def entries(list_id:str,q:str=Query('',max_length=150),on:date|None=None,
            include_expired:bool=False,offset:int=Query(0,ge=0,le=600000),
            current_user=Depends(get_current_user)):
    with closing(connection()) as db:
        row=db.execute('SELECT * FROM lists WHERE id=?',(list_id,)).fetchone()
        if not row:raise HTTPException(404,'Šio sąrašo dabartinėje iMDAS kopijoje nėra. NTKS sąrašai nėra pakeičiami iMDAS sąrašais.')
        day=(on or date.today()).isoformat()
        pattern='%'+q.casefold().replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%'
        where="list_id=? AND search LIKE ? ESCAPE '\\'"
        args=[list_id,pattern]
        if not include_expired:
            where+=" AND (valid_from='' OR valid_from<=?) AND (valid_to='' OR valid_to>=?)"
            args += [day,day]
        rows=db.execute('SELECT code,label,valid_from,valid_to,attributes FROM entries WHERE '+where+' ORDER BY code,valid_from LIMIT 51 OFFSET ?',args+[offset]).fetchall()
        return {'list':dict(row),'on':day,'has_more':len(rows)>50,'items':[{**dict(r),'attributes':json.loads(r['attributes'])} for r in rows[:50]]}

class FieldChoicesIn(BaseModel):
    model_config=ConfigDict(extra='forbid')
    profile_id:str=Field(max_length=100)
    path:str=Field(max_length=500)
    declaration_type:str=Field(default='',max_length=10)
    additional_declaration_type:str=Field(default='',max_length=10)
    requested_procedure:str=Field(default='',max_length=10)
    previous_procedure:str=Field(default='',max_length=10)
    cc_qualifier:str=Field(default='',max_length=10)
    q:str=Field(default='',max_length=150)
    offset:int=Field(default=0,ge=0,le=600000)
    on:date|None=None

@router.post('/field-choices')
def field_choices(payload:FieldChoicesIn,current_user=Depends(get_current_user)):
    from app.services.customs_forms import profile
    spec=profile(payload.profile_id)
    def find(n):
        if n['path']==payload.path:return n
        for c in n['children']:
            found=find(c)
            if found:return found
    field=find(spec['tree'])
    if not field or field.get('system') or field['children']:raise HTTPException(422,'Netinkamas deklaracijos laukas.')
    binding=document_binding(spec['id'],field['path'])
    code=binding[0] if binding else field.get('codelist');day=(payload.on or date.today()).isoformat()
    # Exact EX region binding: the published field description references R970LT,
    # while its extracted catalog leaf has no codelist attribute. Do not bind
    # import / transit / similarly named fields or infer geography from an address.
    if spec['id']=='ex-ie515-3.10' and field['path']=='IE515.Declaration.GoodsShipment.GoodsItem.regionOfDispatch':
        code='7LT'

    base={'field':{'label':field['label'],'de':field.get('de'),'path':field['path']},'list_id':code,'on':day,'filters':[]}
    if binding and payload.cc_qualifier.strip() not in ('','LT'):
        return {**base,'available':False,'items':[],'has_more':False,'notice':'Šis Lietuvos kodų sąrašas taikomas tik kai dokumento ccQualifier neužpildytas arba LT. Kitos šalies sąrašas neprijungtas.'}
    if binding:base['binding_rule']=binding[1]
    snapshot=SNAPSHOT
    if 'national-transit-control-system-ntks' in spec.get('source_url',''):
        snapshot=SNAPSHOT.with_name('ntks-20260925.sqlite')
        mapping_path=SNAPSHOT.with_name('ntks-mapping-20260925.json')
        mapping=json.loads(mapping_path.read_text(encoding='utf8'))['mapping'] if mapping_path.is_file() else {}
        code=mapping.get(code,code)
        base['published_list_id']=code
        base['domain']='NTKS'
    else:
        base['domain']='iMDAS'
    with closing(connection(snapshot)) as db:
        catalog=db.execute('SELECT * FROM lists WHERE id=?',(code,)).fetchone()
        if not catalog:return {**base,'available':False,'items':[],'has_more':False,'notice':'Šiam laukui oficialus sąrašas dar neįdiegtas. Reikšmę galima įrašyti ranka.'}
        allowed=None
        def constrain(list_id,column,context):
            nonlocal allowed
            if not context:return
            rows=db.execute("SELECT attributes FROM entries WHERE list_id=? AND (valid_from='' OR valid_from<=?) AND (valid_to='' OR valid_to>=?)",(list_id,day,day))
            attrs=[json.loads(r[0]) for r in rows]
            values={a[column] for a in attrs if column in a and all(a.get(k)==v for k,v in context.items())}
            allowed=values if allowed is None else allowed & values
            base['filters'].append({'list':list_id,'context':context})
        tag=field['tag']
        # Only apply relationships explicitly defined in this message specification.
        if tag=='requestedProcedure' and 'R971LT' in field['rules']:
            constrain('30LT','code3',{k:v for k,v in {'code1':payload.declaration_type,'code2':payload.additional_declaration_type}.items() if v})
        uses20='R1163LT' in field['rules'] or (tag=='additionalProcedure' and '.GoodsItem.' in field['path'] and 'R1163LT' in spec['rules'])
        if uses20:
            if tag=='previousProcedure':constrain('20LT','code2',{'code1':payload.requested_procedure} if payload.requested_procedure else {})
            if tag=='additionalProcedure':constrain('20LT','code3',{k:v for k,v in {'code1':payload.requested_procedure,'code2':payload.previous_procedure}.items() if v})
        pattern='%'+payload.q.casefold().replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%'
        where="list_id=? AND search LIKE ? ESCAPE '\\' AND (valid_from='' OR valid_from<=?) AND (valid_to='' OR valid_to>=?)"
        args=[code,pattern,day,day]
        if binding and binding[0]=='13CMP':
            where+=" AND code NOT IN ('Y040','Y041','Y042')" # R1192LT, vol IV p.402
        if allowed is not None:
            if not allowed:return {**base,'available':True,'items':[],'has_more':False,'notice':'Pagal pasirinktą derinį tinkamų kodų nerasta. Patikrinkite deklaracijos tipą ir procedūrą.'}
            where+=' AND code IN ('+','.join('?' for _ in allowed)+')';args+=sorted(allowed)
        rows=db.execute('SELECT DISTINCT code,label FROM entries WHERE '+where+' ORDER BY code,label LIMIT 51 OFFSET ?',args+[payload.offset]).fetchall()
        return {**base,'available':True,'list_name':catalog['name'],'version':catalog['version'],'items':[dict(r) for r in rows[:50]],'has_more':len(rows)>50,
            'notice':'Taikomas šio lauko žinynas'+(' ir procedūrų sąryšiai.' if base['filters'] else '.')+' Papildomos sąlygos nurodytos prie lauko.'}

from app.schemas.party_registry import PartyDetails, RegistryKind

class PartyIn(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    name:str=Field(min_length=1,max_length=200)
    eori:str=Field(default='',max_length=35)
    country:str=Field(default='',pattern=r'^([A-Z]{2})?$')
    city:str=Field(default='',max_length=100)
    street:str=Field(default='',max_length=200)
    postcode:str=Field(default='',max_length=35)
    role:Literal['sender','recipient','both']='both'
    active:bool=True
    version:int=Field(default=0,ge=0)
    registry_kind:RegistryKind|None=None
    organization_id:str|None=Field(default=None,max_length=36)
    details:PartyDetails|None=None

def registry_values(payload,db,cid,party_id=None):
    existing=None
    if party_id:
        existing=db.execute(text('SELECT * FROM declaration_parties WHERE id=:id AND client_id=:cid'),{'id':party_id,'cid':cid}).mappings().first()
        if not existing or existing['version']!=payload.version:raise HTTPException(409,'Įrašas neprieinamas arba jau pakeistas. Atnaujinkite sąrašą.')
    if existing:
        payload=payload.model_copy(update={k:existing[k] for k in ['name','eori','country','city','street','postcode','role','active'] if k not in payload.model_fields_set})
    kind=payload.registry_kind or (existing['registry_kind'] if existing else ('lt' if payload.country=='LT' else 'foreign' if payload.country else 'unclassified'))
    parent=payload.organization_id if 'organization_id' in payload.model_fields_set else (existing['organization_id'] if existing else None)
    detail=payload.details.model_dump() if payload.details is not None else (json.loads(existing['details_json']) if existing else {})
    if kind=='lt' and payload.country!='LT':raise HTTPException(422,'Lietuvos subjektui nurodykite šalį LT.')
    if kind=='foreign' and (not payload.country or payload.country=='LT'):raise HTTPException(422,'Užsienio subjektui nurodykite užsienio šalį.')
    if kind=='representative':
        company=db.execute(text("SELECT id FROM declaration_parties WHERE id=:id AND client_id=:cid AND registry_kind IN ('lt','foreign')"),{'id':parent,'cid':cid}).first() if parent else None
        if not company or parent==party_id:raise HTTPException(422,'Pasirinkite šio kliento LT arba užsienio įmonę.')
        if not detail.get('representative_name'):raise HTTPException(422,'Nurodykite atstovo vardą ir pavardę.')
    elif parent:raise HTTPException(422,'Įmonės ryšys skirtas tik atstovo kortelei.')
    if existing and existing['registry_kind']!='representative' and kind not in ('lt','foreign'):
        if db.execute(text('SELECT id FROM declaration_parties WHERE organization_id=:id LIMIT 1'),{'id':party_id}).first():raise HTTPException(422,'Įmonė turi susietų atstovų; jos negalima paversti atstovu.')
    args=payload.model_dump(exclude={'version','details','registry_kind','organization_id'})
    args.update(registry_kind=kind,organization_id=parent,details_json=json.dumps(detail,ensure_ascii=False))
    return args

def registry_row(row):
    result=dict(row);result['details']=json.loads(result.pop('details_json','{}'));return result

@router.get('/parties')
def parties(q:str=Query('',max_length=150),include_inactive:bool=False,
            db=Depends(get_db),current_user=Depends(get_current_user),registry_kind:RegistryKind|None=None,offset:int=Query(0,ge=0,le=1000000),all_clients:bool=False,
            filters:str='[]',sort:str='[]',group:str='[]'):
    from fastapi.params import Query as QueryParameter
    from app.services.party_registry_query import query_parties
    staff(current_user)
    if all_clients and getattr(getattr(current_user,'role',None),'name',None)!='admin':raise HTTPException(403,'Visų aplinkų peržiūra leidžiama tik administratoriui.')
    if isinstance(offset,QueryParameter):offset=0
    if isinstance(q,QueryParameter):q=''
    result=query_parties(db,client_id=current_user.client_id,q=q,include_inactive=include_inactive,
                         registry_kind=registry_kind,offset=offset,all_clients=all_clients,
                         filters=filters,sort=sort,group=group)
    return {'items':[registry_row(r) for r in result['rows']],'has_more':result['has_more'],'total':result['total']}

@router.post('/parties')
def create_party(payload:PartyIn,request:Request,db=Depends(get_db),current_user=Depends(get_current_user)):
    staff(current_user)
    exporter_archive.lock(db,current_user.client_id)
    if payload.version:raise HTTPException(422,'Naujo įrašo versija turi būti 0.')
    ident=str(uuid4());args=registry_values(payload,db,current_user.client_id)
    args.update(id=ident,cid=current_user.client_id,uid=current_user.id,now=datetime.now(timezone.utc),active=int(args['active']))
    db.execute(text('''INSERT INTO declaration_parties(id,client_id,name,eori,country,city,street,postcode,role,active,version,updated_at,updated_by,registry_kind,organization_id,details_json,created_by,created_at)
        VALUES(:id,:cid,:name,:eori,:country,:city,:street,:postcode,:role,:active,1,:now,:uid,:registry_kind,:organization_id,:details_json,:uid,:now)'''),args)
    log_event(db,'declaration_party.created',current_user.client_id,current_user.id,request,{'id':ident})
    return {'id':ident,'version':1}

class XmlPartyIn(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    source_key:str=Field(max_length=1500)
    name:str=Field(default='',max_length=1000)
    eori:str=Field(default='',max_length=1000)
    country:str=Field(default='',max_length=1000)
    city:str=Field(default='',max_length=1000)
    street:str=Field(default='',max_length=1000)
    postcode:str=Field(default='',max_length=1000)

class XmlPartiesIn(BaseModel):
    model_config=ConfigDict(extra='forbid')
    items:list[XmlPartyIn]=Field(min_length=1,max_length=500)

@router.post('/parties/import-xml')
def import_xml_parties(payload:XmlPartiesIn,request:Request,db=Depends(get_db),current_user=Depends(get_current_user)):
    """Populate the common tenant registry; existing identities are never overwritten."""
    from pydantic import ValidationError
    staff(current_user)
    exporter_archive.lock(db,current_user.client_id)
    # Serialize repeated/concurrent XML imports for this tenant in PostgreSQL.
    lock=' FOR UPDATE' if db.bind.dialect.name=='postgresql' else ''
    db.execute(text('SELECT id FROM clients WHERE id=:cid'+lock),{'cid':current_user.client_id}).scalar_one()
    existing=[dict(r) for r in db.execute(text('SELECT id,name,eori,active,version FROM declaration_parties WHERE client_id=:cid'),{'cid':current_user.client_id}).mappings()]
    norm=lambda value: str(value or '').strip().casefold()
    by_eori={};by_name={}
    for row in existing:
        if norm(row['eori']):by_eori.setdefault(norm(row['eori']),row)
        if norm(row['name']):by_name.setdefault(norm(row['name']),row)
    results=[];created=[]
    for item in payload.items:
        match=by_eori.get(norm(item.eori)) if item.eori else by_name.get(norm(item.name))
        if not match and item.eori and item.name:
            named=by_name.get(norm(item.name))
            if named and not named['eori']:match=named
        base={'source_key':item.source_key}
        if match:
            results.append({**base,'status':'existing','id':match['id'],'name':match['name'],'active':bool(match['active']),'version':match['version']});continue
        if not item.name:
            results.append({**base,'status':'missing_name'});continue
        try:party=PartyIn(**item.model_dump(exclude={'source_key'}))
        except ValidationError:
            results.append({**base,'status':'invalid','message':'Rekvizitai neatitinka registro laukų formato arba ilgio. Patikslinkite prieš išsaugodami.'});continue
        ident=str(uuid4());args=registry_values(party,db,current_user.client_id)
        args.update(id=ident,cid=current_user.client_id,uid=current_user.id,now=datetime.now(timezone.utc),active=1)
        db.execute(text('''INSERT INTO declaration_parties(id,client_id,name,eori,country,city,street,postcode,role,active,version,updated_at,updated_by,registry_kind,organization_id,details_json,created_by,created_at)
            VALUES(:id,:cid,:name,:eori,:country,:city,:street,:postcode,:role,1,1,:now,:uid,:registry_kind,:organization_id,:details_json,:uid,:now)'''),args)
        row={'id':ident,'name':party.name,'eori':party.eori,'active':True,'version':1}
        if norm(party.eori):by_eori[norm(party.eori)]=row
        by_name.setdefault(norm(party.name),row)
        created.append(ident);results.append({**base,'status':'created',**row})
    if created:log_event(db,'declaration_party.xml_imported',current_user.client_id,current_user.id,request,{'created_ids':created,'processed':len(results)})
    else:db.commit()
    return {'items':results,'created':len(created)}

from app.services.party_import import FileIn,TableIn,parse_file,preview_table,commit_table

@router.post('/parties/import-file/parse')
def parse_party_file(payload:FileIn,current_user=Depends(get_current_user)):
    staff(current_user)
    return parse_file(payload)

@router.post('/parties/import-file/preview')
def preview_party_file(payload:TableIn,db=Depends(get_db),current_user=Depends(get_current_user)):
    staff(current_user)
    return preview_table(payload,db,current_user.client_id)

@router.post('/parties/import-file/commit')
def commit_party_file(payload:TableIn,request:Request,db=Depends(get_db),current_user=Depends(get_current_user)):
    staff(current_user)
    return commit_table(payload,request,db,current_user)

@router.post('/parties/{party_id}')
def update_party(party_id:str,payload:PartyIn,request:Request,db=Depends(get_db),current_user=Depends(get_current_user)):
    staff(current_user)
    exporter_archive.lock(db,current_user.client_id)
    args=registry_values(payload,db,current_user.client_id,party_id);args.update(version=payload.version,id=party_id,cid=current_user.client_id,uid=current_user.id,now=datetime.now(timezone.utc),active=int(args['active']))
    result=db.execute(text('''UPDATE declaration_parties SET name=:name,eori=:eori,country=:country,city=:city,street=:street,
        postcode=:postcode,role=:role,active=:active,version=version+1,updated_at=:now,updated_by=:uid,registry_kind=:registry_kind,organization_id=:organization_id,details_json=:details_json
        WHERE id=:id AND client_id=:cid AND version=:version'''),args)
    if not result.rowcount:
        db.rollback();raise HTTPException(409,'Įrašas neprieinamas arba jau pakeistas. Atnaujinkite sąrašą.')
    log_event(db,'declaration_party.updated',current_user.client_id,current_user.id,request,{'id':party_id,'version':payload.version+1,'active':bool(args['active'])})
    return {'id':party_id,'version':payload.version+1}


@router.get('/customs-exchange-rates')
def customs_exchange_rates(on:date, current_user=Depends(get_current_user)):
    from app.services.ex_currency_rates import rates_on
    try:return rates_on(on)
    except ValueError as exc:raise HTTPException(422,str(exc)) from exc


from app.services.ex_goods_import import GoodsFileIn
from app.services.ex_goods_import_profiles import ProfilesPut as GoodsProfilesPut

@router.get('/ex-goods-import/profiles/me')
def goods_import_profiles(response:Response,db=Depends(get_db),current_user=Depends(get_current_user)):
    staff(current_user)
    from app.services.ex_goods_import_profiles import get_profiles
    response.headers['Cache-Control']='no-store'
    return get_profiles(db,int(current_user.client_id),int(current_user.id))

@router.put('/ex-goods-import/profiles/me')
def save_goods_import_profiles(payload:GoodsProfilesPut,request:Request,response:Response,db=Depends(get_db),current_user=Depends(get_current_user)):
    staff(current_user)
    from app.services.ex_goods_import_profiles import put_profiles
    result=put_profiles(db,int(current_user.client_id),int(current_user.id),payload,request)
    db.commit();response.headers['Cache-Control']='no-store'
    return result

from app.services.ex_goods_import import GoodsFileIn

@router.post('/ex-goods-import/parse')
def parse_ex_goods(payload:GoodsFileIn,current_user=Depends(get_current_user)):
    staff(current_user)
    from app.services.ex_goods_import import parse_goods_file
    return parse_goods_file(payload)


@router.get('/ex-commodity-codes')
def ex_commodity_codes(q:str=Query('',max_length=100),parent:str=Query('',max_length=32),
                       offset:int=Query(0,ge=0,le=20000),limit:int=Query(50,ge=1,le=200),
                       expanded:bool=False,record_id:int|None=Query(None,ge=1),current_user=Depends(get_current_user)):
    from app.services.ex_commodity_codes import list_ex_commodity_codes
    return list_ex_commodity_codes(q=q,parent=parent,offset=offset,limit=limit,expanded=expanded,record_id=record_id)


@router.get('/exchange-rate')
def exchange_rate(currency:str=Query(...,pattern=r'^[A-Za-z]{3}$'),on:date|None=None,
                  current_user=Depends(get_current_user)):
    """Read one dated official customs rate. An HTTP read never refreshes sources."""
    staff(current_user)
    return lookup_rate(currency,on=on)
