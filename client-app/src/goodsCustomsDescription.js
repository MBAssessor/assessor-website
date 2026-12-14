const hashPattern=/^[a-f0-9]{64}$/;
const uuidPattern=/^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const statuses=new Set(['not_generated','pending','needs_review','confirmed','stale','failed','deferred']);
const integer=value=>Number.isSafeInteger(value)&&value>=0;
export function customsDescriptionText(value,maxLength=280){
  if(typeof value!=='string')throw new Error('Įrašykite aprašymą deklaracijai.');
  const normalized=value.normalize('NFC'),length=Array.from(normalized).length;
  if(!length||normalized!==normalized.trim()||length>maxLength||/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f\ufffe\uffff]/.test(normalized)||Array.from(normalized).some(char=>{const code=char.codePointAt(0);return code>=0xd800&&code<=0xdfff;}))throw new Error(`Aprašymas turi būti netuščias, be tarpų kraštuose ir iki ${maxLength} ženklų.`);
  const extra=new Set('ĄąČčĘęĖėĮįŠšŲųŪūŽž„”€—');
  const invalid=[...new Set(Array.from(normalized).filter(c=>!(c>=' '&&c<='~')&&!extra.has(c)))];
  if(invalid.length)throw new Error('Muitinės tekste neleidžiami simboliai: '+invalid.map(c=>JSON.stringify(c)).join(', ')+'. Daugybai naudokite x; paprastos kabutės ir % leidžiami.');
  if([...normalized.matchAll(/(.)\1{7,}/gu)].some(m=>!/[0-9]/.test(m[1])))throw new Error('Tas pats simbolis, išskyrus skaitmenį, negali kartotis daugiau kaip 7 kartus iš eilės.');
  return normalized;
}
export const customsDescriptionLength=value=>Array.from(String(value??'').normalize('NFC')).length;
export function customsDescriptionState(value,draftId){
  if(!value||value.contract_version!==1||value.draft_id!==draftId||!integer(value.revision)||!integer(value.registry_revision)||!integer(value.goods_revision)||value.max_length!==280||typeof value.enabled!=='boolean'||typeof value.source_current!=='boolean'||!Array.isArray(value.targets)||value.targets.length>400)throw new Error('Aprašymų atsakymas neatitinka bylos kontrakto.');
  for(const key of ['worker_enabled','worker_ready'])if(value[key]!==undefined&&typeof value[key]!=='boolean')throw new Error('Neatitinkanti DI vykdytojo būsena.');
  const ids=new Set();
  for(const target of value.targets){
    if(!target||typeof target.target_id!=='string'||!target.target_id||target.target_id.length>200||ids.has(target.target_id)||!['line','group'].includes(target.target_kind)||!Array.isArray(target.line_ids)||!target.line_ids.length||target.line_ids.length>200||target.line_ids.some(id=>typeof id!=='string'||!id)||new Set(target.line_ids).size!==target.line_ids.length||!hashPattern.test(target.context_sha256||'')||typeof target.original_description!=='string'||!statuses.has(target.status))throw new Error('Neatitinkantis prekės aprašymo tikslas.');
    if(target.partial_preview_only!==undefined&&typeof target.partial_preview_only!=='boolean')throw new Error('Neatitinkanti dalinio aprašymo būsena.');
    if(target.operator_fact_review!=null){const fact=target.operator_fact_review;if(!['parts','whole'].includes(fact.wing_form)||typeof fact.current!=='boolean'||!hashPattern.test(fact.receipt_sha256||'')||!Number.isSafeInteger(fact.actor_id)||fact.actor_id<1||typeof fact.source_reference!=='string'||typeof fact.note!=='string'||(Object.hasOwn(fact,'qualifier_disposition')&&fact.qualifier_disposition!=='omit_supplier_label'))throw new Error('Neatitinkanti operatoriaus patikslinimo kilmė.');}
    if(target.generation_pending!==undefined&&typeof target.generation_pending!=='boolean')throw new Error('Neatitinkanti DI rengimo būsena.');
    if(target.deferral!=null){
      const deferred=target.deferral;
      if(typeof deferred!=='object'||!['local_runtime_busy','description_role_unavailable'].includes(deferred.reason)||!Number.isInteger(deferred.attempt)||deferred.attempt<1||deferred.attempt>3||typeof deferred.retry_exhausted!=='boolean'||typeof deferred.retry_at!=='string'||!/^\d{4}-\d{2}-\d{2}T.*(?:Z|[+-]\d{2}:\d{2})$/.test(deferred.retry_at)||!Number.isFinite(Date.parse(deferred.retry_at)))throw new Error('Neatitinkanti DI atidėjimo būsena.');
    }
    if(target.status==='deferred'&&!target.deferral)throw new Error('DI atidėjimas neturi vykdymo būsenos.');
    ids.add(target.target_id);
    if(target.target_kind==='line'&&target.line_ids.length!==1)throw new Error('Prekės aprašymas nepriskirtas vienai eilutei.');
    if(target.proposal!=null&&(typeof target.proposal!=='object'||typeof target.proposal.description_lt!=='string'||!Array.isArray(target.proposal.uncertainties)||target.proposal.uncertainties.some(value=>typeof value!=='string')))throw new Error('Neatitinkantis DI pasiūlymas.');
    if(target.approved!=null&&(typeof target.approved!=='object'||typeof target.approved.description_lt!=='string'))throw new Error('Neatitinkantis žmogaus aprašymas.');
    if(target.status==='confirmed'&&!target.approved)throw new Error('Patvirtinimo būsena neturi išsaugoto aprašymo.');
  }
  return value;
}
export function customsDescriptionTarget(state,{lineId,lineIds}){
  const expected=lineId?[lineId]:lineIds;
  if(!Array.isArray(expected)||!expected.length)return null;
  const kind=lineId?'line':'group',wanted=[...expected].sort();
  const found=(state?.targets||[]).filter(target=>target.target_kind===kind&&target.line_ids.length===wanted.length&&[...target.line_ids].sort().every((id,index)=>id===wanted[index]));
  return found.length===1?found[0]:null;
}
export function customsDescriptionRequest({state,target,action,description,reviewed,requestId}){
  customsDescriptionState(state,state?.draft_id);
  if(!state||!target||!state.targets.some(row=>row.target_id===target.target_id&&row.context_sha256===target.context_sha256)||!['generate','confirm','clarify'].includes(action)||!uuidPattern.test(requestId||''))throw new Error('Pirmiausia atnaujinkite išsaugotos prekės aprašymo kontekstą.');
  if(action==='generate'&&(state.worker_ready!==true||state.worker_enabled===false))throw new Error('DI vykdytojo parengtis nepatvirtinta. Aprašymą galite patvirtinti rankiniu būdu.');
  const payload={request_id:requestId,target_id:target.target_id,context_sha256:target.context_sha256,expected_revision:state.revision,expected_registry_revision:state.registry_revision,expected_goods_revision:state.goods_revision};
  if(action==='clarify'){
    if(target.target_kind!=='line'||reviewed!==true||!description||!['parts','whole'].includes(description.wing_form))throw new Error('Pasirinkite prekės formą ir patvirtinkite operatoriaus patikslinimą.');
    for(const key of ['note','source_reference'])if(typeof description[key]!=='string'||description[key].trim()!==description[key]||description[key].length<8||description[key].length>500||/[\u0000-\u001f\u007f-\u009f]/.test(description[key]))throw new Error('Įrašykite patikslinimo pagrindą ir jo šaltinį (8–500 ženklų).');
    Object.assign(payload,{wing_form:description.wing_form,note:description.note,source_reference:description.source_reference,reviewed:true});
    if(Object.hasOwn(description,'qualifier_disposition')){if(description.qualifier_disposition!=='omit_supplier_label')throw new Error('Tiekėjo žymos netraukimas turi būti aiškiai pasirinktas.');payload.qualifier_disposition=description.qualifier_disposition;}
  }
  if(action==='confirm'){
    if(target.partial_preview_only)throw new Error('Neišaiškinta originalo žyma liko TODO; dalinio aprašymo dar negalima patvirtinti.');
    if(reviewed!==true)throw new Error('Peržiūrėkite originalą ir aiškiai patvirtinkite tekstą.');
    payload.description_lt=customsDescriptionText(description,state.max_length);payload.reviewed=true;
  }
  return Object.freeze({action,targetId:target.target_id,requestId,contextSha:target.context_sha256,body:JSON.stringify(payload),attempted:false,uncertain:false});
}
export function customsDescriptionReceipt(request,response){
  const receipt=response?.operation_receipt;
  return !!request&&receipt?.request_id===request.requestId&&integer(receipt.revision)&&receipt.revision>0&&hashPattern.test(receipt.receipt_sha256||'');
}
export function customsDescriptionFailure(request,error,acknowledged=false){
  if(!request)return null;
  const known=Number.isInteger(error?.status)&&error.status>=400&&error.status<500&&error.status!==408;
  if(!request.uncertain&&!acknowledged&&known)return null;
  return Object.freeze({...request,attempted:true,uncertain:true});
}
export function customsDescriptionGeneration(state,target){
  const exhausted=target?.deferral?.retry_exhausted===true;
  const waiting=!exhausted&&(target?.generation_pending===true||target?.status==='pending'||target?.status==='deferred');
  if(state?.worker_enabled===false)return {waiting,canGenerate:false,label:'DI vykdymas šiuo metu išjungtas',detail:'Aprašymą galite parengti ir patvirtinti rankiniu būdu.'};
  if(state?.worker_ready===false||(state?.worker_ready!==true&&target?.deferral?.reason==='description_role_unavailable'))return {waiting,canGenerate:false,label:'DI-B dar nesukonfigūruotas',detail:'DI pasiūlymui reikia atskiro aprašymų vykdytojo. Aprašymą galite parengti ir patvirtinti rankiniu būdu.'};
  if(state?.worker_ready!==true)return {waiting,canGenerate:false,label:'DI vykdytojo būsena nepatvirtinta',detail:'Atnaujinkite aprašymų būseną. Aprašymą galite parengti ir patvirtinti rankiniu būdu.'};
  if(exhausted)return {waiting:false,canGenerate:true,label:'DI rengimas atidėtas — reikia pakartoti',detail:`Automatinis kartojimas sustabdytas. Atlikta bandymų: ${target.deferral.attempt}. Galite rengimą pakartoti rankiniu būdu arba aprašymą patvirtinti patys.`};
  if(waiting)return {waiting:true,canGenerate:false,label:'Laukia DI vykdytojo',detail:target?.deferral?.reason==='local_runtime_busy'?'DI vykdytojas užimtas. Darbas paliktas eilėje ir bus pakartotas automatiškai.':'Aprašymo darbas užregistruotas eilėje. Pasiūlymas bus parodytas peržiūrai.'};
  return {waiting:false,canGenerate:true,label:'',detail:''};
}
export const customsDescriptionLabels={not_generated:'Neparengta',pending:'Rengiama',needs_review:'Reikia peržiūros',confirmed:'Patvirtinta',stale:'Šaltiniai pasikeitė',failed:'Nepavyko — reikia peržiūros',deferred:'Laukia DI vykdytojo'};
