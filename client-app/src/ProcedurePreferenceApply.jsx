import React,{useEffect,useRef,useState} from 'react';
import {apiGet} from './api';
import FieldDialog from './FieldDialog';
import {applyProcedurePreference,procedureKey} from './procedurePreferences';
const fieldLabels={declarationType:'Deklaracijos tipas',additionalDeclarationType:'Papildomas deklaracijos tipas',requestedProcedure:'Prašoma procedūra · L37 pirmas kodas',previousProcedure:'Ankstesnė procedūra · L37 antras kodas'};

export default function ProcedurePreferenceApply({tree,spec,isNewBlank,readOnly,busy,onApply}){
 const [preferences,setPreferences]=useState(null),[error,setError]=useState(''),[chosen,setChosen]=useState(''),[preview,setPreview]=useState(null);
 const live=useRef(null);live.current={tree,spec,isNewBlank,readOnly,busy};
 useEffect(()=>{if(!isNewBlank||readOnly||spec.id!=='ex-ie515-3.10')return;let active=true;apiGet('/api/declaration-preferences/me').then(d=>{if(active)setPreferences(d)}).catch(e=>{if(active)setError(e.message)});return()=>{active=false}},[spec.id,isNewBlank,readOnly]);
 if(!isNewBlank||readOnly||spec.id!=='ex-ie515-3.10')return null;
 const entries=preferences?.settings.entries||[],entry=entries.find(e=>procedureKey(e)===chosen);
 function prepare(){
  if(!entry||busy)return;const result=applyProcedurePreference(tree,spec,entry,{isNewBlank,readOnly,busy});
  if(!result.ok){setError(result.error);return}setError('');setPreview({tree,spec,entry,result});
 }
 function confirm(){
  const current=live.current;
  if(!preview||current.tree!==preview.tree||current.spec!==preview.spec||!current.isNewBlank||current.readOnly||current.busy){setError('Dokumentas pasikeitė. Peržiūrėkite nuostatas iš naujo.');setPreview(null);return}
  const result=applyProcedurePreference(current.tree,current.spec,preview.entry,current);
  if(!result.ok){setError(result.error);setPreview(null);return}if(result.changed)onApply(result.tree);setPreview(null);
 }
 return <details open={preferences?.settings.ask_bd_type!==false||undefined} aria-label="Išsaugotų procedūros nuostatų taikymas">
  <summary>Procedūros nuostatos iš Pagrindinių parametrų</summary>
  <p>Pasirinkite konkrečios procedūros nuostatas ir peržiūrėkite jų taikymą naujam tuščiam dokumentui. Šis veiksmas nuostatų neišsaugo ir nekeičia jau užpildytų laukų.</p>
  {!preferences&&!error&&<p role="status">Įkeliamos jūsų nuostatos…</p>}
  {preferences?.settings.ask_bd_type===null&&<p>Klausimo kuriant naują dokumentą parinktis nesukonfigūruota.</p>}
  {preferences&&<p>{preferences.settings.ask_bd_type===false?'Klausimas išjungtas: šią pasirinkimo skiltį atveriate pats.':'Naujam dokumentui pasirinkimo skiltis atveriama.'} Jokios reikšmės savaime nepritaikomos.</p>}
  {preferences&&<><label>Išsaugota procedūra<select value={chosen} onChange={e=>{setChosen(e.target.value);setPreview(null)}}><option value="">Pasirinkite</option>{entries.map(e=><option key={procedureKey(e)} value={procedureKey(e)}>{e.key.declaration_type}/{e.key.additional_declaration_type} · {e.key.requested_procedure}/{e.key.previous_procedure}</option>)}</select></label>{' '}<button type="button" disabled={!entry||busy} onClick={prepare}>Peržiūrėti taikymą</button>{!entries.length&&<p>Šio tipo išsaugotų procedūros nuostatų nėra. Jas galite parengti Parametrai → Pagrindiniai parametrai.</p>}</>}
  {error&&<p role="alert">{error}</p>}
  {preview&&<FieldDialog title="Taikyti nuostatas naujam dokumentui?" closeLabel="Nutraukti" onClose={()=>setPreview(null)}>
   <table><thead><tr><th>Laukas</th><th>Dabar</th><th>Bus įrašyta</th></tr></thead><tbody>{preview.result.changes.map(c=><tr key={c.path}><td>{fieldLabels[c.path.split('/').at(-1).replace(/\[\d+\]/g,'')]||'Procedūros laukas'}</td><td>{c.from||'Neužpildyta'}</td><td>{c.to}</td></tr>)}</tbody></table>
   <p>Taikomas tik pasirinktas profilis ir tikslūs deklaracijos bei procedūros kodai. Bis/Snd ir nesusieti požymiai XML neįrašomi.</p>
   <button type="button" disabled={busy||tree!==preview.tree} onClick={confirm}>Taikyti šiam naujam dokumentui</button>
  </FieldDialog>}
 </details>;
}
