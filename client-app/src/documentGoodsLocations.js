import {locationValue} from './documentCustomsLocations.js';

const clone=value=>JSON.parse(JSON.stringify(value));
const object=value=>value!==null&&typeof value==='object'&&!Array.isArray(value);
const positive=value=>Number.isSafeInteger(value)&&value>0;
const revision=value=>Number.isSafeInteger(value)&&value>=0;
const hash=value=>typeof value==='string'&&/^[a-f0-9]{64}$/.test(value);
const uuid=value=>typeof value==='string'&&/^[a-f0-9]{8}-[a-f0-9]{4}-[1-8][a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(value);
const text=(value,max)=>typeof value==='string'&&value===value.trim()&&value.length<=max&&!/[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]/u.test(value);
const pendingRequests=new Map();
const canonical=value=>Array.isArray(value)?value.map(canonical):object(value)?Object.fromEntries(Object.keys(value).sort().map(key=>[key,canonical(value[key])])):value;
const scope=state=>`${state.actor_id}:${state.client_id}:${state.draft_id}:goods_locations_save`;
export const goodsLocationLimits={code:100,name:200,address:500,authorisation:100,number:100,sender_authorisation:100};
export const goodsLocationLabels={code:'Kodas',name:'Pavadinimas',address:'Adresas',authorisation:'Autorizacija',number:'Numeris',sender_authorisation:'Siuntėjo autorizacija'};

export function newGoodsLocationEntry(entryId){
  if(!uuid(entryId))throw new Error('Neatitinkanti naujos vietos tapatybė.');
  return {entry_id:entryId,code:'',name:'',address:'',authorisation:'',number:'',sender_authorisation:'',active:true,goods_value:null,mapping_evidence:''};
}
export function goodsLocationsState(value,draftId,{mutation=false}={}){
  if(!object(value)||value.contract_version!==1||value.scope!=='goods_location_register'||value.draft_id!==draftId
      ||!positive(value.actor_id)||!positive(value.client_id)||!revision(value.revision)||value.ready_for_submission!==false
      ||(!mutation&&value.changed!==false)||!Array.isArray(value.entries)||value.entries.length>200||!Array.isArray(value.history))throw new Error('Prekių vietų registro atsakymas neatitinka laukiamo formato.');
  const ids=new Set(),codes=new Set();
  for(const entry of value.entries){
    if(!object(entry)||!uuid(entry.entry_id)||ids.has(entry.entry_id)||!['TODO','reviewed'].includes(entry.mapping_status)||typeof entry.active!=='boolean')throw new Error('Neatitinkantis vietos registro įrašas.');
    ids.add(entry.entry_id);
    for(const [key,max]of Object.entries(goodsLocationLimits))if(!text(entry[key],max))throw new Error('Neatitinkantis vietos tekstas.');
    if(!entry.code||!entry.name||codes.has(entry.code))throw new Error('Registro kodai turi būti unikalūs.');codes.add(entry.code);
    if(!text(entry.mapping_evidence,1000))throw new Error('Neatitinkantis vietos susiejimo pagrindimas.');
    if(entry.goods_value!==null){locationValue('goods_location',entry.goods_value);if(entry.mapping_status!=='reviewed'||entry.mapping_evidence.length<3)throw new Error('Vietos susiejimas nepatvirtintas.');}
    else if(entry.mapping_status!=='TODO')throw new Error('Neatitinkanti vietos susiejimo būsena.');
  }
  return clone(value);
}
export function editableGoodsLocation(entry){
  return Object.fromEntries(['entry_id',...Object.keys(goodsLocationLabels),'active','goods_value','mapping_evidence'].map(key=>[key,clone(entry[key])]));
}
export function goodsLocationSaveRequest({state,draftId,entry,reason,reviewed,requestId}){
  goodsLocationsState(state,draftId);
  if(!uuid(requestId)||reviewed!==true||!text(reason,1000)||reason.length<3||!object(entry)||!uuid(entry.entry_id)||typeof entry.active!=='boolean')throw new Error('Peržiūrėkite vietos įrašą ir įrašykite 3–1000 ženklų pagrindimą.');
  const clean={entry_id:entry.entry_id};
  for(const [key,max]of Object.entries(goodsLocationLimits)){if(!text(entry[key],max))throw new Error(`Patikrinkite lauką „${goodsLocationLabels[key]}“ ir tarpus.`);clean[key]=entry[key];}
  if(!clean.code||!clean.name)throw new Error('Vietos kodas ir pavadinimas privalomi.');
  if(state.entries.some(row=>row.entry_id!==entry.entry_id&&row.code===entry.code))throw new Error('Toks vietos kodas jau yra registre. Redaguokite esamą įrašą.');
  if(!text(entry.mapping_evidence,1000))throw new Error('Patikrinkite susiejimo pagrindimą.');
  const value=entry.goods_value===null?null:locationValue('goods_location',entry.goods_value);
  if(value!==null&&entry.mapping_evidence.length<3)throw new Error('Patvirtintam susiejimui reikia originalaus XML arba kito patikrinto šaltinio pagrindimo.');
  return {request_id:requestId,expected_revision:state.revision,entry:{...clean,active:entry.active,goods_value:value,mapping_evidence:entry.mapping_evidence},reason,reviewed:true};
}
export function goodsLocationPending(state,payload){
  const pending=Object.freeze({scope:scope(state),draftId:state.draft_id,actorId:state.actor_id,clientId:state.client_id,operation:'goods_locations_save',requestId:payload.request_id,expectedRevision:payload.expected_revision,body:JSON.stringify(payload),attempted:false,uncertain:false,acknowledged:false});pendingRequests.set(pending.scope,pending);return pending;
}
export function goodsLocationRemember(pending){if(pending)pendingRequests.set(pending.scope,pending);return pending;}
export function goodsLocationRestore(state){return pendingRequests.get(scope(state))||null;}
export function goodsLocationClear(pending){if(pendingRequests.get(pending.scope)?.requestId===pending.requestId)pendingRequests.delete(pending.scope);}
export function goodsLocationFailure(pending,error,acknowledged=false){
  if(!pending)return null;
  if(!pending.uncertain&&!pending.acknowledged&&!acknowledged&&[400,403,409,422].includes(error?.status)){goodsLocationClear(pending);return null;}
  return goodsLocationRemember(Object.freeze({...pending,uncertain:true,acknowledged:pending.acknowledged||acknowledged}));
}
export function goodsLocationReceipt(pending,response){const receipt=response?.operation_receipt;return !!receipt&&receipt.request_id===pending.requestId&&receipt.operation==='goods_locations_save'&&receipt.actor_id===pending.actorId&&receipt.revision===pending.expectedRevision+1&&hash(receipt.receipt_sha256)&&hash(receipt.intent_sha256)&&response.actor_id===pending.actorId&&response.client_id===pending.clientId;}
export function goodsLocationCandidate(state,entry){
  if(!entry?.active||entry.mapping_status!=='reviewed'||entry.goods_value===null)throw new Error('Vieta neaktyvi arba jos susiejimas su 30 elementu dar TODO.');
  const candidate=state?.candidates?.find(row=>row.target==='goods_location'&&row.source?.kind==='goods_location_register'&&row.source.entry_id===entry.entry_id);
  if(!candidate||!revision(state.goods_location_register_revision)||entry.registry_revision!==state.goods_location_register_revision||candidate.source.registry_revision!==state.goods_location_register_revision||['code','name','address'].some(key=>candidate.source[key]!==entry[key])||JSON.stringify(canonical(candidate.value))!==JSON.stringify(canonical(entry.goods_value)))throw new Error('Vietos registro susiejimas arba įrašo duomenys pasikeitė. Atnaujinkite registrą ir iš naujo pasirinkite vietą.');
  return clone(candidate);
}
