import {editableExporter,exporterState,exporterRequest,exporterPending,exporterRemember,exporterRestore,exporterClear,exporterReceipt} from './exporterApproval.js';
const contract=v=>v?{mt_number:v.mt_number,mt_date:v.mt_date,valid_to:v.valid_to??null}:null;
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
export function quickExporterReview(state){
 const archive=state?.archive_contract,errors=[...(state?.data_blockers||[])].filter(x=>!['mt_not_saved','party_changed_since_save'].includes(x));
 if(!archive?.mt_number||!archive?.mt_date)errors.push('mt_document_invalid');
 if(state?.saved&&archive&&(state.saved.mt_number!==archive.mt_number||state.saved.mt_date!==archive.mt_date))errors.push('mt_document_contract_mismatch');
 return {allowed:!errors.length,blockers:[...new Set(errors)],contract:archive?{mt_number:archive.mt_number,mt_date:archive.mt_date,valid_to:state.saved?.valid_to??null}:null};
}
// A human clicks the explicit Confirm-and-choose button after reviewing the
// already saved organization card. Save/Confirm remain distinct audited calls.
export async function chooseReviewedExporter({state,read,post,refresh,current,uuid,pendingChanged=()=>{},stateChanged=()=>{}}){
 const owner={actorId:state.actor_id,clientId:state.client_id},id=state.party.id;
 const assertCurrent=()=>{if(!current())throw Error('Darbuotojas arba deklaracijos kontekstas pasikeitė. Pasirinkimas neatliktas.');};
 const restored=exporterRestore(state);
 if(restored&&!restored.quickReview)throw Error('Ankstesnio veiksmo baigtį reikia sutikrinti išsamioje peržiūroje.');
 const review=restored?.quickReview||{partySha:state.party_sha256,contract:quickExporterReview(state).contract};
 if(!restored&&!quickExporterReview(state).allowed)throw Error('Papildykite arba sutikrinkite organizacijos kortelę.');
 const load=async()=>{assertCurrent();const next=exporterState(await read(),id,owner);assertCurrent();return next;};
 const check=(next,revision)=>{if(next.party_sha256!==review.partySha||!same(contract(next.saved),review.contract)||next.revision!==revision)throw Error('Organizacijos duomenys pasikeitė. Peržiūrėkite juos iš naujo; pasirinkimas neatliktas.');};
 const full=async next=>{assertCurrent();const value=await refresh(next.party);assertCurrent();if(!value||value.id!==id||value.client_id!==state.client_id||value.version!==next.party.version)throw Error('Nepavyko gauti aktualios pilnos organizacijos kortelės.');return value;};
 let next=state;
 async function action(operation,exact=null){
  assertCurrent();let p=exact;
  if(!p){
   if(exporterRestore(next))throw Error('Kitas šios įmonės veiksmas dar neužbaigtas.');
   const editor=editableExporter(next);editor.contract=review.contract;
   const request=exporterRequest(next,operation,{requestId:uuid(),editor,reviewed:true,reason:'Operatorius peržiūrėjo išsaugotą organizacijos kortelę ir pasirinko „Patvirtinti ir pasirinkti“.'});
   p={...exporterPending(next,operation,request),quickReview:review};
  }
  p=exporterRemember(Object.freeze({...p,attempted:true}));pendingChanged(p);
  let acknowledged=false;
  try{
   const receipt=await post(p.operation,p.body);assertCurrent();
   if(!exporterReceipt(p,receipt))throw Error('Neatitinkantis išsaugojimo kvitas.');
   acknowledged=true;next=await load();
   try{check(next,receipt.operation_receipt.revision);}catch(e){exporterClear(p);pendingChanged(null);stateChanged(next);throw e;}
   await full(next);exporterClear(p);pendingChanged(null);stateChanged(next);
  }catch(e){
   if(!acknowledged&&e.status&&e.status<500&&e.status!==408){exporterClear(p);pendingChanged(null);}
   throw e;
  }
 }
 assertCurrent();
 if(restored)await action(restored.operation,restored);
 else if(state.confirmed){next=await load();check(next,state.revision);if(!next.confirmed)throw Error('Patvirtinimas nebeaktualus. Peržiūrėkite duomenis iš naujo.');return full(next);}
 if(!next.saved||next.data_blockers.includes('party_changed_since_save'))await action('save');
 if(next.data_blockers.length)throw Error('Neužbaigti privalomi organizacijos duomenys.');
 if(!next.confirmed)await action('confirm');
 if(!next.confirmed)throw Error('Eksportuotojo patvirtinimas negautas.');
 assertCurrent();return full(next);
}
