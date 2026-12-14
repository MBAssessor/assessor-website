import React,{useEffect,useId,useRef,useState} from 'react';
import FieldDialog from './FieldDialog';
import {useDiscardConfirmation} from './DiscardChangesDialog';
import {
 PARTY_REGISTRY_COLUMNS,PARTY_REGISTRY_FILTER_OPERATORS,
 defaultRegistryProfilesState,validateRegistryProfilesState,
 createProfile,deleteProfile,selectProfile,
} from './partyRegistryProfiles';
import './PartyRegistryProfiles.css';

const clone=value=>JSON.parse(JSON.stringify(value));
const labels=Object.fromEntries(PARTY_REGISTRY_COLUMNS.map(c=>[c.key,c.label]));
const emptyOperator=operator=>['is_empty','is_not_empty'].includes(operator);
const tabs=[['columns','Stulpeliai'],['filters','Filtravimas'],['ordering','Rūšiavimas ir grupavimas']];

// Width text stays in this draft until validated, so deleting a digit never
// silently restores a saved value or turns an empty input into zero.
function checkedDraft(draft){
 const candidate=clone(draft);
 for(const profile of candidate.profiles){
  for(const column of profile.columns){
   if(typeof column.width==='string'){
    if(!/^\d{1,3}$/.test(column.width))throw new Error(`${profile.name || 'Profilis'}: stulpelio „${labels[column.key]}“ plotis turi būti sveikasis skaičius nuo 32 iki 800.`);
    column.width=Number(column.width);
   }
  }
 }
 const checked=validateRegistryProfilesState(candidate);
 if(!checked.valid)throw new Error(checked.error);
 return checked.state;
}

export default function PartyRegistryProfiles({initialState,onApply,onSave,onClose,onGuard,canSave=true}){
 const [opened]=useState(()=>{
  const checked=validateRegistryProfilesState(initialState);
  return {state:checked.valid?checked.state:defaultRegistryProfilesState(),error:checked.valid?'':checked.error};
 });
 const [draft,setDraft]=useState(()=>clone(opened.state));
 const [baseline,setBaseline]=useState(()=>clone(opened.state));
 const [tab,setTab]=useState('columns');
 const [newName,setNewName]=useState('');
 const [columnToAdd,setColumnToAdd]=useState('');
 const [selectedColumn,setSelectedColumn]=useState('eori');
 const [error,setError]=useState(opened.error);
 const [notice,setNotice]=useState('');
 const [busy,setBusy]=useState(false);
 const alive=useRef(true),pending=useRef(false),guard=useRef(onGuard);
 const tabId=useId();
 guard.current=onGuard;
 const profile=draft.profiles.find(p=>p.id===draft.selectedId);
 const dirty=JSON.stringify(draft)!==JSON.stringify(baseline)||newName!=='';
 const {requestClose,confirmation}=useDiscardConfirmation({dirty,busy,onClose});
 useEffect(()=>{alive.current=true;return()=>{alive.current=false;guard.current?.({dirty:false,busy:false})}},[]);
 useEffect(()=>{guard.current?.({dirty,busy})},[dirty,busy]);
 const availableColumns=PARTY_REGISTRY_COLUMNS.filter(c=>!profile.columns.some(p=>p.key===c.key));
 const addKey=availableColumns.some(c=>c.key===columnToAdd)?columnToAdd:(availableColumns[0]?.key||'');
 const selectedIndex=profile.columns.findIndex(c=>c.key===selectedColumn);

 function editProfile(change){
  if(pending.current)return;
  setDraft(current=>({...current,profiles:current.profiles.map(p=>p.id===current.selectedId?change(p):p)}));
  setError('');setNotice('');
 }
 function prepare(){
  if(opened.error)throw new Error('Pradiniai profilių nustatymai neatpažinti. Uždarykite langą ir įkelkite juos iš naujo.');
  return checkedDraft(draft);
 }
 function validateInputs(){
  if(pending.current)return;
  try{setDraft(prepare());setError('')}catch(e){setError(e.message)}
 }
 function changeState(operation){
  if(pending.current)return;
  try{const next=operation(prepare());setDraft(next);setError('');setNotice('');setSelectedColumn(next.profiles.find(p=>p.id===next.selectedId).columns[0]?.key||'');return true}
  catch(e){setError(e.message);return false}
 }
 function addProfile(){
  if(changeState(state=>createProfile(state,newName,crypto.randomUUID())))setNewName('');
 }
 function patchColumn(key,patch){editProfile(p=>({...p,columns:p.columns.map(c=>c.key===key?{...c,...patch}:c)}))}
 function moveColumn(direction){
  if(selectedIndex<0||selectedIndex+direction<0||selectedIndex+direction>=profile.columns.length)return;
  editProfile(p=>{const columns=[...p.columns];[columns[selectedIndex],columns[selectedIndex+direction]]=[columns[selectedIndex+direction],columns[selectedIndex]];return {...p,columns}});
 }
 function addColumn(){
  const column=availableColumns.find(c=>c.key===addKey);if(!column)return;
  editProfile(p=>({...p,columns:[...p.columns,{key:column.key,width:column.defaultWidth,auto:false,wrap:false}]}));setSelectedColumn(column.key);
 }
 function patchFilter(index,patch){
  editProfile(p=>({...p,filters:p.filters.map((filter,i)=>{
   if(i!==index)return filter;
   const next={...filter,...patch};
   if(emptyOperator(next.operator))next.value='';
   else if(next.key==='trusted'){
    next.operator='eq';
    if(!['true','false'].includes(next.value))next.value='true';
   }else if(patch.key&&filter.key==='trusted')next.value='';
   return next;
  })}));
 }
 function patchOrder(kind,index,patch){editProfile(p=>({...p,[kind]:p[kind].map((row,i)=>i===index?{...row,...patch}:row)}))}
 function moveOrder(kind,index,direction){
  editProfile(p=>{const rows=[...p[kind]],next=index+direction;if(next<0||next>=rows.length)return p;[rows[index],rows[next]]=[rows[next],rows[index]];return {...p,[kind]:rows}});
 }
 async function submit(action){
  if(pending.current||action==='save'&&!canSave)return;
  let state;
  try{
   state=prepare();
   if(newName.trim())throw new Error('Norėdami sukurti įvestą profilį, pirmiausia paspauskite „Naujas“.');
  }catch(e){setError(e.message);return}
  pending.current=true;setBusy(true);setError('');setNotice('');
  try{
   if(action==='save'){
    if(typeof onSave!=='function')throw new Error('Profilių išsaugojimas šiuo metu neprieinamas.');
    const result=await onSave(state);
    if(result===false)throw new Error('Profilių nustatymų išsaugoti nepavyko.');
    const saved=checkedDraft(result?.state??(result?.version===1?result:state));
    if(alive.current){setDraft(saved);setBaseline(clone(saved));setNewName('');setNotice('Profilių nustatymai išsaugoti.');}
   }else{
    if(typeof onApply!=='function')throw new Error('Profilių pritaikymas šiuo metu neprieinamas.');
    const result=await onApply(state);
    if(result===false)throw new Error('Profilio pritaikyti nepavyko.');
    if(alive.current)onClose();
   }
  }catch(e){if(alive.current)setError(e.message||'Nepavyko pakeisti profilių nustatymų.');}
  finally{pending.current=false;if(alive.current)setBusy(false)}
 }
 function tabKeyDown(event,index){
  let next=index;
  if(event.key==='ArrowRight')next=(index+1)%tabs.length;
  else if(event.key==='ArrowLeft')next=(index+tabs.length-1)%tabs.length;
  else if(event.key==='Home')next=0;
  else if(event.key==='End')next=tabs.length-1;
  else return;
  event.preventDefault();setTab(tabs[next][0]);document.getElementById(`${tabId}-${tabs[next][0]}`)?.focus();
 }
 const renderOrdering=(kind,title)=>{
  const rows=profile[kind],remaining=PARTY_REGISTRY_COLUMNS.filter(c=>!rows.some(r=>r.key===c.key));
  return <fieldset className="prp-order-group"><legend>{title}</legend>
   <table><thead><tr><th scope="col">Laukas</th><th scope="col">Kryptis</th><th scope="col">Eilė</th></tr></thead><tbody>
    {rows.map((row,index)=><tr key={row.key}><td><select aria-label={`${title} ${index+1}: laukas`} value={row.key} onChange={e=>patchOrder(kind,index,{key:e.target.value})}>
     {PARTY_REGISTRY_COLUMNS.filter(c=>c.key===row.key||!rows.some(r=>r.key===c.key)).map(c=><option key={c.key} value={c.key}>{c.label}</option>)}
    </select></td><td><select aria-label={`${title} ${index+1}: kryptis`} value={row.direction} onChange={e=>patchOrder(kind,index,{direction:e.target.value})}><option value="asc">Didėjimo tvarka</option><option value="desc">Mažėjimo tvarka</option></select></td><td className="prp-row-actions">
     <button type="button" disabled={index===0} aria-label={`${title} ${index+1}: aukštyn`} onClick={()=>moveOrder(kind,index,-1)}>↑</button>
     <button type="button" disabled={index===rows.length-1} aria-label={`${title} ${index+1}: žemyn`} onClick={()=>moveOrder(kind,index,1)}>↓</button>
     <button type="button" aria-label={`${title} ${index+1}: pašalinti`} onClick={()=>editProfile(p=>({...p,[kind]:p[kind].filter((_,i)=>i!==index)}))}>×</button>
    </td></tr>)}
   </tbody></table>
   {!rows.length&&<p className="prp-empty">{kind==='sort'?'Papildomas rūšiavimas nenustatytas.':'Grupavimas nenustatytas.'}</p>}
   <button type="button" disabled={rows.length>=3||!remaining.length} onClick={()=>editProfile(p=>({...p,[kind]:[...p[kind],{key:remaining[0].key,direction:'asc'}]}))}>Pridėti {kind==='sort'?'rūšiavimą':'grupavimą'}</button>
   <span className="prp-limit">{rows.length} / 3</span>
  </fieldset>;
 };
 return <>
  <FieldDialog title="Registro profiliai" className="party-registry-profiles" onClose={requestClose} footer={<>
   <span className="prp-save-state" role="status">{busy?'Vykdoma…':notice}</span>
   <button type="button" onClick={()=>submit('save')} disabled={busy||!canSave||!!opened.error}>Išsaugoti</button>
   <button type="button" onClick={()=>submit('apply')} disabled={busy||!!opened.error}>Taikyti</button>
   <button type="button" onClick={requestClose} disabled={busy}>Uždaryti</button>
  </>}>
   <p className="prp-scope-note">Asmeniniai šios naršyklės nustatymai, atskirti pagal naudotoją, kliento aplinką ir registrą.</p>
   {!canSave&&<p className="prp-warning">Išsaugojimas šiuo metu neprieinamas. Profilį galite pritaikyti šiai peržiūrai.</p>}
   {error&&<p className="prp-error" role="alert">{error}</p>}
   <fieldset className="prp-workspace" disabled={busy}>
    <legend className="prp-sr-only">Registro profilio nustatymai</legend>
    <aside className="prp-sidebar" aria-label="Profilių sąrašas">
     <div className="prp-side-heading">Pavadinimas</div>
     <div className="prp-profile-list" role="list">
      {draft.profiles.map(p=><div key={p.id} role="listitem"><button type="button" className={p.id===draft.selectedId?'selected':''} aria-pressed={p.id===draft.selectedId} onClick={()=>changeState(state=>selectProfile(state,p.id))}>{p.name||'Be pavadinimo'}</button></div>)}
     </div>
     <div className="prp-profile-actions">
      <label htmlFor={`${tabId}-new`}>Naujo profilio pavadinimas</label>
      <input id={`${tabId}-new`} aria-label="Naujo profilio pavadinimas" value={newName} maxLength={80} onChange={e=>{setNewName(e.target.value);setError('');setNotice('')}} onKeyDown={e=>{if(e.key==='Enter'){e.preventDefault();addProfile()}}}/>
      <div><button type="button" disabled={!newName.trim()||draft.profiles.length>=20} onClick={addProfile}>Naujas</button><button type="button" disabled={draft.profiles.length<=1} onClick={()=>changeState(state=>deleteProfile(state,state.selectedId))}>Pašalinti profilį</button></div>
      <p>Naujas profilis kuriamas pagal pasirinktą profilį.</p>
      <span className="prp-limit">Profilių: {draft.profiles.length} / 20</span>
     </div>
    </aside>
    <section className="prp-editor" aria-label="Pasirinktas profilis">
     <label className="prp-name"><span>Pavadinimas:</span><input aria-label="Profilio pavadinimas" value={profile.name} maxLength={80} onChange={e=>editProfile(p=>({...p,name:e.target.value}))} onBlur={validateInputs}/></label>
     <div className="prp-tabs" role="tablist" aria-label="Profilio parinktys">
      {tabs.map(([key,label],index)=><button id={`${tabId}-${key}`} key={key} type="button" role="tab" aria-selected={tab===key} aria-controls={`${tabId}-panel-${key}`} tabIndex={tab===key?0:-1} onKeyDown={e=>tabKeyDown(e,index)} onClick={()=>setTab(key)}>{label}</button>)}
     </div>
     <div className="prp-tab-panel" role="tabpanel" id={`${tabId}-panel-${tab}`} aria-labelledby={`${tabId}-${tab}`} tabIndex={0}>
      {tab==='columns'&&<>
       <div className="prp-column-toolbar">
        <select aria-label="Pridedamas stulpelis" value={addKey} disabled={!availableColumns.length} onChange={e=>setColumnToAdd(e.target.value)}>{availableColumns.length?availableColumns.map(c=><option key={c.key} value={c.key}>{c.label}</option>):<option value="">Visi stulpeliai pridėti</option>}</select>
        <button type="button" disabled={!availableColumns.length} onClick={addColumn}>Pridėti stulpelį</button>
        <button type="button" aria-label="Stulpelį aukštyn" disabled={selectedIndex<=0} onClick={()=>moveColumn(-1)}>↑</button>
        <button type="button" aria-label="Stulpelį žemyn" disabled={selectedIndex<0||selectedIndex===profile.columns.length-1} onClick={()=>moveColumn(1)}>↓</button>
        <button type="button" disabled={selectedIndex<0||selectedColumn==='eori'} onClick={()=>{editProfile(p=>({...p,columns:p.columns.filter(c=>c.key!==selectedColumn)}));setSelectedColumn('eori')}}>Pašalinti stulpelį</button>
       </div>
       <div className="prp-column-table-wrap"><table className="prp-columns"><thead><tr><th scope="col">Pavadinimas</th><th scope="col">Automatinis plotis</th><th scope="col">Plotis</th><th scope="col">Laužyti eilutes</th></tr></thead><tbody>
        {profile.columns.map(column=><tr key={column.key} className={selectedColumn===column.key?'selected':''} onClick={()=>setSelectedColumn(column.key)} onFocus={()=>setSelectedColumn(column.key)}>
         <td><button type="button" className="prp-column-select" aria-label={`Pasirinkti stulpelį: ${labels[column.key]}`} aria-pressed={selectedColumn===column.key} onClick={()=>setSelectedColumn(column.key)}>{labels[column.key]}{column.key==='eori'&&<span title="Privalomas stulpelis"> *</span>}</button></td>
         <td><input type="checkbox" aria-label={`${labels[column.key]}: automatinis plotis`} checked={column.auto} onChange={e=>patchColumn(column.key,{auto:e.target.checked})}/></td>
         <td>{column.auto?<span className="prp-auto" title={`Rankinis plotis ${column.width} išsaugotas`}>Auto</span>:<input className="prp-width" type="text" inputMode="numeric" maxLength={3} aria-label={`${labels[column.key]}: plotis`} value={column.width} onChange={e=>patchColumn(column.key,{width:e.target.value})} onBlur={validateInputs}/>}</td>
         <td><input type="checkbox" aria-label={`${labels[column.key]}: laužyti eilutes`} checked={column.wrap} disabled={column.key==='trusted'} title={column.key==='trusted'?'Patikimumo reikšmė rodoma vienoje eilutėje':undefined} onChange={e=>patchColumn(column.key,{wrap:e.target.checked})}/></td>
        </tr>)}
       </tbody></table></div>
       <p className="prp-help">* EORI stulpelis privalomas. Plotis: 32–800. Stulpelio eilę keiskite rodyklėmis.</p>
      </>}
      {tab==='filters'&&<>
       <p className="prp-help">Taikomos visos sąlygos (IR) visam registrui, prieš puslapiavimą.</p>
       <table className="prp-filters"><thead><tr><th scope="col">Laukas</th><th scope="col">Sąlyga</th><th scope="col">Reikšmė</th><th scope="col"><span className="prp-sr-only">Veiksmas</span></th></tr></thead><tbody>
        {profile.filters.map((filter,index)=><tr key={index}><td><select aria-label={`Filtras ${index+1}: laukas`} value={filter.key} onChange={e=>patchFilter(index,{key:e.target.value})}>{PARTY_REGISTRY_COLUMNS.map(c=><option key={c.key} value={c.key}>{c.label}</option>)}</select></td><td>
         <select aria-label={`Filtras ${index+1}: sąlyga`} value={filter.operator} onChange={e=>patchFilter(index,{operator:e.target.value})}>{PARTY_REGISTRY_FILTER_OPERATORS.filter(o=>filter.key!=='trusted'||o.key==='eq'||emptyOperator(o.key)||o.key===filter.operator).map(o=><option key={o.key} value={o.key}>{o.label}</option>)}</select>
        </td><td>{emptyOperator(filter.operator)?<span className="prp-no-value">Reikšmės nereikia</span>:filter.key==='trusted'?<select aria-label={`Filtras ${index+1}: reikšmė`} value={filter.value} onChange={e=>patchFilter(index,{value:e.target.value})}><option value="true">Taip</option><option value="false">Ne</option></select>:<input aria-label={`Filtras ${index+1}: reikšmė`} value={filter.value} maxLength={150} onChange={e=>patchFilter(index,{value:e.target.value})}/>}</td><td><button type="button" aria-label={`Filtras ${index+1}: pašalinti`} onClick={()=>editProfile(p=>({...p,filters:p.filters.filter((_,i)=>i!==index)}))}>×</button></td></tr>)}
       </tbody></table>
       {!profile.filters.length&&<p className="prp-empty">Papildomų filtravimo sąlygų nėra.</p>}
       <button type="button" disabled={profile.filters.length>=18} onClick={()=>editProfile(p=>({...p,filters:[...p.filters,{key:'name',operator:'contains',value:''}]}))}>Pridėti filtrą</button><span className="prp-limit">{profile.filters.length} / 18</span>
      </>}
      {tab==='ordering'&&<>
       {renderOrdering('sort','Rūšiavimas')}
       {renderOrdering('group','Grupavimas')}
       <p className="prp-help">Rūšiavimas ir grupavimo tvarka taikomi visam registrui. Grupėje rodomas įrašų skaičius apima tik atidarytą puslapį.</p>
      </>}
     </div>
    </section>
   </fieldset>
  </FieldDialog>
  {confirmation}
 </>;
}
