import React,{useState,useEffect,useRef} from 'react';
import {api} from './api';
import {readFilterProfiles,activeFilters,activeSettings,defaultSettings,validateFilters,sameFilters,validateSettings} from './emJournalFilterProfiles.mjs';
import {copyColumns} from './emJournalColumns.mjs';
import AvildaProfileManager from './AvildaProfileManager';
const endpoint='/api/v1/admin/em_journal/filter_profiles/me';
export default function JournalFilterProfiles({session,initialDocument,filters,settings=defaultSettings(),columns,onApply,onBusy,onCollectPrint,printScope,onRegisterColumnSave,onSaveDefaultColumns,disabled=false}){
 const [doc,setDoc]=useState(()=>readFilterProfiles(initialDocument,session));
 const [editing,setEditing]=useState(false),[busy,setBusy]=useState(false);
 const [manager,setManager]=useState(false);
 const [problem,setProblem]=useState(''),[notice,setNotice]=useState('');
 const writeState=useRef({busy:false,blocked:false});
 const storedDocument=useRef(initialDocument);
 const [life]=useState(()=>({active:true}));useEffect(()=>{life.active=true;return()=>{life.active=false;};},[life]);
 async function persist(profiles,active,{apply=true}={}){
  if(writeState.current.busy||writeState.current.blocked||(disabled&&apply))return false;
  writeState.current.busy=true;setBusy(true);onBusy?.(true);setNotice('');
  try{
   const expected=readFilterProfiles({...doc,revision:doc.revision+1,profiles,active_profile_id:active},session).profiles;
   const receipt=await api(endpoint,{method:'PUT',body:JSON.stringify({expected_revision:doc.revision,
    expected_client_id:session.client_id,expected_actor_user_id:session.id,profiles,active_profile_id:active})});
   const result=readFilterProfiles(receipt,session);
   if(result.revision!==doc.revision+1||result.active_profile_id!==active||result.profiles.length!==profiles.length||
    result.profiles.some((p,i)=>p.id!==expected[i].id||p.name!==expected[i].name||!sameFilters(p.filters,expected[i].filters)||
      JSON.stringify(p.settings)!==JSON.stringify(expected[i].settings)||JSON.stringify(p.columns)!==JSON.stringify(expected[i].columns)))throw new Error('Profilio išsaugojimas nepatvirtintas.');
   if(life.active){storedDocument.current=receipt;setDoc(result);if(apply)onApply({...activeFilters(result)},activeSettings(result),result.profiles.find(p=>p.id===result.active_profile_id)?.columns||null);setNotice('Profilis išsaugotas jūsų paskyrai.');return true;}
  }catch(e){writeState.current.blocked=true;if(life.active)setProblem(e.status===409?'Profiliai pakeisti kitame lange.':'Profilių išsaugojimo rezultatas nepatvirtintas.');}
  finally{writeState.current.busy=false;if(life.active){setBusy(false);onBusy?.(false);}}
  return false;
 }
 useEffect(()=>{
  if(!onRegisterColumnSave)return;
  onRegisterColumnSave(async value=>{
   if(writeState.current.busy||writeState.current.blocked)throw new Error('Pirmiausia įkelkite išsaugotus profilius.');
   const checked=copyColumns(value);
   if(doc.active_profile_id===null){
    if(!onSaveDefaultColumns)throw new Error('Nuostatų išsaugojimas neprieinamas.');
    return onSaveDefaultColumns(checked);
   }
   const profiles=storedDocument.current.profiles.map(p=>p.id===doc.active_profile_id?{...p,settings:p.settings||defaultSettings(),columns:checked}:p);
   if(!await persist(profiles,doc.active_profile_id,{apply:false}))throw new Error('Stulpelių išsaugojimas nepatvirtintas.');
   return checked;
  });
  return()=>onRegisterColumnSave(null);
 });
 async function reload(){
  if(writeState.current.busy||disabled)return;writeState.current.busy=true;setBusy(true);onBusy?.(true);
  try{const receipt=await api(endpoint),result=readFilterProfiles(receipt,session);if(life.active){storedDocument.current=receipt;setDoc(result);onApply({...activeFilters(result)},activeSettings(result),result.profiles.find(p=>p.id===result.active_profile_id)?.columns||null);writeState.current.blocked=false;setProblem('');setEditing(false);setNotice('Įkelti išsaugoti profiliai.');}}
  catch(e){if(life.active)setProblem('Nepavyko įkelti profilių.');}
  finally{writeState.current.busy=false;if(life.active){setBusy(false);onBusy?.(false);}}
 }
 function saveEntry(entry){
  try{
   const id=entry.id||crypto.randomUUID();
   const profile={id,name:entry.name.trim(),filters:validateFilters(entry.filters),settings:validateSettings(entry.settings),columns:entry.columns?copyColumns(entry.columns):null};
   const exists=doc.profiles.some(p=>p.id===id);
   const profiles=exists?doc.profiles.map(p=>p.id===id?profile:p):[...doc.profiles,profile];
   readFilterProfiles({...doc,revision:doc.revision+1,profiles,active_profile_id:id},session);
   return persist(profiles,id);
  }catch(e){setNotice(e.message);return Promise.resolve(false);}
 }
 return <div className="em-filter-profiles">
  <label>Profilis<select aria-label="Filtrų profilis" value={doc.active_profile_id||''} disabled={disabled||busy||!!problem}
   onChange={e=>persist(doc.profiles,e.target.value||null)}>
   <option value="">Bendras (numatytasis)</option>{doc.profiles.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}
  </select></label>
  <button type="button" disabled={disabled||busy||!!problem} onClick={()=>{setEditing(true);setManager(true);}}>Išsaugoti</button>
  <button type="button" disabled={disabled||busy} onClick={()=>problem?reload():(setEditing(false),setManager(true))}>Profiliai</button>
  {!sameFilters(filters,activeFilters(doc))&&<small>Filtrai pakeisti</small>}
  {busy&&<span role="status">Išsaugoma / įkeliama…</span>}
  {notice&&<span role="status">{notice}</span>}
  {problem&&<p role="alert">{problem} Paspauskite „Profiliai“, kad įkeltumėte išsaugotą būklę prieš kitą pakeitimą.</p>}
  {manager&&<AvildaProfileManager profiles={doc.profiles} activeId={doc.active_profile_id} actorId={session.id} filters={filters}
    settings={settings} columns={columns} onCollectPrint={onCollectPrint} printScope={printScope} initialEditing={editing} busy={disabled||busy||!!problem} onClose={()=>setManager(false)}
    onApply={id=>persist(doc.profiles,id)} onSave={saveEntry}/>}
 </div>;
}
