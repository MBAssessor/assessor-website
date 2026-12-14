import React,{useEffect,useState} from 'react';
import {apiGet} from './api';

export default function EoriCaseInformation({draftId}){
 const [information,setInformation]=useState(null);
 useEffect(()=>{
  let active=true;setInformation(null);
  if(!Number.isInteger(draftId)||draftId<1)return;
  const load=()=>apiGet(`/api/reference-data/eori/case-information/${draftId}`)
   .then(value=>{if(active)setInformation(value)})
   .catch(()=>{if(active)setInformation({draft_id:draftId,state:'unavailable',results:[]})});
  load();const timer=setInterval(load,60000);
  return ()=>{active=false;clearInterval(timer)};
 },[draftId]);
 if(information?.draft_id!==draftId)return null;
 return <section aria-label="Automatinė informacinė EORI patikra" className="registry-card-notice">
  <h5>EORI · Europos Komisijos atsakymai</h5>
  <p>{information.automatic_enabled?'Automatinis tikrinimas įjungtas.':'Automatinis tikrinimas neįjungtas; rodomi turimi atsakymai.'} Rodomi šio kliento registre arba ankstesnėse patikrose žinomi numeriai. Tai savaime neparenka šios siuntos vežėjo.</p>
  {information.results?.map(item=><p key={item.eori}><strong>{item.tested?'TESTED':'NEPATIKRINTA / TODO'}{item.passed?' / PASSED':''}</strong> · {item.eori} · {item.published_details?.name||'Pavadinimas nepaskelbtas'} · {item.provider_status_description}{item.stale?' (ankstesnis atsakymas; reikia naujos patikros)':''}</p>)}
  {!information.results?.length&&<p role="status">{information.state==='unavailable'?'Patikros duomenys laikinai nepasiekiami.':'Patikrintų atsakymų dar nėra.'} Tai nereiškia, kad EORI negalioja, ir neblokuoja deklaracijos pildymo.</p>}
 </section>;
}
