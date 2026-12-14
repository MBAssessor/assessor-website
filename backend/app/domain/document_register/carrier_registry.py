"""Read-only tenant carrier resolution from a fresh server CMR observation.

Caller must regenerate the byte/layout-verified observation and call this lookup
again before applying its proposal. This module never trusts a client attestation,
writes a party, sends a question, or checks an external EORI service.
"""
from copy import deepcopy
import hashlib,json,re,unicodedata,sqlite3
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

VERSION='carrier_registry_v1'
ROLES={'cmr_box16_carrier','cmr_box23_carrier'}
PARTY_FIELDS=('id','version','registry_kind','name','eori','country','city','street','postcode')

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=True,allow_nan=False).encode()).hexdigest()

def normalize(value):
    value=unicodedata.normalize('NFKC',value).casefold()
    return ' '.join(re.sub('["“”„«»]','',value).split())

def _field(observation,key):
    item=observation.get('fields',{}).get(key)
    if not isinstance(item,dict):return None
    value=item.get('value');e=item.get('evidence',{});geometry=item.get('layout_evidence',{})
    confidence=item.get('confidence')
    if (not isinstance(e,dict) or not isinstance(value,str) or not value.strip() or len(value)>500
        or any(unicodedata.category(c) in ('Cc','Cf','Cs') for c in value)
        or isinstance(confidence,bool) or not isinstance(confidence,(int,float)) or not 85<=confidence<=100
        or e.get('document_id')!=observation.get('document_id') or e.get('source_sha256')!=observation.get('source_sha256')
        or type(e.get('page')) is not int or e['page']<1
        or type(e.get('start')) is not int or type(e.get('end')) is not int or not 0<=e['start']<e['end']
        or not isinstance(e.get('raw_value'),str) or len(e['raw_value'])!=e['end']-e['start']
        or not isinstance(geometry,dict) or geometry.get('role') not in ROLES
        or not geometry.get('words') or not geometry.get('anchors')):return None
    if not any(x.get('role')==geometry['role'] and x.get('fields',{}).get(key)==item for x in observation['observations']):return None
    return deepcopy(item)

def _country(field):
    if not field:return None,None
    from app.domain.document_register.shipment_countries import reference,fold
    try:ref=reference()
    except (OSError,ValueError,sqlite3.Error):return None,None
    if (not isinstance(ref,dict) or ref.get('list_id')!='419COM' or not isinstance(ref.get('sha256'),str)
        or not re.fullmatch('[a-f0-9]{64}',ref['sha256']) or not isinstance(ref.get('aliases'),dict)):return None,None
    value=field['value']
    matches=[code for code,names in ref['aliases'].items() if value==code or fold(value.strip('.,')) in {fold(n) for n in names}]
    if len(matches)!=1:return None,{k:ref[k] for k in ('list_id','sha256','on')}
    return matches[0],{k:ref[k] for k in ('list_id','sha256','on')}

def lookup_carrier(db,client_id,carrier_observation):
    """Proposal only. Exact name plus corroboration; no one-party/fuzzy fallback."""
    base={'version':VERSION,'state':'source_unavailable','reason':'carrier_source_unavailable','proposal':None,
        'question_draft':None,'can_apply':False,'can_send':False,'requires_fresh_recheck':True,
        'external_eori_check':'informational_only'}
    o=carrier_observation
    if (type(client_id) is not int or client_id<1 or not isinstance(o,dict) or o.get('version')!='cmr_carrier_v1'
        or type(o.get('document_id')) is not int or o['document_id']<1
        or not isinstance(o.get('source_sha256'),str) or not re.fullmatch('[a-f0-9]{64}',o['source_sha256'])
        or not isinstance(o.get('fields'),dict)):return base
    # Accept only the parser's conflict-free aggregate, never select one of two
    # contradictory carrier boxes ourselves.
    if (not isinstance(o.get('observations'),list) or not o['observations']
        or any(not isinstance(x,dict) or x.get('role') not in ROLES or not isinstance(x.get('fields'),dict) for x in o['observations'])):return base
    for key in ('name','country','country_name','company_code','vat_number','eori'):
        values={normalize(f['value']) for x in o['observations'] if isinstance((f:=x.get('fields',{}).get(key)),dict) and isinstance(f.get('value'),str)}
        if len(values)>1:return {**base,'state':'source_conflict','reason':'carrier_source_role_conflict'}
    name=_field(o,'name')
    if not name:return base
    fields={key:item for key in ('name','address','country','country_name','company_code','vat_number','eori') if (item:=_field(o,key))}
    source={'document_id':o['document_id'],'source_sha256':o['source_sha256'],'fields':fields,
        'roles':sorted({x['role'] for x in o['observations']})}
    base['observation_sha256']=digest(source);base['source']=source
    try:
        # no_autoflush avoids turning a read-only lookup into a caller's write.
        if db.new or db.dirty or db.deleted:
            return {**base,'state':'registry_unavailable','reason':'carrier_registry_requires_clean_session'}
        with db.no_autoflush:
            with db.begin_nested():
                rows=db.execute(text("""SELECT id,version,registry_kind,name,eori,country,city,street,postcode,details_json
                    FROM declaration_parties WHERE client_id=:cid AND active=1
                    AND registry_kind IN ('lt','foreign') ORDER BY id LIMIT 10001"""),{'cid':client_id}).mappings().all()
    except SQLAlchemyError:
        return {**base,'state':'registry_unavailable','reason':'carrier_registry_read_failed'}
    if len(rows)>10000:return {**base,'state':'registry_unavailable','reason':'carrier_registry_lookup_budget'}
    matches=[]
    try:
        for row in rows:
            from app.domain.document_register.carrier_identity import name_key
            if name_key(row['name'])!=name_key(name['value']):continue
            details=json.loads(row['details_json'] or '{}')
            if (not isinstance(details,dict) or type(row['version']) is not int or row['version']<1
                or not re.fullmatch('[A-Z]{2}',row['country'] or '')
                or (row['registry_kind']=='lt')!=(row['country']=='LT')):raise ValueError('invalid_party')
            snapshot={k:row[k] for k in PARTY_FIELDS}
            snapshot['details']={k:details.get(k,'') for k in ('company_code','vat_number')}
            matches.append(snapshot)
    except (ValueError,TypeError):return {**base,'state':'registry_unavailable','reason':'carrier_registry_data_invalid'}
    base['registry_fingerprint']=digest({'version':VERSION,'client_id':client_id,'name':normalize(name['value']),'parties':matches})
    country,reference=_country(fields.get('country') or fields.get('country_name'))
    if (fields.get('country') or fields.get('country_name')) and not reference:
        return {**base,'state':'registry_unavailable','reason':'carrier_country_reference_unavailable'}
    verified=[]
    for party in matches:
        evidence=[];conflict=False
        if country:
            if party['country']!=country:conflict=True
            else:evidence.append('country')
        for key in ('company_code','vat_number','eori'):
            if key not in fields:continue
            stored=party['eori'] if key=='eori' else party['details'].get(key,'')
            if not stored or normalize(stored)!=normalize(fields[key]['value']):conflict=True
            else:evidence.append(key)
        if 'address' in fields:
            addresses=[party['street'],', '.join(filter(None,(party['street'],party['city']))),
                ', '.join(filter(None,(party['street'],party['postcode'],party['city'])))]
            if normalize(fields['address']['value']) in {normalize(v) for v in addresses if v}:evidence.append('address')
            # Address changes do not identify a different legal entity. Keep
            # the stamp value as provenance; never overwrite it from the archive.
        if evidence and not conflict:verified.append((party,evidence))
    if len(verified)==1:
        party,evidence=verified[0]
        if re.fullmatch(r'[A-Z]{2}[A-Z0-9]{1,15}',party['eori'] or '') and party['eori']!='LT999999999999999':
            proposal={'version':VERSION,'client_id':client_id,'target':'GoodsShipment.Consignment.Carrier','identification_number':party['eori'],
                'party_snapshot':party,'party_sha256':digest(party),'corroboration':evidence,
                'source':source,'country_reference':reference,'registry_fingerprint':base['registry_fingerprint'],
                'observation_sha256':base['observation_sha256'],'external_eori_check_required':False}
            proposal['proposal_sha256']=digest(proposal)
            return {**base,'state':'matched','reason':'carrier_exact_registry_match','proposal':proposal}
    state='ambiguous' if len(verified)>1 else 'needs_details' if matches else 'not_found'
    if len(verified)==1:state='eori_missing_or_invalid'
    return {**base,'state':state,'reason':'carrier_'+state,
        'question_draft':{'status':'prepared_not_sent','requested_fields':['carrier_eori'],
            'carrier_name':name['value'],'carrier_address':fields.get('address',{}).get('value'),
            'source':source,'text':f"Prašome pateikti CMR nurodyto vežėjo {name['value']} EORI numerį ir patvirtinti jo rekvizitus."}}
