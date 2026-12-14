import {useEffect,useState} from 'react';
import {apiGet} from './api';
import {useAuth} from './auth';
import {resolveDeclarationPresentation} from './declarationPresentation.js';

// Only resolves a view. Never calls onChange/save or attaches a profile to data.
export function useDeclarationPresentation({recordType,storedId,tree,contextKey}){
 const {me,loading}=useAuth();
 const key=JSON.stringify([contextKey,recordType,storedId,tree,me?.id,me?.client_id,me?.role_name,loading]);
 const [result,setResult]=useState(null);
 useEffect(()=>{
  if(!tree||!recordType||loading||!me?.id)return;
  let active=true;const controller=new AbortController();
  setResult({key,status:'loading'});
  const get=path=>apiGet(path,{signal:controller.signal});
  (async()=>{
   let specs;
   if(storedId!==null&&storedId!==undefined){
    if(typeof storedId!=='string'||!storedId)throw new Error('Išsaugotas dokumento šablonas neatpažintas.');
    specs=[await get('/api/record-templates/forms/catalog/'+encodeURIComponent(storedId))];
   }else{
    const catalog=await get('/api/record-templates/forms/catalog');
    if(!Array.isArray(catalog.items))throw new Error('Nepavyko perskaityti dokumentų šablonų.');
    const candidates=catalog.items.filter(p=>p.mode==='new_declaration'&&p.record_type===recordType);
    // A missing candidate cannot silently make another profile look unique.
    specs=await Promise.all(candidates.map(p=>get('/api/record-templates/forms/catalog/'+encodeURIComponent(p.id))));
   }
   if(active)setResult({key,...resolveDeclarationPresentation(recordType,storedId,tree,specs)});
  })().catch(error=>{if(active&&error.name!=='AbortError')setResult({key,status:'unavailable',reason:'Nepavyko nustatyti dokumento blanko. Duomenys nepakeisti. '+error.message})});
  return()=>{active=false;controller.abort()};
 },[key]);
 return result?.key===key?result:{status:'loading'};
}
