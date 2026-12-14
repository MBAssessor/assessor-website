"""Bounded external registry tables. No macros, formulas, links or files are executed."""
import base64, csv, hashlib, io, json, posixpath, re, zipfile
import xml.etree.ElementTree as ET
from decimal import Decimal
from pydantic import BaseModel, ConfigDict, Field
from fastapi import HTTPException
from sqlalchemy import text
from app.schemas.party_registry import PartyDetails, RegistryKind

MAX_BYTES=512*1024
MAX_ROWS=500
NS={'s':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
FIELDS={'name':'Pavadinimas','eori':'EORI kodas','country':'Šalis','street':'Gatvė ir numeris','postcode':'Pašto kodas','city':'Miestas','organization_eori':'Atstovaujamos įmonės EORI','organization_code':'Atstovaujamos įmonės kodas'}
DETAIL_LABELS=['Įmonės kodas','Statusas','PVM mok. kodas','TIR turėtojo ID','AEO tipas','AEO pažymėjimas','Patikimas','Pavadinimas, antra eilutė','Kontaktinis asmuo','Telefonas','El. paštas','Vadovas','Vadovo telefonas','Sąskaita','Banko kodas','Bankas','Bankas, antra eilutė','Atstovo vardas, pavardė','Pareigos','Asmens kodas','Paso numeris','Pažymėjimo numeris','PM vartotojo kodas','Atstovo telefonas','Atstovo el. paštas','Pastabos','Pastaba loginei kontrolei','Dokumentai (JSON)','Garantijos (JSON)']
FIELDS.update({k:label for k,label in zip(PartyDetails.model_fields,DETAIL_LABELS)})

class FileIn(BaseModel):
    model_config=ConfigDict(extra='forbid')
    filename:str=Field(max_length=255)
    content:str=Field(max_length=700000)
    encoding:str='utf-8-sig'
    sheet:str=Field(default='',max_length=255)

class TableIn(BaseModel):
    model_config=ConfigDict(extra='forbid')
    registry_kind:RegistryKind
    rows:list[list[str]]=Field(min_length=1,max_length=MAX_ROWS)
    mapping:dict[str,int]
    fingerprint:str=Field(default='',max_length=64)
    selected:list[int]=Field(default_factory=list,max_length=MAX_ROWS)

def fail(message):raise HTTPException(422,message)
def xml(data):
    if b'\x00' in data:fail('Excel XML turi būti UTF-8 formato.')
    if re.search(br'<!\s*(DOCTYPE|ENTITY)',data,re.I):fail('XML esybės ir DTD nepalaikomi.')
    return ET.fromstring(data)

def xlsx_numeric_decimal(value):
    # Numeric worksheet XML is a decimal lexical string, never a binary float.
    # Excel cannot reliably retain more than 15 significant numeric digits.
    if len(value)>64 or not re.fullmatch(r'-?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]{1,3})?',value):
        fail('Excel skaitinio langelio formatas netinkamas.')
    number=Decimal(value)
    significant=''.join(str(d) for d in number.as_tuple().digits).rstrip('0') or '0'
    if not number.is_finite() or abs(number.adjusted())>100 or len(significant)>15:
        fail('Excel skaitinis langelis viršija patikimą tikslumą. Reikšmę pateikite tekstu.')
    expanded=format(number,'f')
    if '.' in expanded:expanded=expanded.rstrip('0').rstrip('.')
    return '0' if number==0 else expanded

def xlsx(data,sheet,*,allow_decimal_cells=False,include_row_numbers=False):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        entries=z.infolist()
        if len(entries)>500 or sum(i.file_size for i in entries)>16*1024*1024:fail('Excel išskleistas failas per didelis.')
        if len(set(z.namelist()))!=len(entries):fail('Netinkama Excel failo struktūra.')
        if any('vbaproject' in i.filename.lower() for i in entries):fail('Failai su makrokomandomis nepalaikomi.')
        workbook=xml(z.read('xl/workbook.xml'))
        rels={r.get('Id'):r for r in xml(z.read('xl/_rels/workbook.xml.rels'))}
        sheets=workbook.findall('s:sheets/s:sheet',NS)
        names=[s.get('name','') for s in sheets]
        chosen=next((s for s in sheets if s.get('name')==(sheet or names[0])),None) if names else None
        if chosen is None:fail('Excel lapas nerastas.')
        relation=rels.get(chosen.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'))
        if relation is None or relation.get('TargetMode')=='External':fail('Netinkamas Excel lapo ryšys.')
        target=relation.get('Target','')
        target=posixpath.normpath(target.lstrip('/') if target.startswith('/') else 'xl/'+target)
        if not target.startswith('xl/worksheets/'):fail('Netinkamas Excel lapo kelias.')
        strings=[]
        if 'xl/sharedStrings.xml' in z.namelist():
            strings=[''.join(si.itertext()) for si in xml(z.read('xl/sharedStrings.xml')).findall('s:si',NS)]
        formats={};styles=[]
        if 'xl/styles.xml' in z.namelist():
            st=xml(z.read('xl/styles.xml'));formats={n.get('numFmtId'):n.get('formatCode','') for n in st.findall('s:numFmts/s:numFmt',NS)}
            styles=[formats.get(x.get('numFmtId'),'') for x in st.findall('s:cellXfs/s:xf',NS)]
        rows=[];warnings=[];row_numbers=[]
        for row in xml(z.read(target)).findall('s:sheetData/s:row',NS):
            values={}
            for cell in row.findall('s:c',NS):
                if cell.find('s:f',NS) is not None:fail('Excel formulės neimportuojamos. Nukopijuokite ir įklijuokite tik reikšmes, tada įkelkite failą iš naujo.')
                match=re.fullmatch(r'([A-Z]+)([0-9]+)',cell.get('r',''))
                if not match:fail('Netinkama Excel langelio koordinatė.')
                col=0
                for char in match[1]:col=col*26+ord(char)-64
                value=cell.findtext('s:v','',NS);kind=cell.get('t','n')
                if kind=='s':value=strings[int(value)]
                elif kind=='inlineStr':value=''.join(cell.find('s:is',NS).itertext())
                elif kind=='b':value='true' if value=='1' else 'false'
                elif kind not in ('n','str'):fail('Excel turi klaidos arba datos tipo langelį. Rekvizitus pateikite tekstu.')
                if value and kind=='n':
                    if allow_decimal_cells:value=xlsx_numeric_decimal(value)
                    elif 'e' in value.lower() or '.' in value or len(value)>15:fail('Excel skaitinis kodas nėra tikslus tekstinis identifikatorius. Kodų, telefonų ir sąskaitų stulpelius pateikite tekstu.')
                    style=int(cell.get('s','0'));fmt=styles[style] if style<len(styles) else ''
                    if re.fullmatch('0{2,35}',fmt) and (not allow_decimal_cells or re.fullmatch(r'[0-9]+',value)):value=value.zfill(len(fmt))
                    warnings=['Excel skaitiniai langeliai: patikrinkite pradžios nulius. Kodus ir telefonus rekomenduojama saugoti tekstu.']
                if value:
                    if col>60:fail('Leidžiama iki 60 stulpelių.')
                    values[col-1]=value
            if values:
                rows.append([values.get(i,'') for i in range(max(values)+1)])
                row_numbers.append(int(row.get('r',str(len(rows)))))
            if len(rows)>MAX_ROWS+1:fail('Vienu kartu galima importuoti iki 500 įrašų.')
        return (rows,names,warnings,row_numbers) if include_row_numbers else (rows,names,warnings)

def parse_file(payload,*,allow_decimal_cells=False,first_row_is_header=True):
    try:data=base64.b64decode(payload.content,validate=True)
    except Exception:fail('Netinkami failo duomenys.')
    if len(data)>MAX_BYTES:fail('Failas turi būti ne didesnis nei 512 KB.')
    ext=payload.filename.rsplit('.',1)[-1].lower();sheets=[];warnings=[]
    try:
        if ext=='xlsx':rows,sheets,warnings,row_numbers=xlsx(data,payload.sheet,allow_decimal_cells=allow_decimal_cells,include_row_numbers=True)
        elif ext in ('csv','tsv','json'):
            if payload.encoding not in ('utf-8-sig','cp1257'):fail('Nepalaikoma koduotė.')
            content=data.decode(payload.encoding)
            if ext=='json':
                records=json.loads(content)
                if not isinstance(records,list) or not records or any(not isinstance(r,dict) for r in records):fail('JSON turi būti objektų sąrašas su stulpelių pavadinimais.')
                headers=list(dict.fromkeys(k for r in records for k in r))
                rows=[headers]+[[json.dumps(r.get(k),ensure_ascii=False) if isinstance(r.get(k),(dict,list,bool)) else str(r.get(k) if r.get(k) is not None else '') for k in headers] for r in records]
            else:
                delimiter='\t' if ext=='tsv' else csv.Sniffer().sniff(content[:8192],delimiters=',;\t').delimiter
                rows=list(csv.reader(io.StringIO(content),delimiter=delimiter))
        else:fail('Palaikomi .xlsx, .csv, .tsv, .json failai. Seną .xls išsaugokite kaip .xlsx arba CSV.')
    except HTTPException:raise
    except Exception:fail('Failo perskaityti nepavyko. Patikrinkite formatą, koduotę ir lentelės struktūrą.')
    if ext!='xlsx':row_numbers=list(range(1,len(rows)+1))
    kept=[(r,n) for r,n in zip(rows,row_numbers) if any(str(c).strip() for c in r)]
    rows=[r for r,n in kept];row_numbers=[n for r,n in kept]
    offset=1 if first_row_is_header else 0
    if not 1<=len(rows)-offset<=MAX_ROWS:fail('Reikia nuo 1 iki 500 duomenų eilučių; patikrinkite pirmos eilutės pasirinkimą.')
    width=len(rows[0])
    if not width or width>60 or any(len(r)>width for r in rows):fail('Lentelės stulpeliai turi atitikti antraštės eilutę (iki 60).')
    rows=[r+['']*(width-len(r)) for r in rows]
    if any(len(c)>10000 for r in rows for c in r):fail('Vieno langelio reikšmė per ilga.')
    norm=lambda s:re.sub(r'[^a-z0-9]','',__import__('unicodedata').normalize('NFKD',s.casefold()).encode('ascii','ignore').decode())
    aliases={norm(v):k for k,v in FIELDS.items()};aliases.update({norm(k):k for k in FIELDS});aliases.update({'eori':'eori','pavad':'name','imonespavadinimas':'name','imoneskodas':'company_code','salieskodas':'country','atstovas':'representative_name'})
    mapping={}
    for i,h in enumerate(rows[0]):
        field=aliases.get(norm(h))
        if field and field not in mapping:mapping[field]=i
    return {'headers':rows[0] if first_row_is_header else [f'Stulpelis {i+1}' for i in range(width)],'rows':rows[offset:],'mapping':mapping if first_row_is_header else {},'fields':FIELDS,'sheets':sheets,'sheet':payload.sheet or (sheets[0] if sheets else ''),'warnings':warnings,'data_start_row':offset+1,'row_numbers':row_numbers[offset:]}

def preview_table(payload,db,cid):
    from app.api.v1.endpoints.reference_data import PartyIn,registry_values
    if len(json.dumps(payload.rows,ensure_ascii=False).encode())>750000:fail('Lentelė per didelė; padalinkite failą.')
    if not payload.mapping or any(k not in FIELDS or v<0 or v>=60 for k,v in payload.mapping.items()):fail('Netinkamas stulpelių susiejimas.')
    if len(set(payload.mapping.values()))!=len(payload.mapping):fail('Vienas stulpelis negali būti susietas su keliais laukais.')
    existing=[dict(r) for r in db.execute(text('SELECT * FROM declaration_parties WHERE client_id=:cid'),{'cid':cid}).mappings()]
    for p in existing:p['details']=json.loads(p['details_json'])
    norm=lambda s:str(s or '').strip().casefold()
    report=[];seen=[]
    for index,row in enumerate(payload.rows):
        item={'row':index+2,'index':index,'status':'invalid','message':'','name':''}
        try:
            if len(row)>60 or any(len(c)>10000 for c in row):raise ValueError('Per daug stulpelių arba per ilgas langelis.')
            fields={k:(row[v].strip() if v<len(row) else '') for k,v in payload.mapping.items()}
            item['name']=fields.get('name','');details={k:v for k,v in fields.items() if k in PartyDetails.model_fields and v}
            if 'trusted' in details:
                if norm(details['trusted']) not in ('true','false','1','0','taip','ne'):raise ValueError('Patikimas: leidžiama taip/ne arba true/false.')
                details['trusted']=norm(details['trusted']) in ('true','1','taip')
            for k in ('documents','guarantees'):
                if k in details:details[k]=json.loads(details[k])
            company=None
            if payload.registry_kind=='representative':
                e=norm(fields.get('organization_eori'));c=norm(fields.get('organization_code'))
                companies=[p for p in existing if p['registry_kind'] in ('lt','foreign') and ((e and norm(p['eori'])==e) or (c and norm(p['details'].get('company_code'))==c))]
                if len(companies)!=1:raise ValueError('Atstovui reikia vienareikšmiškai nurodyti šios aplinkos įmonės EORI arba kodą. Pirmiau importuokite įmones.')
                company=companies[0]
                if e and norm(company['eori'])!=e or c and norm(company['details'].get('company_code'))!=c:raise ValueError('Įmonės EORI ir kodas nurodo skirtingus įrašus.')
            base={k:fields.get(k,'') for k in ('name','eori','country','street','postcode','city')}
            if company:
                for k in base:
                    if not base[k]:base[k]=company[k]
            base['country']=base['country'].upper() or ('LT' if payload.registry_kind=='lt' else '')
            party=PartyIn(**base,registry_kind=payload.registry_kind,organization_id=company['id'] if company else None,details=details)
            registry_values(party,db,cid)
            item['name']=party.name;candidate=party.model_dump();item['party']=candidate
            def matches(p):
                d=p['details']
                if p['registry_kind']!=payload.registry_kind:return False
                if company:
                    return p.get('organization_id')==company['id'] and ((details.get('certificate_number') and norm(details['certificate_number'])==norm(d.get('certificate_number'))) or norm(details.get('representative_name'))==norm(d.get('representative_name')))
                return bool((party.eori and norm(p['eori'])==norm(party.eori)) or (details.get('company_code') and p['country']==party.country and norm(d.get('company_code'))==norm(details['company_code'])) or (not party.eori and not details.get('company_code') and p['country']==party.country and norm(p['name'])==norm(party.name)))
            matches_existing=[p for p in existing if matches(p)]
            if matches_existing:item.update(status='existing',message='Jau yra registre; esamas įrašas nebus keičiamas.')
            elif any(matches(p) for p in seen):item.update(status='duplicate',message='Pasikartoja šiame faile; bus praleista.')
            else:item.update(status='new',message='Naujas įrašas.');seen.append(candidate)
        except HTTPException as e:item['message']=str(e.detail)
        except Exception as e:
            from pydantic import ValidationError
            item['message']='; '.join(FIELDS.get(str(x['loc'][-1]),str(x['loc'][-1]))+': '+('privaloma reikšmė.' if x['type'] in ('string_too_short','missing') else 'netinkamas formatas arba viršytas leidžiamas ilgis.') for x in e.errors()) if isinstance(e,ValidationError) else str(e)
        report.append(item)
    signature=hashlib.sha256(json.dumps({'client_id':cid,'kind':payload.registry_kind,'rows':report,'versions':[(p['id'],p['version']) for p in sorted(existing,key=lambda p:p['id'])]},sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    return {'items':report,'fingerprint':signature,'counts':{s:sum(i['status']==s for i in report) for s in ('new','existing','duplicate','invalid')}}

def commit_table(payload,request,db,user):
    from app.api.v1.endpoints.reference_data import PartyIn,registry_values
    from app.services.audit import log_event
    from datetime import datetime,timezone
    from uuid import uuid4
    lock=' FOR UPDATE' if db.bind.dialect.name=='postgresql' else ''
    db.execute(text('SELECT id FROM clients WHERE id=:cid'+lock),{'cid':user.client_id}).scalar_one()
    preview=preview_table(payload,db,user.client_id)
    if not payload.fingerprint or preview['fingerprint']!=payload.fingerprint:raise HTTPException(409,'Peržiūros arba registro duomenys pasikeitė. Pakartokite patikrą.')
    selected=set(payload.selected)
    if not selected or len(selected)!=len(payload.selected) or any(i<0 or i>=len(preview['items']) or preview['items'][i]['status']!='new' for i in selected):fail('Pasirinkite tik patikrintus naujus įrašus.')
    ids=[]
    try:
        for i in sorted(selected):
            args=registry_values(PartyIn(**preview['items'][i]['party']),db,user.client_id);ident=str(uuid4())
            args.update(id=ident,cid=user.client_id,uid=user.id,now=datetime.now(timezone.utc),active=1)
            db.execute(text('''INSERT INTO declaration_parties(id,client_id,name,eori,country,city,street,postcode,role,active,version,updated_at,updated_by,registry_kind,organization_id,details_json,created_by,created_at)
              VALUES(:id,:cid,:name,:eori,:country,:city,:street,:postcode,:role,1,1,:now,:uid,:registry_kind,:organization_id,:details_json,:uid,:now)'''),args);ids.append(ident)
        log_event(db,'declaration_party.file_imported',user.client_id,user.id,request,{'created_ids':ids,'registry_kind':payload.registry_kind,'fingerprint':payload.fingerprint})
    except Exception:db.rollback();raise
    return {'created':len(ids),'ids':ids,'skipped':len(preview['items'])-len(ids)}
