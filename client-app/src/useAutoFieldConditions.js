import {useEffect,useState} from 'react';
import {apiPost} from './api';
import {currentAutoExConditions} from './exMifServerIssues';
export default function useAutoFieldConditions(spec,tree,readOnly){
 const [result,setResult]=useState(null);
 useEffect(()=>{
  if(spec?.id!=='ex-ie515-3.10'||!tree||readOnly)return;
  let alive=true;
  const timer=setTimeout(()=>apiPost('/api/record-templates/forms/check',{request_id:crypto.randomUUID(),profile_id:spec.id,declaration:tree}).then(report=>{if(alive)setResult({spec,tree,report,error:''})}).catch(()=>{if(alive)setResult({spec,tree,report:null,error:'Nepavyko atnaujinti laukų sąlygų ir MĮF patikros. Pakartokite bendrą užpildymo patikrą.'})}),300);
  return()=>{alive=false;clearTimeout(timer)};
 },[spec,tree,readOnly]);
 return currentAutoExConditions(spec,tree,readOnly,result);
}
