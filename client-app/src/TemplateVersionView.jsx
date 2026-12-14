import CustomsForm from './CustomsForm';
import React,{useEffect,useState} from 'react';
import {apiGet} from './api';
import {useAuth} from './auth';
import NewFromTemplate,{TemplateTree} from './NewFromTemplate';
import {useDeclarationPresentation} from './useDeclarationPresentation';
const statuses={draft:'Juodraštis',validated:'Patikrinta',frozen:'Užrakinta'};
export default function TemplateVersionView({record,datasetId,latestId,canCopy,onCreated}){
 const {me,loading}=useAuth();
 const scope=JSON.stringify([record.id,datasetId,me?.id,me?.client_id,me?.role_name,loading]);
 const [loaded,setLoaded]=useState(null),[attempt,setAttempt]=useState(0);
 useEffect(()=>{
  let active=true;const controller=new AbortController();setLoaded(null);
  if(datasetId&&!loading&&me?.id)apiGet(`/api/records/${record.id}/dataset/${datasetId}`,{signal:controller.signal})
   .then(data=>{if(active)setLoaded({scope,data})})
   .catch(error=>{if(active&&error.name!=='AbortError')setLoaded({scope,error:error.message})});
  return()=>{active=false;controller.abort()};
 },[scope,attempt]);
 const data=loaded?.scope===scope?loaded.data:null,tree=data?.dataset_json?.metadata?.declaration_template;
 const presentation=useDeclarationPresentation({recordType:record.record_type,storedId:data?.dataset_json?.metadata?.customs_form_id,tree,contextKey:JSON.stringify([scope,data?.id])});
 if(!datasetId)return <p>Pasirinkite duomenų versiją peržiūrai.</p>;
 if(loaded?.scope===scope&&loaded.error)return <div role="alert"><p>Nepavyko atverti versijos: {loaded.error}</p><button onClick={()=>setAttempt(a=>a+1)}>Bandyti dar kartą</button></div>;
 if(!data||Number(data.id)!==Number(datasetId)||Number(data.record_id)!==Number(record.id))return <p role="status">Įkeliama pasirinkta versija…</p>;
 return <section aria-label="Pasirinktos versijos peržiūra" style={{border:'1px solid #64748b',padding:16,borderRadius:8,marginBottom:16}}>
  <h3>Versija {data.version_no} · {statuses[data.status]||data.status}</h3>
  <p>{Number(latestId)===Number(data.id)?'Naujausia išsaugota versija.':'Ankstesnė išsaugota versija.'} Ši peržiūra duomenų nekeičia. Naujausią juodraštį redaguokite skiltyje „Blankas ir duomenys“.</p>
  <p>Įrašas #{record.id} · LRN: <strong>{record.lrn||'Nenurodytas'}</strong> · Klientas #{record.client_id}</p>
  {tree?(presentation.status==='resolved'?<>
   {presentation.notice&&<p role="status">{presentation.notice}</p>}
   <CustomsForm key={scope+'-'+data.id} profileId={presentation.id} initialTree={tree} initialEditorMetadata={data.dataset_json?.metadata} recordId={record.id} baseDatasetId={data.id} savedLrn={record.lrn||''} registryClientId={record.client_id} readOnly/>
  </>:presentation.status==='loading'?<p role="status">Įkeliamas šio dokumento blankas…</p>:<><p role="status">{presentation.reason}</p><details><summary>Visi duomenų elementai · tik peržiūra</summary><TemplateTree node={tree}/></details></>):<p>Ši versija neturi XML pavyzdžio duomenų medžio. Jos išsaugotus duomenis galite peržiūrėti žemiau.</p>}
  {tree&&canCopy&&['EX','IM','TR','LSD','TIR'].includes(record.record_type)&&<NewFromTemplate key={scope+'-'+data.id} source={{record_id:record.id,dataset_id:data.id,version_no:data.version_no,record_type:record.record_type,client_id:record.client_id,client_name:`Klientas #${record.client_id}`,lrn:record.lrn,customs_form_id:data.dataset_json?.metadata?.customs_form_id,template:tree}} onCreated={onCreated}/>}
  <details style={{marginTop:16}}><summary>Techniniai versijos duomenys (JSON)</summary><pre style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere',maxHeight:420,overflow:'auto'}}>{JSON.stringify(data.dataset_json,null,2)}</pre></details>
 </section>;
}
