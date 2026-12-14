"""Tenant goods catalogue: native OrgaPrk code/description only, never a whole GoodsItem."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import re
from uuid import uuid4
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator
from sqlalchemy import text

MAX_CATALOGUE=20000
FIELDS={'source_code':'Kodas','description1':'Pavadinimas 1','description2':'Pavadinimas 2','description3':'Pavadinimas 3','logic_warning':'Pastaba loginei kontrolei','source_key':'Šaltinio įrašo raktas','source_version':'Šaltinio versija'}

class GoodsIn(BaseModel):
    model_config=ConfigDict(extra='forbid')
    source_code:str=Field(min_length=1,max_length=10)
    description1:str=Field(default='',max_length=170)
    description2:str=Field(default='',max_length=170)
    description3:str=Field(default='',max_length=170)
    logic_warning:str=Field(default='',max_length=2000)
    active:StrictBool=True
    version:int=Field(default=0,ge=0,strict=True)

    @field_validator('source_code','description1','description2','description3','logic_warning')
    @classmethod
    def no_controls(cls,value):
        if re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]',value):raise ValueError('Valdymo simboliai neleidžiami.')
        return value

class GoodsSelectionIn(BaseModel):
    model_config=ConfigDict(extra='forbid')
    version:int=Field(gt=0,strict=True)
    record_id:int|None=Field(default=None,gt=0,strict=True)

class GoodsImportIn(BaseModel):
    model_config=ConfigDict(extra='forbid')
    rows:list[list[str]]=Field(min_length=1,max_length=500)
    mapping:dict[str,StrictInt]
    namespace:str=Field(default='spreadsheet',min_length=1,max_length=60,pattern=r'^[A-Za-z0-9_.-]+$')
    selected:list[StrictInt]=Field(default_factory=list,max_length=500)
    fingerprint:str=Field(default='',max_length=64)

def fail(message,status=422):raise HTTPException(status,message)

def guard(user):
    role=getattr(getattr(user,'role',None),'name',None)
    if role not in ('admin','manager'):fail('Reikalingos vadybininko teisės.',403)
    if not isinstance(user.client_id,int) or user.client_id<=0:fail('Kliento aplinka nenustatyta.',403)

def values(payload):
    code=payload.source_code
    ex=code[:8] if re.fullmatch(r'(?:[0-9]{8}|[0-9]{10})',code) else None
    description=payload.description1+payload.description2+payload.description3
    if not description.strip():fail('Įrašykite prekės pavadinimą.')
    if payload.active and not ex:fail('Aktyviam EX įrašui reikia 8 arba 10 skaitmenų šaltinio kodo. Netinkamą kodą išsaugokite neaktyvų peržiūrai.')
    result=payload.model_dump(exclude={'version'})
    result.update(ex_code=ex,description=description,active=int(payload.active))
    return result

def content_hash(data):
    return sha256(json.dumps(data,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()

def row_value(row,user):
    value=dict(row);value['active']=bool(value['active'])
    value['selectable']=value['active'] and bool(value['ex_code']) and value['client_id']==user.client_id
    return value

def list_goods(db,user,*,q='',offset=0,include_inactive=False,all_clients=False):
    guard(user)
    if all_clients and user.role.name!='admin':fail('Visų aplinkų peržiūra leidžiama tik administratoriui.',403)
    if not isinstance(q,str) or len(q)>150 or type(offset) is not int or not 0<=offset<=1000000:fail('Netinkama paieškos užklausa.')
    pattern='%'+q.casefold().replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%'
    where="(:all_clients=1 OR g.client_id=:cid) AND (lower(g.source_code) LIKE :q ESCAPE '\\' OR lower(g.description) LIKE :q ESCAPE '\\')"+('' if include_inactive else ' AND g.active=1')
    rows=db.execute(text('SELECT g.*,c.name AS client_name FROM declaration_goods_catalogue g JOIN clients c ON c.id=g.client_id WHERE '+where+' ORDER BY g.source_code,g.id LIMIT 101 OFFSET :offset'),{'cid':user.client_id,'q':pattern,'all_clients':int(all_clients),'offset':offset}).mappings().all()
    return {'items':[row_value(r,user) for r in rows[:100]],'has_more':len(rows)>100,'offset':offset,'all_clients':all_clients}

def get_goods(db,user,ident,*,all_clients=False):
    guard(user)
    if all_clients and user.role.name!='admin':fail('Visų aplinkų peržiūra leidžiama tik administratoriui.',403)
    row=db.execute(text('SELECT g.*,c.name AS client_name FROM declaration_goods_catalogue g JOIN clients c ON c.id=g.client_id WHERE g.id=:id AND (:all_clients=1 OR g.client_id=:cid)'),{'id':ident,'cid':user.client_id,'all_clients':int(all_clients)}).mappings().first()
    if not row:fail('Įrašas neprieinamas.',404)
    return row_value(row,user)

def lock_client(db,user):
    suffix=' FOR UPDATE' if db.get_bind().dialect.name=='postgresql' else ''
    if db.execute(text('SELECT id FROM clients WHERE id=:cid'+suffix),{'cid':user.client_id}).scalar_one_or_none() is None:fail('Kliento aplinka neprieinama.',403)

def insert_goods(db,user,data,*,system='manual',source_key=None,source_version=''):
    count=db.execute(text('SELECT count(*) FROM declaration_goods_catalogue WHERE client_id=:cid'),{'cid':user.client_id}).scalar_one()
    if count>=MAX_CATALOGUE:fail('Katalogo riba – 20 000 įrašų vienai aplinkai.')
    now=datetime.now(timezone.utc);ident=str(uuid4())
    args={**data,'id':ident,'cid':user.client_id,'uid':user.id,'now':now,'system':system,'key':source_key or ident,'source_version':source_version,'hash':content_hash(data)}
    db.execute(text('''INSERT INTO declaration_goods_catalogue(id,client_id,source_system,source_key,source_version,source_hash,source_code,ex_code,description1,description2,description3,description,logic_warning,active,version,created_at,updated_at,created_by,updated_by)
        VALUES(:id,:cid,:system,:key,:source_version,:hash,:source_code,:ex_code,:description1,:description2,:description3,:description,:logic_warning,:active,1,:now,:now,:uid,:uid)'''),args)
    return ident

def create_goods(db,user,payload):
    guard(user)
    if payload.version:fail('Naujo įrašo versija turi būti 0.')
    data=values(payload);lock_client(db,user)
    return get_goods(db,user,insert_goods(db,user,data))

def update_goods(db,user,ident,payload):
    guard(user);data=values(payload)
    if not payload.version:fail('Atnaujinimui reikalinga įrašo versija.')
    args={**data,'id':ident,'cid':user.client_id,'uid':user.id,'now':datetime.now(timezone.utc),'version':payload.version}
    # Preserve import source_hash/version as provenance. A later source change is a conflict, never an overwrite.
    result=db.execute(text('''UPDATE declaration_goods_catalogue SET source_code=:source_code,ex_code=:ex_code,
        description1=:description1,description2=:description2,description3=:description3,description=:description,
        logic_warning=:logic_warning,active=:active,version=version+1,updated_at=:now,updated_by=:uid
        WHERE id=:id AND client_id=:cid AND version=:version'''),args)
    if result.rowcount!=1:fail('Įrašas neprieinamas arba jau pakeistas. Atnaujinkite sąrašą.',409)
    return get_goods(db,user,ident)

def select_goods(db,user,ident,payload):
    guard(user);row=get_goods(db,user,ident)
    if row['version']!=payload.version:fail('Katalogo įrašas pasikeitė. Atnaujinkite pasirinkimą.',409)
    if not row['selectable']:fail('Pasirinkite aktyvų šios aplinkos EX katalogo įrašą.',409)
    if payload.record_id is not None:
        record=db.execute(text('SELECT client_id,record_type,status,is_archived,mrn FROM records WHERE id=:id'),{'id':payload.record_id}).mappings().first()
        if not record or record['client_id']!=user.client_id:fail('Deklaracija neprieinama šioje aplinkoje.',403)
        if record['record_type']!='EX' or record['status']!='draft' or record['is_archived'] or record['mrn']:fail('Katalogą taikyti galima tik aktyviam EX juodraščiui be MRN.',409)
        dataset=db.execute(text('SELECT status,dataset_json FROM record_datasets WHERE record_id=:id ORDER BY version_no DESC LIMIT 1'),{'id':payload.record_id}).mappings().first()
        if dataset:
            try:data=json.loads(dataset['dataset_json']) if isinstance(dataset['dataset_json'],str) else dataset['dataset_json']
            except (ValueError,TypeError):fail('Deklaracijos duomenys neprieinami.',409)
            metadata=data.get('metadata') if isinstance(data,dict) else None
            if dataset['status']!='draft' or not isinstance(metadata,dict) or metadata.get('customs_form_id')!='ex-ie515-3.10':fail('Naujausia duomenų versija nėra redaguojamas EX 3.10 blankas.',409)
    # Response is a reviewed choice, not an XML patch or a declaration write.
    return {'id':row['id'],'version':row['version'],'client_id':row['client_id'],'source_code':row['source_code'],
            'code':row['ex_code'],'description':row['description'],'logic_warning':row['logic_warning'],'selectable':True}

def parse_goods_catalogue_file(payload):
    from app.services.party_import import parse_file
    table=parse_file(payload)  # existing bounded XLSX/CSV parser; numeric-code cells keep registry's default rules
    aliases={**{k:k for k in FIELDS},'kodas':'source_code','pavad1':'description1','pavad2':'description2','pavad3':'description3','pastaba':'logic_warning','version':'source_version'}
    aliases.update({label.casefold():key for key,label in FIELDS.items()})
    mapping={}
    for i,header in enumerate(table['headers']):
        field=aliases.get(header.strip().casefold())
        if field and field not in mapping:mapping[field]=i
    return {**table,'mapping':mapping,'fields':FIELDS}

def preview_import(db,user,payload):
    guard(user)
    if len(json.dumps(payload.rows,ensure_ascii=False).encode())>750000:fail('Lentelė per didelė; padalinkite failą.')
    if not payload.mapping or 'source_code' not in payload.mapping or not any(k.startswith('description') for k in payload.mapping):fail('Susiekite kodą ir bent vieną pavadinimo dalį.')
    if any(k not in FIELDS or type(v) is not int or not 0<=v<60 for k,v in payload.mapping.items()) or len(set(payload.mapping.values()))!=len(payload.mapping):fail('Netinkamas stulpelių susiejimas.')
    report=[];seen=set()
    for index,row in enumerate(payload.rows):
        result={'index':index,'row':index+2,'status':'invalid','message':''}
        try:
            if len(row)>60 or any(len(c)>10000 for c in row):raise ValueError('Per daug stulpelių arba per ilgas langelis.')
            fields={k:(row[v] if v<len(row) else '') for k,v in payload.mapping.items()}
            supplied_key=fields.pop('source_key','');source_version=fields.pop('source_version','')
            if len(supplied_key)>100 or len(source_version)>80 or re.search(r'[\x00-\x1f\x7f]',supplied_key+source_version):raise ValueError('Netinkamas šaltinio raktas arba versija.')
            # Malformed original codes are retained inactive for review, without guessing.
            active=bool(re.fullmatch(r'(?:[0-9]{8}|[0-9]{10})',fields.get('source_code','')))
            candidate=values(GoodsIn(**fields,active=active))
            digest=content_hash(candidate);key=payload.namespace+':'+(supplied_key or digest)
            existing=db.execute(text("SELECT id,source_hash,version FROM declaration_goods_catalogue WHERE client_id=:cid AND source_system='file' AND source_key=:key"),{'cid':user.client_id,'key':key}).mappings().first()
            status='new'
            if key in seen:status='duplicate'
            elif existing:status='existing' if existing['source_hash']==digest else 'conflict'
            seen.add(key)
            result.update(status=status,goods=candidate,source_key=key,source_version=source_version,source_hash=digest,
                existing_version=existing['version'] if existing else None,
                message='Netinkamas EX kodas: bus neaktyvus peržiūrai.' if not active else '')
            if status=='conflict':result['message']='Šaltinio raktas jau yra su kitais duomenimis; esamas įrašas nebus perrašytas.'
        except (ValueError,HTTPException) as exc:
            result['message']=exc.detail if isinstance(exc,HTTPException) else str(exc)
        report.append(result)
    # Bind the review to exact source contents, not mutable DB statuses. Commit rechecks
    # every selected row under the tenant lock; a retry safely skips identical imports.
    fingerprint=content_hash({'client_id':user.client_id,'namespace':payload.namespace,'rows':payload.rows,'mapping':payload.mapping})
    return {'items':report,'fingerprint':fingerprint,'counts':{key:sum(r['status']==key for r in report) for key in ('new','existing','conflict','duplicate','invalid')}}

def commit_import(db,user,payload):
    guard(user);lock_client(db,user);preview=preview_import(db,user,payload)
    if not payload.fingerprint or payload.fingerprint!=preview['fingerprint']:fail('Importo peržiūra pasikeitė; peržiūrėkite lentelę dar kartą.',409)
    if not payload.selected or len(set(payload.selected))!=len(payload.selected) or any(type(i) is not int or i<0 or i>=len(preview['items']) for i in payload.selected):fail('Pasirinkite nesikartojančias importuojamas eilutes.')
    rows=[preview['items'][i] for i in payload.selected]
    if any(r['status'] not in ('new','existing') for r in rows):fail('Pasirinktos eilutės turi klaidų, konfliktų arba kartojasi.')
    ids=[]
    for row in rows:
        if row['status']=='new':ids.append(insert_goods(db,user,row['goods'],system='file',source_key=row['source_key'],source_version=row['source_version']))
    return {'created':len(ids),'ids':ids,'skipped':len(rows)-len(ids)}
