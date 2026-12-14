const object=v=>v&&typeof v==='object'&&!Array.isArray(v);
const positive=v=>Number.isSafeInteger(v)&&v>0;
const revision=v=>Number.isSafeInteger(v)&&v>=0;
const hash=v=>typeof v==='string'&&/^[a-f0-9]{64}$/.test(v);
const uuid=v=>typeof v==='string'&&/^[a-f0-9]{8}-[a-f0-9]{4}-[1-8][a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(v);
const fields=['name','eori','country','city','street','postcode','role'];
export const exporterPartyFields=[['name','Pavadinimas',200],['eori','EORI / identifikavimo numeris',35],['country','Šalies kodas',2],['city','Miestas',100],['street','Gatvė ir numeris',200],['postcode','Pašto kodas',35]];
export function exporterState(data,id,expected=null){
 if(!object(data)||data.contract_version!==1||data.scope!=='exporter_contract'||!positive(data.actor_id)||!positive(data.client_id)||data.party?.id!==id||!revision(data.revision)||!revision(data.party.version)||!hash(data.party_sha256)||(data.saved===null?data.contract_sha256!==null:!hash(data.contract_sha256))||typeof data.confirmed!=='boolean'||!Array.isArray(data.blockers)||!data.blockers.every(s=>typeof s==='string')||!Array.isArray(data.data_blockers)||!data.data_blockers.every(s=>typeof s==='string')||typeof data.can_edit!=='boolean')throw Error('Neatitinka eksportuotojo archyvo atsakas.');
 if(!fields.every(k=>typeof data.party[k]==='string')||typeof data.party.active!=='boolean'||data.party.client_id!==data.client_id)throw Error('Neatitinka eksportuotojo archyvo tapatybė.');
 if(expected&&(data.actor_id!==expected.actorId||data.client_id!==expected.clientId))throw Error('Pasikeitė prisijungęs darbuotojas.');
 if(data.saved!==null&&(!object(data.saved)||typeof data.saved.mt_number!=='string'||typeof data.saved.mt_date!=='string'||!(data.saved.valid_to===null||typeof data.saved.valid_to==='string')))throw Error('Neatitinka išsaugota MT sutartis.');
 if(data.archive_contract!=null&&(!object(data.archive_contract)||typeof data.archive_contract.mt_number!=='string'||typeof data.archive_contract.mt_date!=='string'||data.archive_contract.valid_to!==null))throw Error('Neatitinka organizacijos dokumentuose išsaugota sutartis.');
 if(data.confirmed&&(!data.saved||data.blockers.length||data.data_blockers.length))throw Error('Neatitinka MT patvirtinimo būsena.');
 return data;
}
export function editableExporter(state){const contract=state.saved||state.archive_contract;return {party:Object.fromEntries([...fields.map(k=>[k,state.party[k]]),['active',state.party.active]]),contract:{mt_number:contract?.mt_number||'',mt_date:contract?.mt_date||'',valid_to:contract?.valid_to||null}};}
export function exporterArchiveNeedsSave(state){return Boolean(!state?.saved&&state?.archive_contract);}
function cleanText(v,limit){if(typeof v!=='string'||v.length>limit||/[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]/u.test(v))throw Error('Patikrinkite įrašo tekstą.');return v.trim();}
export function exporterRequest(state,operation,{requestId,editor,reason,reviewed=false}){
 if(!state.can_edit||!uuid(requestId)||!['save','confirm'].includes(operation))throw Error('Eksportuotojo veiksmas neleidžiamas.');
 const common={request_id:requestId,expected_revision:state.revision,expected_party_version:state.party.version,reason:cleanText(reason,1000)};
 if(common.reason.length<3)throw Error('Įrašykite veiksmo pagrindimą.');
 if(operation==='confirm'){
  if(!state.saved||state.data_blockers.length||reviewed!==true)throw Error('Pirmiausia išsaugokite ir patikrinkite privalomus duomenis bei MT sutartį.');
  return {...common,expected_party_sha256:state.party_sha256,expected_contract_sha256:state.contract_sha256,reviewed:true};
 }
 if(!object(editor?.party)||!object(editor.contract))throw Error('Neatitinka redaktoriaus duomenys.');
 const limits={name:200,eori:35,country:2,city:100,street:200,postcode:35,role:20};
 const party=Object.fromEntries(fields.map(k=>[k,cleanText(editor.party[k],limits[k])]));
 if(!party.name||!['sender','recipient','both'].includes(party.role)||typeof editor.party.active!=='boolean')throw Error('Patikrinkite organizacijos duomenis.');
 party.active=editor.party.active;
 return {...common,party,contract:{mt_number:cleanText(editor.contract.mt_number,100),mt_date:cleanText(editor.contract.mt_date,10),valid_to:editor.contract.valid_to?cleanText(editor.contract.valid_to,10):null}};
}
const pending=new Map();
const identity=s=>`${s.actor_id}:${s.client_id}:${s.party.id}`;
export function exporterPending(state,operation,payload){return Object.freeze({identity:identity(state),partyId:state.party.id,actorId:state.actor_id,clientId:state.client_id,operation,requestId:payload.request_id,body:JSON.stringify(payload),attempted:false});}
export function exporterRemember(p){const prior=pending.get(p.identity);if(prior&&(prior.requestId!==p.requestId||prior.body!==p.body||prior.operation!==p.operation))throw Error('Kitas šios įmonės veiksmas dar neužbaigtas. Pirmiausia sutikrinkite jo rezultatą.');pending.set(p.identity,p);return p;}
export function exporterRestore(state){return pending.get(identity(state))||null;}
export function exporterHasPending(actorId,clientId){return [...pending.values()].some(p=>p.actorId===actorId&&p.clientId===clientId);}
export function exporterClear(p){if(pending.get(p.identity)?.requestId===p.requestId)pending.delete(p.identity);}
export function exporterReceipt(p,data){const r=data?.operation_receipt;return data?.scope==='exporter_contract'&&data.party?.id===p.partyId&&data.actor_id===p.actorId&&data.client_id===p.clientId&&r?.request_id===p.requestId&&r.operation===`exporter_contract_${p.operation}`&&revision(r.revision)&&hash(r.intent_sha256)&&hash(r.receipt_sha256);}
export const exporterBlockerLabels={
 mt_document_missing:'Organizacijos kortelės dokumentuose nėra MT sutarties (9L32).',mt_document_invalid:'Patikrinkite organizacijos dokumentuose įrašytą 9L32 sutartį.',mt_document_ambiguous:'Organizacijos dokumentuose yra kelios skirtingos 9L32 sutartys; operatorius turi patikslinti įrašus.',mt_document_number_missing:'Organizacijos 9L32 dokumente trūksta numerio.',mt_document_date_missing:'Organizacijos 9L32 dokumente trūksta datos; jos iš numerio nustatyti negalima.',mt_document_contract_mismatch:'Organizacijos 9L32 dokumentas nesutampa su MT patvirtinimu; sutikrinkite, išsaugokite ir patvirtinkite aktualią sutartį.',
 party_registry_country_mismatch:'Archyvo registro tipas nesutampa su šalimi; pataisykite pilną archyvo kortelę.',exporter_archive_snapshot_stale:'Blanko archyvo kortelės kopija pasenusi; pasirinkite eksportuotoją iš naujo.',exporter_archive_snapshot_mismatch:'Blanko archyvo kortelės kopija nesutampa su išsaugotu įrašu.',
 party_inactive:'Eksportuotojo archyvo įrašas neaktyvus.',party_role_not_exporter:'Archyvo įrašas neskirtas siuntėjo / eksportuotojo vaidmeniui.',missing_name:'Neužpildytas eksportuotojo pavadinimas.',missing_eori:'Neužpildytas eksportuotojo EORI.',missing_country:'Neužpildyta eksportuotojo šalis.',missing_city:'Neužpildytas eksportuotojo miestas.',missing_street:'Neužpildyta eksportuotojo gatvė ir numeris.',eori_format:'Patikrinkite EORI formatą.',party_ex_field_length:'Eksportuotojo rekvizitai netelpa į eksporto schemos laukus.',mt_not_saved:'MT sutartis dar neišsaugota.',missing_mt_number:'Neįrašytas MT sutarties numeris.',missing_mt_date:'Neįrašyta MT sutarties data.',mt_date_in_future:'MT sutarties data yra ateityje.',mt_date_range:'Patikrinkite MT sutarties galiojimo datas.',party_changed_since_save:'Eksportuotojo rekvizitai pakeisti po MT išsaugojimo.',operator_confirmation_required:'Operatorius dar nepatvirtino išsaugotų duomenų.',exporter_not_identified:'Blanko eksportuotojas nenustatytas.',exporter_name_mismatch:'Blanko eksportuotojo pavadinimas nesutampa su archyvu.',exporter_eori_mismatch:'Blanko eksportuotojo EORI nesutampa su archyvu.',exporter_country_mismatch:'Blanko eksportuotojo šalis nesutampa su archyvu.',exporter_city_mismatch:'Blanko eksportuotojo miestas nesutampa su archyvu.',exporter_street_mismatch:'Blanko eksportuotojo gatvė nesutampa su archyvu.',exporter_postcode_mismatch:'Blanko eksportuotojo pašto kodas nesutampa su archyvu.',
 exporter_missing:'Pasirinkite eksportuotoją iš archyvo.',exporter_not_in_archive:'Eksportuotojo nėra jūsų kliento archyve.',exporter_archive_ambiguous:'Archyve yra keli šį eksportuotoją atitinkantys įrašai.',exporter_inactive:'Eksportuotojo įrašas neaktyvus.',
 mt_document_validity_mismatch:'XML galiojimo pabaiga nesutampa su patvirtinta sutarties galiojimo pabaiga. Sutarties sudarymo data nėra galiojimo pabaiga; esamas įrašas nepakeistas.',mt_missing:'MT sutartis dar neišsaugota.',mt_number_missing:'Neįrašytas MT sutarties numeris.',mt_date_missing:'Neįrašyta MT sutarties data.',mt_expired:'MT sutarties galiojimas pasibaigęs.',mt_future:'MT sutarties data ateityje.',not_confirmed:'Operatorius nepatvirtino išsaugotų duomenų.',confirmation_stale:'Pakeisti duomenys; ankstesnis patvirtinimas nebeaktualus.',party_mismatch:'Blanko eksportuotojo rekvizitai nesutampa su patvirtintu archyvu.'
};
export function exporterBlockerText(code){return exporterBlockerLabels[code]||String(code).replace(/^exporter_(contract_)?/,'').replaceAll('_',' ');}
export function exporterCheck(data,expected=null){if(!object(data)||data.scope!=='exporter_archive_check'||data.changed!==false||typeof data.ready!=='boolean'||!Array.isArray(data.blockers)||!data.blockers.every(s=>typeof s==='string')||(data.ready&&data.blockers.length))throw Error('Eksportuotojo patikra nepatvirtinta.');if(expected&&(data.actor_id!==expected.actorId||data.client_id!==expected.clientId))throw Error('Pasikeitė prisijungęs darbuotojas.');return data;}
