import {EX_PROFILE} from './exPaperData.js';
import {commitSupplementDraft} from './supplementLayout.js';
import {paperField} from './paperBlankModel.js';
import {exRepresentation} from './exRepresentation.js';
import {partyEditValues} from './partyApplication.js';
import {partyReferenceChoiceEnabled} from './partyCardChoices.js';

export function deferredRows(tree){
 return structuredClone(tree.paper_data?.deferred_payment_details||[]);
}
export function applyDeferredRows(spec,tree,rows){
 if(spec.id!==EX_PROFILE||!Array.isArray(rows)||rows.length>1000)throw new Error('Netinkamas EX 48 laukelio sąrašas.');
 const used=new Set(),copy=rows.map(row=>({...row}));
 for(const row of copy){
  for(const [key,limit] of [['document_number',35],['guarantee_type',3],['access_code',100],['amount',24]])if(typeof row[key]!=='string'||row[key].length>limit)throw new Error('Netinkami 48 laukelio duomenys.');
  if(!row.document_number.trim())throw new Error('Įrašykite atidėjimo dokumento numerį arba pašalinkite tuščią eilutę.');
  if(row.amount&&!/^\d{1,16}([.,]\d{1,2})?$/.test(row.amount))throw new Error('Garantijos sumą įrašykite teigiamu skaičiumi, iki 2 skaitmenų po kablelio.');
  if(row.sequence){if(!/^[1-9]\d{0,4}$/.test(row.sequence)||used.has(row.sequence))throw new Error('Pasikartojantis arba netinkamas eilės numeris.');used.add(row.sequence);}
 }
 for(const row of copy)if(!row.sequence){let n=1;while(used.has(String(n)))n++;row.sequence=String(n);used.add(row.sequence);}
 // iMDAS R967LT forbids DeferredPayments in Lithuanian EX messages.
 // Native Avilda's editable paper box is independent of XML eligibility.
 return {...tree,paper_data:{...(tree.paper_data||{version:1,profile:EX_PROFILE}),deferred_payment_details:copy}};
}
export function setDeferredDocument(spec,tree,document_number){
 const rows=deferredRows(tree),previous=rows[0];
 if(previous?.document_number===document_number)return tree;
 if(!document_number)return previous?applyDeferredRows(spec,tree,rows.slice(1)):tree;
 const changed={sequence:previous?.sequence||'',document_number,guarantee_type:'',access_code:'',amount:''};
 return applyDeferredRows(spec,tree,[changed,...rows.slice(1)]);
}
export function applyDeferredInline(spec,tree,values){
 const rows=deferredRows(tree),first=rows[0];
 const keys=['document_number','access_code','amount'];
 if(keys.some(k=>typeof values[k]!=='string'))throw new Error('Netinkami 48 laukelio duomenys.');
 if(keys.every(k=>values[k]===(first?.[k]||'')))return tree;
 if(!first&&keys.every(k=>values[k]===''))return tree;
 return applyDeferredRows(spec,tree,[{sequence:'',guarantee_type:'',...first,...Object.fromEntries(keys.map(k=>[k,values[k]]))},...rows.slice(1)]);
}
export function commitDeferredInline(opened,current,values){
 if(current.readOnly)throw new Error('Šį blanką galima tik peržiūrėti.');
 if(['recordId','clientId','userId'].some(k=>opened[k]!==current[k])||opened.spec.id!==current.spec.id)throw new Error('Pasikeitė blanko aplinka. Atverkite 48 laukelį iš naujo.');
 return commitSupplementDraft(opened.tree,current.tree,applyDeferredInline(opened.spec,opened.tree,values));
}

export function deferredRegistrySource(spec,tree){
 if(spec.id!==EX_PROFILE)throw new Error('Netinkamas EX blankas.');
 const path=exRepresentation(spec,tree).field14Path,{schema,node}=paperField(spec,tree,path),snapshot=node?.registry_snapshot;
 if(!snapshot)return {name:'',guarantees:[]};
 const party=partyEditValues(schema,node);
 if(party.eori!==(snapshot.eori||'')||(!party.eori&&(party.name!==(snapshot.name||'')||(party.details.name2||'')!==(snapshot.details?.name2||''))))throw new Error('14 laukelio subjektas pasikeitė. Pasirinkite jo registro įrašą iš naujo.');
 return {name:snapshot.name||snapshot.eori||'',guarantees:structuredClone(snapshot.details?.guarantees||[])};
}
export function deferredRegistryRow(guarantee,data,day){
 if(!guarantee||typeof guarantee.number!=='string'||!guarantee.number.trim()||guarantee.number.length>35||typeof guarantee.code!=='string'||typeof (guarantee.access_code??'')!=='string'||(guarantee.access_code??'').length>100)throw new Error('Garantijos rekvizitai neatitinka 48 laukelio formato.');
 if(!data?.items?.some(r=>r.code===guarantee.code&&partyReferenceChoiceEnabled('guarantee',r,day,data.list?.id)))throw new Error('Garantijos rūšies nėra galiojančiame 47LT žinyne.');
 return {sequence:'',guarantee_type:guarantee.code,document_number:guarantee.number,access_code:guarantee.access_code??'',amount:''};
}
export function commitDeferredList(opened,current,rows){
 if(current.readOnly)throw new Error('Šį blanką galima tik peržiūrėti.');
 if(['recordId','clientId','userId'].some(k=>opened[k]!==current[k])||opened.spec.id!==current.spec.id)throw new Error('Pasikeitė blanko aplinka. Atverkite 48 laukelį iš naujo.');
 return commitSupplementDraft(opened.tree,current.tree,applyDeferredRows(opened.spec,opened.tree,rows));
}
