import ExporterQuickApproval from './ExporterQuickApproval';
import PartyImport from './PartyImport';
import React,{useEffect,useRef,useState} from 'react';
import {useAuth} from './auth';
import {apiGet} from './api';
import PartyCard,{registryNames} from './PartyCard';
import PartyRegistryProfiles from './PartyRegistryProfiles.jsx';
import {useDiscardConfirmation} from './DiscardChangesDialog';
import {PARTY_REGISTRY_COLUMNS as columns,activeRegistryProfile,selectProfile,updateProfile,partyRegistryCell as cell,partyRegistryView,registryProfileScopeKey,readRegistryProfiles,saveRegistryProfiles,defaultRegistryProfilesState} from './partyRegistryProfiles';
import './PartyRegistryView.css';

function readSettings(scope){try{return readRegistryProfiles(window.localStorage,scope)}catch(e){return {state:defaultRegistryProfilesState(),raw:undefined,canSave:false,error:e.message,status:'unavailable'}}}
const labels=Object.fromEntries(columns.map(c=>[c.key,c.label]));
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
export default function PartyRegistry({initialKind='lt',onSelect,onGuard}){
 const {me}=useAuth(),[kind,setKind]=useState(initialKind),[allClients,setAllClients]=useState(false);
 if(!me?.id||(!me?.client_id&&!allClients))return <p role="status">Įkeliama naudotojo aplinka.</p>;
 const scope={clientId:me.client_id,userId:me.id,registryKind:kind,adminScope:allClients};
 return <RegistryView key={registryProfileScopeKey(scope)} scope={scope} isAdmin={String(me.role_name||'').toLowerCase()==='admin'} setKind={setKind} setAllClients={setAllClients} onSelect={onSelect} onGuard={onGuard}/>;
}
function RegistryView({scope,isAdmin,setKind,setAllClients,onSelect,onGuard}){
 const {registryKind:kind,adminScope:allClients}=scope;
 const [stored,setStored]=useState(()=>readSettings(scope)),[profiles,setProfiles]=useState(()=>stored.state),[stale,setStale]=useState(false);
 const [importing,setImporting]=useState(false),[viewing,setViewing]=useState(null),[edit,setEdit]=useState(null),[settings,setSettings]=useState(false),[childGuard,setChildGuard]=useState({dirty:false,busy:false});
 const savedSelection=useRef(null),[savedChoice,setSavedChoice]=useState(null),[approval,setApproval]=useState(null),[approvalGuard,setApprovalGuard]=useState({dirty:false,busy:false,pending:false});
 const [q,setQ]=useState(''),[offset,setOffset]=useState(0),[data,setData]=useState(null),[selected,setSelected]=useState(null),[error,setError]=useState(''),[notice,setNotice]=useState(''),[rev,setRev]=useState(0),[inactive,setInactive]=useState(false);
 const profile=activeRegistryProfile(profiles),dirty=!same(profiles,stored.state),childBusy=Boolean(childGuard.busy||childGuard.pending||approvalGuard.busy||approvalGuard.pending),scopeKey=registryProfileScopeKey(scope),action=useRef(()=>{});
 const {requestClose,confirmation}=useDiscardConfirmation({dirty:dirty||childGuard.dirty,busy:childBusy,onClose:()=>action.current(),message:'Yra neišsaugotų pakeitimų. Atmesti juos ir tęsti?'});
 const leave=fn=>{action.current=fn;requestClose()};
 useEffect(()=>{onGuard?.({dirty:dirty||childGuard.dirty,busy:childBusy,pending:Boolean(childGuard.pending||approvalGuard.pending)});return()=>onGuard?.({dirty:false,busy:false,pending:false})},[dirty,childGuard.dirty,childBusy,childGuard.pending,approvalGuard.pending,onGuard]);
 useEffect(()=>{const changed=e=>{if(e.key===scopeKey||e.key===null)setStale(true)};window.addEventListener('storage',changed);return()=>window.removeEventListener('storage',changed)},[scopeKey]);
 const query=JSON.stringify({q,registry_kind:kind,offset,include_inactive:String(inactive),all_clients:String(allClients),filters:JSON.stringify(profile.filters),sort:JSON.stringify(profile.sort),group:JSON.stringify(profile.group)});
 useEffect(()=>{let alive=true;setData(null);setSelected(null);setError('');const timer=setTimeout(()=>apiGet('/api/reference-data/parties?'+new URLSearchParams(JSON.parse(query))).then(result=>{if(alive){setData(result);if(savedSelection.current){const wanted=savedSelection.current;setSelected(result.items.find(p=>p.id===wanted.id&&p.version>=wanted.version)||null);savedSelection.current=null;}}}).catch(e=>{if(alive)setError(e.message)}),200);return()=>{alive=false;clearTimeout(timer)}},[query,rev]);
 const change=next=>{setProfiles(next);setOffset(0);setNotice('')};
 const update=next=>{try{change(updateProfile(profiles,next));setError('')}catch(e){setError(e.message)}};
 const save=(next=profiles)=>{try{if(stale||!stored.canSave)throw new Error('Pirmiausia iš naujo įkelkite profilių nustatymus.');const result=saveRegistryProfiles(window.localStorage,scope,next,{expectedRaw:stored.raw});setStored(result);setProfiles(result.state);setNotice('Profiliai išsaugoti šioje naršyklėje.');setError('');return true}catch(e){setError(e.message);setStale(true);return false}};
 const reload=()=>leave(()=>{const result=readSettings(scope);setStored(result);setProfiles(result.state);setStale(false);setOffset(0);setNotice('Nustatymai įkelti iš naujo.')});
 const eligibleExporter=p=>!allClients&&p?.client_id===scope.clientId&&p.active&&['lt','foreign'].includes(p.registry_kind)&&['sender','both'].includes(p.role);
 const editParty=p=>leave(()=>{setApproval(null);setEdit(p)});
 const choose=p=>{if(childBusy)return;allClients?setViewing(p):onSelect?leave(()=>onSelect(p)):editParty(p)};
 async function refreshApproval(updated){
  if(!approval||updated.id!==approval.id||updated.client_id!==scope.clientId)throw Error('Pasikeitė organizacijos patvirtinimo aplinka.');
  const result=await apiGet('/api/reference-data/parties?'+new URLSearchParams({q:(updated.eori||updated.name).slice(0,150),include_inactive:'true'}));
  const exact=result.items.filter(p=>p.id===updated.id&&p.client_id===updated.client_id&&p.version===updated.version);
  if(exact.length!==1)throw Error('Archyvo kortelė pasikeitė. Atnaujinkite jos patikrą.');
  setApproval(exact[0]);setSelected(exact[0]);return exact[0];
 }
 const approvalDone=full=>{setApproval(full);setSelected(full);setNotice(full.name+' duomenys patvirtinti. Deklaracija nepasirinkta ir muitinei nesiųsta.');};
 // Card Save has already been acknowledged. Clear only its obsolete guard;
 // modified registry profiles still require the existing discard decision.
 const afterCardSaved=party=>{
  setEdit(null);setChildGuard({dirty:false,busy:false});setError('');
  const identifiable=typeof party?.id==='string'&&party.id&&Number.isInteger(party.version);
  savedSelection.current=identifiable?party:null;setSelected(identifiable?party:null);setRev(v=>v+1);
  setNotice((party?.name||'Įrašas')+' išsaugota.'+(!party?.active?' Įrašas neaktyvus; jo pasirinkti negalima.':''));
  if(onSelect&&identifiable&&party.active)setSavedChoice(party);
  else if(!onSelect&&identifiable&&eligibleExporter(party))setApproval(party);
 };
 useEffect(()=>{
  if(!savedChoice||edit||childBusy||childGuard.dirty)return;
  leave(()=>onSelect?.(savedChoice));setSavedChoice(null);
 },[savedChoice,edit,childBusy,childGuard.dirty]);
 const quickFilter=(key,value)=>{const operator=key==='trusted'?'eq':'contains',filters=profile.filters.filter(f=>f.key!==key||f.operator!==operator);if(value)filters.push({key,operator,value});update({...profile,filters})};
 const sortColumn=key=>{const current=profile.sort.find(s=>s.key===key);update({...profile,sort:current?.direction==='desc'?[]:[{key,direction:current?'desc':'asc'}]})};
 if(importing)return <>{confirmation}<PartyImport kind={kind} onGuard={setChildGuard} onClose={()=>setImporting(false)} onDone={()=>{setImporting(false);setRev(v=>v+1)}}/></>;
 if(viewing)return <><p>Aplinka ID {viewing.client_id} — visa kortelė, tik peržiūra</p><button type="button" onClick={()=>setViewing(null)}>Grįžti į sąrašą</button><PartyCard readOnly initialValues={viewing} onCancel={()=>setViewing(null)}/></>;
 if(edit)return <>{confirmation}<PartyCard initialValues={edit} onGuard={setChildGuard} onCancel={()=>setEdit(null)} saveLabel={onSelect?'Išsaugoti ir pasirinkti':'Išsaugoti'} onSaved={afterCardSaved}/></>;
 const visible=profile.columns,view=data?partyRegistryView(data.items,profile):null,colspan=visible.length+(allClients?1:0);
 const row=p=><tr tabIndex={childBusy?-1:0} key={p.id} aria-selected={selected?.id===p.id} onClick={()=>{if(!childBusy)setSelected(p)}} onKeyDown={e=>{if(!childBusy&&e.key==='Enter'){e.preventDefault();setSelected(p)}}} onDoubleClick={()=>{if(p.active||allClients)choose(p)}}>{allClients&&<td>{p.client_id}</td>}{visible.map(c=><td key={c.key} style={{whiteSpace:c.wrap?'normal':'nowrap'}} title={cell(p,c.key)}>{cell(p,c.key)||'—'}</td>)}</tr>;
 const groups=(items,depth=0)=>items.flatMap((g,index)=>[<tr className="registry-group" key={'group:'+JSON.stringify(g.path)+':'+index}><th colSpan={colspan} style={{paddingLeft:8+depth*18}}>{labels[g.key]}: {g.label} <small>({g.count} šiame puslapyje)</small></th></tr>,...(g.children.length?groups(g.children,depth+1):g.rows.map(row))]);
 return <section className="party-registry-view" aria-label="Bendri dalyvių registrai">
 {confirmation}
 {!onSelect&&approval&&eligibleExporter(approval)&&<ExporterQuickApproval key={approval.id} partyId={approval.id} selectAfterConfirm={false} onUpdated={refreshApproval} onChoose={approvalDone} onAdvanced={()=>editParty(approval)} onGuard={setApprovalGuard}/>}
 <fieldset disabled={childBusy} style={{border:0,padding:0,margin:0,minWidth:0}}>
 <div className="registry-tabs">{Object.entries(registryNames).map(([key,label])=><button type="button" key={key} aria-pressed={kind===key} onClick={()=>{if(key!==kind)leave(()=>setKind(key))}}>{label}</button>)}</div>
 <div className="registry-toolbar"><button type="button" disabled={!selected||(!selected.active&&!allClients)} onClick={()=>choose(selected)}>Pasirinkti</button><button type="button" disabled={allClients} onClick={()=>editParty({registry_kind:kind})}>Naujas</button><button type="button" disabled={!selected||allClients} onClick={()=>editParty(selected)}>Redaguoti</button><button type="button" disabled={allClients} onClick={()=>leave(()=>{setApproval(null);setImporting(true)})}>Importuoti failą</button>{!onSelect&&<button type="button" disabled={!eligibleExporter(selected)} onClick={()=>setApproval(selected)}>Patvirtinti eksportuotojo duomenis</button>}<button type="button" onClick={()=>setRev(v=>v+1)}>Atnaujinti</button><label>Profilis: <select aria-label="Registro profilis" value={profiles.selectedId} onChange={e=>change(selectProfile(profiles,e.target.value))}>{profiles.profiles.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select>{dirty?' *':''}</label><button type="button" disabled={!stored.canSave||stale} onClick={()=>save()}>Išsaugoti profilį</button><button type="button" onClick={()=>setSettings(true)}>Profiliai…</button></div>
 <div className="registry-toolbar registry-search"><input aria-label="Registro paieška" placeholder="Pavadinimas arba EORI" maxLength={150} value={q} onChange={e=>{setQ(e.target.value);setOffset(0)}}/><label><input type="checkbox" checked={inactive} onChange={e=>{setInactive(e.target.checked);setOffset(0)}}/>Neaktyvūs</label><button type="button" disabled={!profile.filters.length&&!q} onClick={()=>{update({...profile,filters:[]});setQ('')}}>Išvalyti filtrus</button><button type="button" onClick={()=>setSettings(true)}>Profilio filtrai: {profile.filters.length}</button></div>
 {!onSelect&&isAdmin&&<label className="registry-check"><input type="checkbox" checked={allClients} onChange={e=>{const checked=e.target.checked;leave(()=>setAllClients(checked))}}/>Administratorius: visos klientų aplinkos (tik peržiūra)</label>}
 <p className="registry-profile-note">Profiliai saugomi šioje naršyklėje, atskirai pagal naudotoją, kliento aplinką ir registrą. Stulpelių filtrai išsaugomi kartu su profiliu.</p>
 {(stale||!stored.canSave)&&<p role="alert">{stale?'Nustatymai pasikeitė kitame lange.':stored.error} <button type="button" onClick={reload}>Įkelti nustatymus iš naujo</button></p>}
 {notice&&<p role="status">{notice}</p>}{error&&<p role="alert">{error}</p>}{!data&&!error&&<p role="status">Įkeliamas registras.</p>}
 <div className="registry-grid"><table style={{width:visible.reduce((sum,c)=>sum+(c.auto?150:c.width),allClients?100:0),minWidth:visible.some(c=>c.auto)?'100%':0}}><colgroup>{allClients&&<col style={{width:100}}/>}{visible.map(c=><col key={c.key} style={c.auto?{}:{width:c.width}}/>)}</colgroup><thead><tr>{allClients&&<th>Aplinka ID</th>}{visible.map(c=><th key={c.key} aria-sort={profile.sort[0]?.key===c.key?(profile.sort[0].direction==='asc'?'ascending':'descending'):'none'}><button type="button" onClick={()=>sortColumn(c.key)} title="Rūšiuoti: didėjančiai, mažėjančiai, numatyta tvarka">{labels[c.key]} {profile.sort.find(s=>s.key===c.key)?.direction==='asc'?'↑':profile.sort.find(s=>s.key===c.key)?.direction==='desc'?'↓':''}</button></th>)}</tr><tr className="registry-quick-filters">{allClients&&<th/>}{visible.map(c=>{const value=profile.filters.find(f=>f.key===c.key&&f.operator===(c.key==='trusted'?'eq':'contains'))?.value||'';return <th key={c.key}>{c.key==='trusted'?<select aria-label={'Filtras: '+labels[c.key]} value={value} onChange={e=>quickFilter(c.key,e.target.value)}><option value="">Visi</option><option value="true">Taip</option><option value="false">Ne</option></select>:<input aria-label={'Filtras: '+labels[c.key]} value={value} maxLength={150} onChange={e=>quickFilter(c.key,e.target.value)}/>}</th>})}</tr></thead><tbody>{view&&(view.groups.length?groups(view.groups):view.rows.map(row))}</tbody></table></div>
 {data&&<>{!data.items.length&&<p>Įrašų nerasta.</p>}<div className="registry-toolbar registry-pager"><button type="button" disabled={!offset} onClick={()=>setOffset(Math.max(0,offset-100))}>Ankstesni</button><span>{data.items.length?offset+1:0}–{offset+data.items.length}{Number.isInteger(data.total)?' iš '+data.total:''}</span><button type="button" disabled={!data.has_more} onClick={()=>setOffset(offset+100)}>Kiti</button>{profile.group.length>0&&<span>Grupės gali tęstis kitame puslapyje.</span>}</div></>}
 {settings&&<PartyRegistryProfiles initialState={profiles} canSave={stored.canSave&&!stale} onGuard={setChildGuard} onClose={()=>setSettings(false)} onApply={change} onSave={next=>{if(save(next)){setOffset(0);setSettings(false)}else throw new Error('Nepavyko išsaugoti profilio. Uždarykite langą ir patikrinkite nustatymų būseną.')}}/>}
 </fieldset>
 </section>;
}
