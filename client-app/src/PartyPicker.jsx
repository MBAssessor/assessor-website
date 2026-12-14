import ExporterQuickApproval from './ExporterQuickApproval';
import {useDiscardConfirmation} from './DiscardChangesDialog';
import React,{useEffect,useRef,useState} from 'react';
import {apiGet} from './api';
import FieldDialog from './FieldDialog';
import PartyRegistry from './PartyRegistry';
import {applyParty} from './partyApplication';
import ExporterApproval from './ExporterApproval.jsx';
import {capturePartyPickerContext,partyPickerProblem,commitPartyPickerChoice} from './partyPickerGuard';
export {applyParty} from './partyApplication';

function PartySelection({schema,node,onApply,onGuard,initialKind}){
 const [advanced,setAdvanced]=useState(false);
 const [exporterApproved,setExporterApproved]=useState(false),[exporterGuard,setExporterGuard]=useState({dirty:false,busy:false,pending:false});
 const isExporter=schema.tag==='Exporter';
 const guard=value=>{setExporterGuard(value);onGuard(value);};
 async function refreshExporter(updated){
  const response=await apiGet('/api/reference-data/parties?'+new URLSearchParams({q:(updated.eori||updated.name).slice(0,150),include_inactive:'true'}));
  const fresh=response?.items?.find(row=>row.id===updated.id&&row.client_id===updated.client_id&&row.version===updated.version);
  if(!fresh)throw Error('Archyvo kortelė pasikeitė. Patikrinkite jos aktualią versiją.');
  setParty(fresh);return fresh;
 }
 const [party,setParty]=useState(null),[clearEmpty,setClearEmpty]=useState(true);const preview=party?applyParty(schema,node,party,{clearEmpty,replaceContacts:clearEmpty}):null;
 if(!preview)return <PartyRegistry initialKind={initialKind} onGuard={onGuard} onSelect={setParty}/>;
 return <section aria-label="Siūlomi rekvizitų pakeitimai"><h4>{party.name} {party.details?.representative_name}</h4>
 {isExporter&&(advanced?<ExporterApproval key={party.id} partyId={party.id} onUpdated={refreshExporter} onReady={setExporterApproved} onGuard={guard}/>:<ExporterQuickApproval key={party.id} partyId={party.id} onUpdated={refreshExporter} onChoose={fresh=>onApply(applyParty(schema,node,fresh,{clearEmpty,replaceContacts:clearEmpty}).next)} onAdvanced={()=>setAdvanced(true)} onGuard={guard}/>)}
 <p>Visa pasirinktos kortelės kopija išliks šiame blanke. Pranešimo laukai užpildomi pagal taikomas sąlygas; kai pakanka EORI, pavadinimas ir adresas rodomi iš kortelės kopijos.</p>
 <details open={Boolean(node.children?.find(c=>c.tag==='identificationNumber')?.text&&node.children.find(c=>c.tag==='identificationNumber').text!==party.eori)}><summary>Keičiami duomenys ({preview.changes.length})</summary><label><input type="checkbox" checked={clearEmpty} onChange={e=>setClearEmpty(e.target.checked)}/>Pakeisti ankstesnius rekvizitus ir kontaktus, išvalant pasirinktoje kortelėje tuščius laukus</label>
 {!clearEmpty&&<p role="status">Neužpildyti rekvizitai ir papildomi kontaktai liks iš ankstesnio blanko. Patikrinkite, ar jie priklauso pasirinktai organizacijai.</p>}
 <div className="customs-party-table"><table><thead><tr><th>Laukas</th><th>Dabar</th><th>Bus įrašyta</th></tr></thead><tbody>{preview.changes.map((c,i)=><tr key={c.path+i}><td>{c.label}</td><td>{c.old||'Neužpildyta'}</td><td>{c.value||'Išvaloma'}</td></tr>)}</tbody></table></div></details>
 {isExporter&&advanced&&!exporterApproved&&<p role="status">Eksportuotojas dar nepatvirtintas. Išsaugokite archyvo duomenis ir MT sutartį, tada patvirtinkite atskiru veiksmu.</p>}
 {(!isExporter||advanced)&&<button type="button" disabled={isExporter?!exporterApproved||exporterGuard.dirty||exporterGuard.busy||exporterGuard.pending:!preview.changes.length&&!preview.snapshotChanged} onClick={()=>onApply(preview.next)}>Pasirinkti šią įmonę</button>} <button type="button" disabled={isExporter&&(exporterGuard.dirty||exporterGuard.busy||exporterGuard.pending)} onClick={()=>{setParty(null);setExporterApproved(false);setAdvanced(false);}}>Grįžti į sąrašą</button>
 </section>;
}
function RegistryIdentity({node,revision}){
 const eori=(node.children?.find(c=>c.tag==='identificationNumber')?.text||'').trim();
 const [result,setResult]=useState(null),[error,setError]=useState('');
 useEffect(()=>{
  let alive=true;setResult(null);setError('');
  if(!eori)return;
  const timer=setTimeout(()=>apiGet('/api/reference-data/parties?'+new URLSearchParams({q:eori,include_inactive:'true'})).then(d=>{
   if(alive)setResult({eori,items:d.items.filter(p=>(p.eori||'').trim().toLowerCase()===eori.toLowerCase())});
  }).catch(()=>{if(alive)setError(eori)}),250);
  return()=>{alive=false;clearTimeout(timer)};
 },[eori,revision]);
 if(!eori)return null;
 if(error===eori)return <p role="status">Nepavyko patikrinti organizacijos registre.</p>;
 if(result?.eori!==eori)return <p role="status">Tikrinama organizacija registre…</p>;
 if(result.items.length>1)return <p role="status">Registre yra keli įrašai šiuo numeriu. Patikslinkite organizacijų registrą.</p>;
 const party=result.items[0];
 return <p role="status">{party?<>Registre: <strong>{party.name}</strong>{!party.active&&' (neaktyvus įrašas)'}<br/><small>Dabartinis registro pavadinimas; deklaracijos duomenų nekeičia.</small></>:<>Organizacijos šiuo numeriu registre nerasta.</>}</p>;
}
export default function PartyPicker({schema,node,onChange,readOnly=false,kinds=['lt','foreign','representative'],showIdentity=true,contextKey}){
 const [open,setOpen]=useState(false),[kind,setKind]=useState('lt'),[guard,setGuard]=useState({dirty:false,busy:false}),[opened,setOpened]=useState(null),[error,setError]=useState('');
 const current={schema,node,readOnly,contextKey},latest=useRef(current),callback=useRef(onChange),content=useRef(null);latest.current=current;callback.current=onChange;
 const problem=open?partyPickerProblem(opened?.context,current):'';
 useEffect(()=>{if(content.current)content.current.inert=Boolean(problem)},[problem,open]);
 const block=e=>{if(problem){e.preventDefault();e.stopPropagation()}};
 function show(k){if(latest.current.readOnly)return;setOpened({context:capturePartyPickerContext(latest.current),schema:structuredClone(schema),node:structuredClone(node)});setKind(k);setError('');setOpen(true)}
 function apply(value){try{commitPartyPickerChoice(opened?.context,latest.current,value,callback.current);setOpen(false)}catch(e){setError(e.message)}}
 const {requestClose:close,confirmation}=useDiscardConfirmation({...guard,busy:guard.busy||guard.pending,onClose:()=>setOpen(false)});
 return <div className="customs-party-picker">{confirmation}{showIdentity&&!schema.children.some(c=>c.tag==='name')&&<RegistryIdentity node={node} revision={open}/>}{!readOnly&&[['lt','LT'],['foreign','UŽ'],['representative','Atst.']].filter(([k])=>kinds.includes(k)).map(([k,label])=><button key={k} className="party-registry-open" type="button" aria-haspopup="dialog" aria-label={schema.label+' – '+({lt:'Lietuvos ūkio subjektai',foreign:'Užsienio ūkio subjektai',representative:'Muitinės tarpininkų atstovai'}[k])} onClick={()=>show(k)}>{label}</button>)}
 {open&&<FieldDialog portal title={opened.schema.label+' – organizacijų registras'} className="customs-party-dialog" onClose={close}>
  {(problem||error)&&<p role="alert">{problem||error}</p>}
  <fieldset ref={content} disabled={Boolean(problem)} style={{border:0,margin:0,padding:0,minWidth:0}} onClickCapture={block} onDoubleClickCapture={block} onChangeCapture={block} onKeyDownCapture={block} onSubmitCapture={block}>
   <PartySelection initialKind={kind} onGuard={setGuard} schema={opened.schema} node={opened.node} onApply={apply}/>
  </fieldset>
 </FieldDialog>}
 </div>;
}
