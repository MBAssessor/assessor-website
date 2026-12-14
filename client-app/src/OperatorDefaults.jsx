import React,{useEffect,useRef,useState} from 'react';
import {useWorkWindow,useWorkWindowGuard} from './WorkWindowContext';
import {api,apiGet,apiPost} from './api';
import {operatorBinding,operatorEnvironmentLabel,checkedFormProfile,profileCanInitialize,profilePreview} from './operatorProfiles.js';
import './OperatorProfiles.css';

const labels={eori:'Įmonės EORI',name:'Įmonės pavadinimas',address:'Įmonės adresas',contact:'Operatorius',email:'Operatoriaus el. paštas',phone:'Operatoriaus telefonas',status:'Atstovavimo būdas'};
const emptyProfile=()=>({label:'',company:{name:'',eori:'',country:'',city:'',street:'',postcode:''},operator:{name:'',email:'',phone:''},source_kind:'operator_entry',evidence:[]});
const fields=[['label','Profilio pavadinimas'],['company.name','Įmonės pavadinimas'],['company.eori','Įmonės EORI'],['company.country','Šalis'],['company.city','Miestas'],['company.street','Gatvė ir numeris'],['company.postcode','Pašto kodas'],['operator.name','Operatoriaus vardas'],['operator.email','Operatoriaus el. paštas'],['operator.phone','Operatoriaus telefonas']];
const valueAt=(obj,key)=>key.split('.').reduce((o,k)=>o?.[k],obj)||'';

export default function OperatorDefaults({tree,spec,recordId,baseDatasetId,ownerScope='',readOnly=false,busy=false,xmlSenderRole='',onApply}){
 const work=useWorkWindow(),root=useRef(null),stored=operatorBinding(tree);
 const [environment,setEnvironment]=useState(stored?.environment||''),[profiles,setProfiles]=useState([]),[chosen,setChosen]=useState('');
 const [loadedKey,setLoadedKey]=useState(null);
 const [role,setRole]=useState(stored?.target_role||'Representative'),[status,setStatus]=useState('2'),[loaded,setLoaded]=useState(false),[revision,setRevision]=useState(0);
 const [error,setError]=useState(''),[notice,setNotice]=useState(''),[preview,setPreview]=useState(null),[editing,setEditing]=useState(null),[saving,setSaving]=useState(false),[uncertain,setUncertain]=useState(false);
 const latest=useRef(null),generation=useRef(0),saveLock=useRef(false);
 const key=JSON.stringify([ownerScope,spec?.id,recordId,baseDatasetId,environment]);
 latest.current={tree,key,environment,role,status,busy,active:work.active,onApply,xmlSenderRole};
 const guard=useWorkWindowGuard({dirty:Boolean(editing),busy:saving,pending:uncertain,label:'Operatoriaus rekvizitai'});
 useEffect(()=>{const token=++generation.current;let alive=true;setProfiles([]);setChosen('');setLoaded(false);setError('');setPreview(null);
  if(!environment||readOnly||!work.active)return;
  apiGet('/api/forms/operator-profiles?environment='+environment).then(data=>{
   if(!alive||token!==generation.current)return;
   if(data.environment!==environment||!Array.isArray(data.items)||(ownerScope&&`${data.actor_id}:${data.client_id}`!==ownerScope))throw Error('Pasikeitė operatoriaus aplinka.');
   const rows=data.items.map(v=>checkedFormProfile(v,environment));setProfiles(rows);setLoadedKey(key);setLoaded(true);
   const active=rows.filter(v=>v.active);setChosen(rows.find(v=>v.id===stored?.profile_id)?.id||(active.length===1&&!data.has_more?active[0].id:''));
   if(data.issue)setError('Operatoriaus profilių saugykla dar neparengta. Rekvizitai nepakeisti.');
  }).catch(e=>{if(alive&&token===generation.current){setLoadedKey(key);setLoaded(true);setError(e.message)}});
  return()=>{alive=false;generation.current++};
 },[key,revision,readOnly,work.active]);
 const visibleProfiles=loadedKey===key?profiles:[];
 const profile=visibleProfiles.find(p=>p.id===chosen);
 function apply(snapshot){
  const now=latest.current;
  if(!snapshot||now.key!==snapshot.key||now.tree!==snapshot.tree||now.role!==snapshot.role||now.status!==snapshot.status||!now.active||now.busy||saving||uncertain){setError('Blankas arba pasirinkimas pasikeitė. Palyginkite rekvizitus iš naujo.');return}
  try{now.onApply(snapshot.proposal.next,{environment:snapshot.environment,profile_id:snapshot.profile.id,profile_version:snapshot.profile.version,target_role:snapshot.role});setPreview(null);setNotice('Rekvizitai pritaikyti tam pačiam juodraščiui. Muitinės prisijungimas ir siuntimo teisės nepakeisti.');setError('')}
  catch(e){setError(e.message)}
 }
 function prepare(){try{if(!profile)throw Error('Pasirinkite profilį.');setPreview({...latest.current,profile,proposal:profilePreview(tree,spec,profile,{environment,targetRole:role,representationStatus:status})});setError('')}catch(e){setError(e.message)}}
 // A deliberate environment choice initializes only an empty field14 in a new blank.
 useEffect(()=>{
  if(recordId||readOnly||!profile?.active||!environment||role!=='Representative'||xmlSenderRole||!profileCanInitialize(tree)||saving||uncertain)return;
  let stopped=false,observer=null;
  const captured={...latest.current,profile};
  const initialize=()=>{
   const now=latest.current;
   if(stopped||now.key!==captured.key||now.tree!==captured.tree||!now.active||now.busy)return;
   const scope=work.rootRef.current||root.current?.parentElement;
   if(scope?.querySelector('dialog[open],[role="dialog"][aria-modal="true"]'))return;
   stopped=true;observer?.disconnect();
   try{apply({...captured,proposal:profilePreview(captured.tree,spec,profile,{environment,targetRole:role,representationStatus:status})})}catch(e){setError(e.message)}
  };
  initialize();
  if(!stopped){observer=new MutationObserver(initialize);const scope=work.rootRef.current||root.current?.parentElement;if(scope)observer.observe(scope,{childList:true,subtree:true,attributes:true,attributeFilter:['open','aria-modal','disabled']})}
  return()=>{stopped=true;observer?.disconnect()};
 },[key,profile,tree,role,status,readOnly,busy,work.active,xmlSenderRole,saving,uncertain]);
 function beginEdit(existing){if(editing||saving||uncertain)return;setEditing({id:existing?.id||null,version:existing?.version||0,request_id:crypto.randomUUID(),key,active:existing?.active||false,profile:existing?structuredClone(existing.profile):emptyProfile()});setPreview(null);setError('')}
 async function saveProfile(){
  if(!editing||editing.key!==key||saving||saveLock.current||uncertain||!work.active)return;
  const snapshot=editing;saveLock.current=true;setSaving(true);setError('');
  try{
   const [expected_actor_id,expected_client_id]=ownerScope.split(':').map(Number);
   const payload={request_id:snapshot.request_id,expected_actor_id,expected_client_id,environment,expected_version:snapshot.version,active:snapshot.active,profile:{...snapshot.profile,source_kind:'operator_entry'}};
   const options={headers:{'X-Form-Operator-Action':'save'}};
   if(snapshot.id)await api('/api/forms/operator-profiles/'+snapshot.id,{...options,method:'PUT',body:JSON.stringify(payload)});else await apiPost('/api/forms/operator-profiles',payload,options);
   if(latest.current.key===snapshot.key){setEditing(null);setRevision(v=>v+1);setNotice('Profilis išsaugotas. Deklaracijos duomenys dar nepritaikyti.')}
  }catch(e){if(latest.current.key===snapshot.key){setError(e.message);if(!e.status||e.status>=500||e.status===408)setUncertain(true)}}
  finally{saveLock.current=false;setSaving(false)}
 }
 if(readOnly||spec?.id!=='ex-ie515-3.10')return null;
 const stale=preview&&(preview.tree!==tree||preview.key!==key||preview.role!==role||preview.status!==status);
 return <section {...guard} ref={root} className="form-operator-panel" aria-label="Deklaracijos operatoriaus profilis">
  <div className="form-operator-selectors"><strong>14 · Operatorius ir įmonė</strong>
   <label>Aplinka<select aria-label="Operatoriaus aplinka" value={environment} disabled={busy||saving||Boolean(editing)||uncertain} onChange={e=>{setEnvironment(e.target.value);setPreview(null);setNotice('')}}><option value="">Pasirinkite aplinką</option><option value="test">TEST — muitinės testinė</option><option value="prod">Darbinė muitinės aplinka</option></select></label>
   {environment&&<label>Profilis<select aria-label="Operatoriaus profilis" value={loadedKey===key?chosen:''} disabled={busy||saving||Boolean(editing)||uncertain} onChange={e=>{setChosen(e.target.value);setPreview(null)}}><option value="">Pasirinkite profilį</option>{visibleProfiles.map(p=><option key={p.id} value={p.id}>{p.profile.label}{!p.active?' — neaktyvus':''}</option>)}</select></label>}
  </div>
  {!environment?<p>Pasirinkite muitinės aplinką. Kompiuterio ar serverio vieta jos nenustato.</p>:<>
   {loaded&&loadedKey===key&&!visibleProfiles.length&&<p>Šiai aplinkai savo profilio dar neturite. Kitos aplinkos duomenys nebus panaudoti.</p>}{(!loaded||loadedKey!==key)&&<p role="status">Įkeliami pasirinktos aplinkos profiliai…</p>}
   {profile&&<><p>{profile.profile.company.name} · {profile.profile.company.eori} · {profile.profile.operator.name}</p>
    <div className="form-operator-selectors"><label>Pildomas vaidmuo<select aria-label="Operatoriaus vaidmuo" value={role} disabled={busy||saving} onChange={e=>{setRole(e.target.value);setPreview(null)}}><option value="Representative">Atstovas</option><option value="Declarant">Deklarantas</option></select></label>
    {role==='Representative'&&<label>Atstovavimas<select aria-label="Operatoriaus atstovavimo būdas" value={status} disabled={busy||saving} onChange={e=>{setStatus(e.target.value);setPreview(null)}}><option value="2">Tiesioginis atstovavimas</option><option value="3">Netiesioginis atstovavimas</option></select></label>}
    <button type="button" disabled={busy||saving||!profile.active||Boolean(editing)||uncertain} onClick={prepare}>Palyginti rekvizitus</button></div>
    {profile.missing.length>0&&<p>TODO — profilyje trūksta: {profile.missing.map(v=>({'company.country':'įmonės šalies','company.city':'įmonės miesto','company.street':'įmonės adreso','company.postcode':'įmonės pašto kodo','operator.phone':'operatoriaus telefono'}[v]||v)).join(', ')}. Nežinomos reikšmės nespėjamos.</p>}
   </>}
   <button type="button" disabled={busy||saving||Boolean(editing)||uncertain} onClick={()=>beginEdit(null)}>Naujas šios aplinkos profilis</button>{profile&&<button type="button" disabled={busy||saving||Boolean(editing)||uncertain} onClick={()=>beginEdit(profile)}>Tvarkyti pasirinktą profilį</button>}
  </>}
  {profile&&stored&&stored.profile_id===profile.id&&stored.profile_version!==profile.version&&<p role="status">Deklaracijoje išsaugota ankstesnė profilio versija. Duomenys nepakeisti; palyginkite rekvizitus iš naujo.</p>}
  {preview&&preview.key===key&&<section aria-label="Operatoriaus rekvizitų palyginimas"><strong>{operatorEnvironmentLabel(preview.environment)} · {preview.role==='Representative'?'Atstovas':'Deklarantas'}</strong>
   <table><thead><tr><th>Laukas</th><th>Dabar</th><th>Bus įrašyta</th></tr></thead><tbody>{Object.keys(labels).map(k=><tr key={k}><th>{labels[k]}</th><td>{preview.proposal.before[k]||'Neužpildyta'}</td><td>{preview.proposal.after[k]||'TODO — nežinoma'}</td></tr>)}</tbody></table>
   {stale&&<p role="alert">Blankas pasikeitė. Palyginkite iš naujo.</p>}<button type="button" disabled={busy||saving||stale||uncertain} onClick={()=>apply(preview)}>Pritaikyti parodytus rekvizitus</button><button type="button" onClick={()=>setPreview(null)}>Nutraukti palyginimą</button>
  </section>}
  {editing&&editing.key===key&&<section className="form-operator-edit" aria-label="Operatoriaus profilio redagavimas"><strong>{operatorEnvironmentLabel(environment)}</strong><div>{fields.map(([key,label])=><label key={key}>{label}<input aria-label={'Profilis · '+label} value={valueAt(editing.profile,key)} disabled={saving||uncertain} onChange={e=>{const next=structuredClone(editing),path=key.split('.');if(path.length===1)next.profile[key]=e.target.value;else next.profile[path[0]][path[1]]=e.target.value;setEditing(next)}}/></label>)}</div>
   <label className="form-operator-active"><input type="checkbox" checked={editing.active} disabled={saving||uncertain} onChange={e=>setEditing({...editing,active:e.target.checked})}/>Naudoti šį profilį deklaracijų pildymui</label>
   <button type="button" disabled={saving||uncertain} onClick={saveProfile}>{saving?'Išsaugoma…':'Išsaugoti profilį'}</button><button type="button" disabled={saving||uncertain} onClick={()=>{if(window.confirm('Nutraukti profilio redagavimą neišsaugant?'))setEditing(null)}}>Nutraukti redagavimą</button>
  </section>}
  {uncertain&&<p role="alert">Profilio išsaugojimo baigtis neaiški. Nekartokite kūrimo; sutikrinkite profilių sąrašą kitame lange. Įvestis išsaugota šiame lange.</p>}
  {notice&&<p role="status">{notice}</p>}{error&&<p role="alert">{error}</p>}<small>Profilis skirtas rekvizitams. Jis nesuteikia atstovavimo, prisijungimo, pasirašymo ar siuntimo teisių.</small>
 </section>;
}
