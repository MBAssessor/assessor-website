import React,{useEffect,useState} from 'react';
import {apiGet} from './api';
import FieldDialog from './FieldDialog';
import {samePartyIdentity,partyDisplayRole,matchingDisplayCard,declarationPartyDisplay,overlayPartyDisplay} from './exBlankDisplay.js';
import {paperField} from './paperBlankModel.js';

// Read-only current-tenant lookup. Its result is never applied to a declaration.
export function usePartyDisplayCard({ctx,me,path,number,baseParty,snapshot,enabled=true}){
 const original=declarationPartyDisplay(paperField(ctx.spec,ctx.tree,path).node,baseParty);
 baseParty=original.data;
 const eori=baseParty.eori||'',role=partyDisplayRole(number,path);
 const owner=ctx.clientId??(!ctx.recordId?me?.client_id:null);
 const sameTenant=owner!=null&&me?.client_id!=null&&String(owner)===String(me.client_id);
 const saved=Boolean(snapshot&&samePartyIdentity(snapshot.eori,eori));
 const canonical=Boolean(baseParty.name||baseParty.street||baseParty.city||baseParty.country||baseParty.postcode);
 const key=JSON.stringify([ctx.recordId??null,owner,me?.id??null,me?.client_id??null,me?.role_name??null,ctx.spec.id,path,number,role,eori,saved,baseParty]);
 const [result,setResult]=useState(null),[selection,setSelection]=useState(null);
 // Reset before committing a different scope, including A→B→A navigation.
 // Neither an old lookup nor a prior ambiguous-card choice may reappear.
 const [scope,setScope]=useState(key);
 if(scope!==key){setScope(key);setResult(null);setSelection(null)}
 const eligible=Boolean(enabled&&role&&eori&&sameTenant&&me?.id&&!saved);
 useEffect(()=>{
  if(!eligible)return;
  let active=true;const controller=new AbortController();
  setResult({key,status:'loading',notice:'Tikrinami šio kliento organizacijos rekvizitai…'});
  apiGet('/api/reference-data/parties?'+new URLSearchParams({q:eori,include_inactive:'false'}),{signal:controller.signal}).then(response=>{
   if(active)setResult({key,...matchingDisplayCard(response,eori,number,owner)});
  }).catch(error=>{if(active&&error.name!=='AbortError')setResult({key,status:'unavailable',notice:'Nepavyko perskaityti organizacijos kortelės. Deklaracijos duomenys nepakeisti.'})});
  return()=>{active=false;controller.abort()};
 },[key,eligible]);
 const staticChoices=number===14&&saved?[snapshot]:[];
 const staticResult={data:baseParty,overlay:false,isDerived:()=>false,readOnlyView:false,choices:staticChoices,selectedId:'',signatureCard:number===14&&saved?snapshot:null,selectCard:()=>{}};
 if(saved)return {...staticResult,status:'snapshot',notice:'Rekvizitai iš šio blanko ir atitinkančios išsaugotos kortelės kopijos.'};
 if(!eligible)return {...staticResult,status:canonical?'declaration':'not_available',notice:canonical?'Rekvizitai iš šio blanko duomenų.':!sameTenant?'Šio įrašo žinyno aplinka nepatvirtinta. Kito kliento kortelė nepasirenkama.':'Rekvizitų šaltinis nepateiktas.'};
 const current=result?.key===key?result:{status:'loading',notice:'Tikrinami šio kliento organizacijos rekvizitai…'};
 const choices=current.status==='matched'?[current.data]:(current.choices||[]);
 const selected=selection?.key===key?choices.find(p=>p.id===selection.id):null;
 const overlay=selected||(current.status==='matched'?current.data:null);
 return {...current,choices,data:overlay?overlayPartyDisplay(baseParty,overlay):baseParty,overlay:Boolean(overlay),readOnlyView:!canonical,isDerived:key=>Boolean(overlay)&&!(key in baseParty?baseParty[key]:baseParty.details?.[key]),selectedId:selected?.id||'',signatureCard:number===14?overlay:null,
  notice:selected?'Pasirinktos atitinkančios kortelės rekvizitai tik rodymui. XML ir išsaugota deklaracija nepakeisti.':current.notice,
  selectCard:id=>{const chosen=choices.find(p=>p.id===id);setSelection(chosen?{key,id}:null)}};
}

export function PartyDisplayCardView({number,lookup,onClose}){
 const p=lookup.data,d=p.details||{},address=[p.street,[p.country,p.postcode].filter(Boolean).join('-'),p.city].filter(Boolean).join(', ');
 const rows=[['Identifikavimo numeris',p.eori],['Pavadinimas',[p.name,d.name2].filter(Boolean).join(' ')],['Adresas',address],['AEO',d.aeo_type],['Pažymėjimas',d.certificate_number],['Kontaktinis asmuo',d.representative_name||d.contact_name],['Pareigos',d.representative_position],['Telefonas',d.representative_phone||d.phone],['El. paštas',d.representative_email||d.email]];
 return <FieldDialog portal title={number+' · Rekvizitų peržiūra'} onClose={onClose}>
  <p role="status">{lookup.notice}</p><p>Ši peržiūra nekeičia deklaracijos, atstovavimo būdo ar XML.</p>
  {lookup.choices?.length>1&&<label>Kortelė tik rekvizitų rodymui<select aria-label={number+' · Rekvizitų kortelė tik rodymui'} value={lookup.selectedId||''} onChange={e=>lookup.selectCard(e.target.value)}><option value="">Pasirinkite kortelę</option>{lookup.choices.map(c=><option key={c.id} value={c.id}>{[c.name,c.details.representative_name,c.details.certificate_number].filter(Boolean).join(' · ')}</option>)}</select></label>}
  <dl>{rows.filter(([,value])=>value).map(([label,value])=><React.Fragment key={label}><dt>{label}</dt><dd style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{value}</dd></React.Fragment>)}</dl>
 </FieldDialog>;
}
