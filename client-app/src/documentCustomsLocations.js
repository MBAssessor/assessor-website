export const locationTargets = {
  goods_location: 'Prekių buvimo / pateikimo vieta',
  presentation_office: 'Pateikimo muitinės įstaiga',
  export_office: 'Eksporto muitinės įstaiga',
  exit_office: 'Išvežimo muitinės įstaiga',
};
export const locationLeafLabels = {
  type_of_location: 'Vietos tipo kodas', qualifier_of_identification: 'Vietos identifikavimo būdo kodas',
  authorisation_number: 'Leidimo numeris', additional_identifier: 'Papildomas vietos identifikatorius',
  un_locode: 'UN/LOCODE', customs_office: 'Vietą prižiūrinčios muitinės įstaigos kodas',
  country: 'Vietos šalies kodas', city: 'Miestas / vietovė', street_and_number: 'Gatvė ir numeris', postcode: 'Pašto kodas',
};
export const locationLeafLimits={type_of_location:1,qualifier_of_identification:1,authorisation_number:35,additional_identifier:8,un_locode:17,customs_office:8,country:2,city:35,street_and_number:70,postcode:17};
const clone = value => JSON.parse(JSON.stringify(value));
const hash = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
const uuid = value => typeof value === 'string' && /^[a-f0-9]{8}-[a-f0-9]{4}-[1-8][a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(value);
const positive = value => Number.isSafeInteger(value) && value > 0;
const revision = value => Number.isSafeInteger(value) && value >= 0;
const safe = value => typeof value === 'string' && !/[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]/u.test(value);
const text = (value, limit) => safe(value) && value === value.trim() && value.length <= limit;
const office = value => typeof value === 'string' && /^[A-Z]{2}[A-Z0-9]{6}$/.test(value);
const object = value => value && typeof value === 'object' && !Array.isArray(value);
const canonical = value => value && typeof value==='object' && !Array.isArray(value)
  ? Object.fromEntries(Object.keys(value).sort().map(key=>[key,canonical(value[key])]))
  : Array.isArray(value)?value.map(canonical):value;
const equal = (a,b) => JSON.stringify(canonical(a)) === JSON.stringify(canonical(b));
const calendarDate = value => typeof value==='string' && /^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(value)
  &&value.slice(0,4)!=='0000'&&Number.isFinite(Date.parse(value+'T00:00:00Z'))&&new Date(value+'T00:00:00Z').toISOString().slice(0,10)===value;
const pendingRequests = new Map(); // Memory only: no auth or document data in localStorage.
const scopeKey = state => `${state.actor_id}:${state.client_id}:${state.draft_id}`;

export function locationContext(value) {
  if (!object(value) || !['reply_id','carrier','transport_mode','direction'].every(k=>Object.hasOwn(value,k))
      || !(value.reply_id === null || positive(value.reply_id)) || !text(value.carrier,100)
      || !text(value.transport_mode,32) || value.direction !== 'EX') throw new Error('Patikrinkite laišką, vežėją, transporto rūšį ir eksporto kryptį.');
  return {reply_id:value.reply_id,carrier:value.carrier,transport_mode:value.transport_mode,direction:'EX'};
}
export function locationsQuery(context) {
  const v=locationContext(context),q=new URLSearchParams({carrier:v.carrier,transport_mode:v.transport_mode,direction:v.direction});
  if(v.reply_id!==null)q.set('reply_id',String(v.reply_id));
  return `?${q}`;
}
export function locationValue(target,value) {
  if(!Object.hasOwn(locationTargets,target))throw new Error('Neatpažintas vietos laukas.');
  if(target!=='goods_location') {
    if(!office(value))throw new Error('Muitinės įstaigos kodas turi turėti 8 didžiuosius ASCII simbolius.');
    return value;
  }
  if(!object(value)||Object.keys(value).some(k=>!Object.hasOwn(locationLeafLabels,k)))throw new Error('Neatitinkanti prekių vietos struktūra.');
  const clean={};
  for(const [k,v]of Object.entries(value)){if(v===''||v===null)continue;if(!text(v,locationLeafLimits[k]))throw new Error('Patikrinkite vietos reikšmes ir tarpus.');clean[k]=v;}
  if(!/^[A-Z]$/.test(clean.type_of_location||'')||!/^[A-Z]$/.test(clean.qualifier_of_identification||''))throw new Error('Įrašykite patikrintus vietos tipo ir identifikavimo būdo kodus.');
  if(clean.customs_office&&!office(clean.customs_office))throw new Error('Patikrinkite vietą prižiūrinčios muitinės įstaigos kodą.');
  if(clean.country&&!/^[A-Z]{2}$/.test(clean.country))throw new Error('Vietos šalies kodas turi būti dviejų didžiųjų raidžių.');
  if(!['authorisation_number','un_locode','customs_office','street_and_number'].some(k=>!!clean[k]))throw new Error('Reikia vietos identifikatoriaus, leidimo arba patikrinto adreso.');
  return clean;
}
export function locationsState(value,draftId,{mutation=false}={}) {
  if(!object(value)||value.contract_version!==1||value.scope!=='document_customs_locations'||value.draft_id!==draftId
      ||!positive(value.actor_id)||!positive(value.client_id)||!revision(value.revision)||!revision(value.settings_revision)
      ||!hash(value.source_fingerprint)||typeof value.source_current!=='boolean'||(!mutation&&value.changed!==false)||value.ready_for_submission!==false
      ||typeof value.can_manage_defaults!=='boolean'||!object(value.selected)||!Array.isArray(value.candidates)||value.candidates.length>400
      ||!Array.isArray(value.questions)||value.questions.length>4||!Array.isArray(value.defaults)||value.defaults.length>20
      ||!Array.isArray(value.reply_candidates)||value.reply_candidates.length>50||!Array.isArray(value.history))throw new Error('Vietų atsakymo saugiai perskaityti nepavyko.');
  locationContext(value.context);
  const ids=new Set();
  for(const c of value.candidates){if(!hash(c.candidate_id)||ids.has(c.candidate_id)||!Object.hasOwn(locationTargets,c.target)||!object(c.source))throw new Error('Neatitinkantis vietos pasiūlymas.');ids.add(c.candidate_id);}
  for(const q of value.questions)if(!Object.hasOwn(locationTargets,q.target)||typeof q.text!=='string'||q.text.length>2000)throw new Error('Neatitinkantis klausimo projektas.');
  for(const reply of value.reply_candidates)if(!positive(reply.id)||(reply.subject!==null&&typeof reply.subject!=='string'))throw new Error('Neatitinkantis laiškų sąrašas.');
  return clone(value);
}
export function locationsEditors(state) {
  return Object.keys(locationTargets).map(target=>({target,enabled:false,value:clone(state?.selected?.[target]?.value??(target==='goods_location'?{}:'')),source:'manual',reason:'',replace:false}));
}
export function locationsApplyRequest({state,draftId,context,editors,reviewed,requestId}) {
  locationsState(state,draftId);const ctx=locationContext(context);
  if(!equal(ctx,state.context))throw new Error('Atrankos sąlygos pasikeitė. Atnaujinkite vietų peržiūrą.');
  if(!uuid(requestId)||reviewed!==true||!Array.isArray(editors))throw new Error('Patvirtinkite pasirinktų vietų peržiūrą.');
  const enabled=editors.filter(row=>row.enabled),targets=new Set();
  if(!enabled.length||enabled.length>4)throw new Error('Pasirinkite bent vieną patikrintą vietą ar muitinės įstaigą.');
  if(!state.source_current&&Object.keys(state.selected).some(target=>!enabled.some(row=>row.target===target)))throw new Error('Šaltiniai ar nustatymai pasikeitė. Iš naujo pasirinkite ir pagrįskite visus anksčiau išsaugotus vietų laukus.');
  const choices=enabled.map(row=>{
    if(targets.has(row.target))throw new Error('Laukas pasirinktas daugiau nei kartą.');targets.add(row.target);
    if(!text(row.reason,1000)||row.reason.length<3)throw new Error('Kiekvienam laukui įrašykite 3–1000 ženklų pagrindimą.');
    let value,source;
    if(row.source==='manual'){
      value=locationValue(row.target,row.value);source={kind:'manual'};
      if(row.basisCandidateId){if(!state.candidates.some(c=>c.candidate_id===row.basisCandidateId&&c.target===row.target))throw new Error('Rankinio papildymo šaltinis pasikeitė.');source.candidate_id=row.basisCandidateId;}
    }
    else{const candidate=state.candidates.find(c=>c.candidate_id===row.source&&c.target===row.target);if(!candidate)throw new Error('Pasiūlymo šaltinis pasikeitė.');value=locationValue(row.target,candidate.value);source={kind:'candidate',candidate_id:candidate.candidate_id};}
    const existing=state.selected[row.target]?.value;
    if(existing!==undefined&&!equal(existing,value)&&row.replace!==true)throw new Error('Skirtingai jau išsaugotai reikšmei reikia aiškaus pakeitimo patvirtinimo.');
    return {target:row.target,value,source,reason:row.reason,replace:row.replace===true};
  });
  return {request_id:requestId,expected_revision:state.revision,expected_source_fingerprint:state.source_fingerprint,expected_settings_revision:state.settings_revision,context:ctx,choices,reviewed:true};
}
export function locationDefaultsRequest({state,rules,reason,reviewed,requestId}) {
  if(!state?.can_manage_defaults||!uuid(requestId)||reviewed!==true||!text(reason,1000)||reason.length<3||!Array.isArray(rules)||rules.length>20)throw new Error('Sutartinių nustatymų įrašymui reikia administratoriaus, peržiūros ir pagrindimo.');
  const ids=new Set();
  const cleaned=rules.map(rule=>{
    if(!uuid(rule.rule_id)||ids.has(rule.rule_id)||!text(rule.label,100)||!rule.label||!text(rule.contract_reference,300)||!rule.contract_reference)throw new Error('Įrašykite unikalų nustatymą, jo pavadinimą ir sutarties nuorodą.');ids.add(rule.rule_id);
    if(typeof rule.enabled!=='boolean'||!text(rule.carrier,100)||!text(rule.transport_mode,32)||rule.direction!=='EX'||(rule.enabled&&(!rule.carrier||!rule.transport_mode)))throw new Error('Aktyviam nustatymui būtinas konkretus vežėjas ir transporto rūšis.');
    if(!calendarDate(rule.valid_from)||!calendarDate(rule.valid_to)||rule.valid_from>rule.valid_to)throw new Error('Patikrinkite sutartinio nustatymo galiojimo datas.');
    if(!object(rule.values)||!Object.keys(rule.values).length||Object.keys(rule.values).length>4)throw new Error('Sutartiniam nustatymui nurodykite patikrintus vietų laukus.');
    return {...clone(rule),values:Object.fromEntries(Object.entries(rule.values).map(([k,v])=>[k,locationValue(k,v)]))};
  });
  return {request_id:requestId,expected_revision:state.settings_revision,rules:cleaned,reason,reviewed:true};
}
export function locationsPending(state,operation,payload) {
  if(!['locations_apply','locations_defaults'].includes(operation)||!uuid(payload.request_id))throw new Error('Neatitinkantis vietų veiksmas.');
  const pending=Object.freeze({scope:scopeKey(state),draftId:state.draft_id,actorId:state.actor_id,clientId:state.client_id,operation,requestId:payload.request_id,expectedRevision:payload.expected_revision,body:JSON.stringify(payload),attempted:false,uncertain:false,acknowledged:false});
  pendingRequests.set(pending.scope,pending);return pending;
}
export function locationsRemember(pending){if(pending)pendingRequests.set(pending.scope,pending);return pending;}
export function locationsRestore(state){return pendingRequests.get(scopeKey(state))||null;}
export function locationsClear(pending){if(pendingRequests.get(pending.scope)?.requestId===pending.requestId)pendingRequests.delete(pending.scope);}
export function locationsFailure(pending,error,acknowledged=false) {
  if(!pending)return null;
  if(!pending.uncertain&&!pending.acknowledged&&!acknowledged&&[400,403,409,422].includes(error?.status)){
    locationsClear(pending);return null;
  }
  return locationsRemember(Object.freeze({...pending,uncertain:true,acknowledged:pending.acknowledged||acknowledged}));
}
export function locationsReceipt(pending,response) {
  const r=response?.operation_receipt;
  return !!r&&r.request_id===pending.requestId&&r.operation===pending.operation&&r.actor_id===pending.actorId
    &&r.revision===pending.expectedRevision+1&&hash(r.receipt_sha256)&&hash(r.intent_sha256)
    &&response.actor_id===pending.actorId&&response.client_id===pending.clientId;
}
