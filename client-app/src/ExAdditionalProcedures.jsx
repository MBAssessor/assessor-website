import React,{useEffect,useLayoutEffect,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import {paperField} from './paperBlankModel';
import catalog from './exAdditionalProcedureCodes.json';
import {additionalProcedureDate,additionalProcedureSlots,additionalProcedureState,additionalProcedureEditable,applyAdditionalProcedures} from './exAdditionalProcedures';
import './ExAdditionalProcedures.css';

const today=()=>{const d=new Date();return [d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-')};
function ProcedureEditor({ctx,initial,path,date,anchor,scale,onClose}){
 const dialog=useRef(null),[state]=useState(()=>additionalProcedureState(ctx.spec,initial,path,catalog,date));
 const [slots,setSlots]=useState(state.slots),[error,setError]=useState(''),[picker,setPicker]=useState(null),[query,setQuery]=useState(''),[reviewed,setReviewed]=useState(false),[reviewOpen,setReviewOpen]=useState(Boolean(state.extras.length||state.warnings.length));
 const [position,setPosition]=useState({left:4,top:4}),stale=initial!==ctx.tree||path!==ctx.projection.p.goods,locked=ctx.readOnly||stale;
 const needsReview=Boolean(state.extras.length||state.warnings.length),wide=picker!==null||reviewOpen;
 useLayoutEffect(()=>{
  const place=()=>{const w=(wide?440:210)*scale,h=Math.min((wide?440:150)*scale,window.innerHeight-8);setPosition({left:Math.max(4,Math.min(anchor.left,window.innerWidth-w-4)),top:Math.max(4,Math.min(anchor.top,window.innerHeight-h-4))})};
  place();window.addEventListener('resize',place);return()=>window.removeEventListener('resize',place);
 },[anchor,scale,wide]);
 useEffect(()=>{const d=dialog.current,opener=document.activeElement;d.showModal();return()=>{d.close();if(opener?.isConnected)opener.focus()}},[]);
 const condition=slot=>additionalProcedureEditable(ctx.conditions||[],path,state.indexes[slot],state.slots[slot]);
 function apply(){if(locked)return;try{const next=applyAdditionalProcedures(ctx.spec,initial,ctx.tree,path,slots,catalog,date,{readOnly:ctx.readOnly,reviewed,conditions:ctx.conditions||[]});if(next!==ctx.tree)ctx.onChange(next);onClose()}catch(e){setError(e.message)}}
 const choices=picker===null?[]:state.choices[picker==='national'?'national':'community'].filter(r=>(r.code+' '+r.description).toLocaleLowerCase('lt').includes(query.toLocaleLowerCase('lt')));
 const change=(slot,value)=>{setSlots(s=>({...s,[slot]:value.toUpperCase()}));setError('')};
 const fullData=()=>{onClose();ctx.open(path+'/AdditionalProcedure')};
 return createPortal(<dialog ref={dialog} className={'ex-additional-procedures'+(wide?' ex-additional-wide':'')} aria-label="37 · Papildomų procedūrų požymiai" style={{...position,transform:`scale(${scale})`,maxWidth:`calc((100vw - 8px) / ${scale})`,maxHeight:`calc((100vh - 8px) / ${scale})`}} onCancel={e=>{e.preventDefault();e.stopPropagation();onClose()}} onKeyDown={e=>{if(e.key==='Escape')e.stopPropagation();if(e.ctrlKey&&e.key==='Enter'){e.preventDefault();apply()}}}>
  <div className="ex-additional-native">
   {additionalProcedureSlots.map(([slot,label],index)=><React.Fragment key={slot}><label htmlFor={'ex-additional-'+slot} title={label} style={{top:[4,24,45][index]}}>{label}</label><span className="ex-additional-code" style={{top:[0,21,40][index]}}><input id={'ex-additional-'+slot} aria-label={'37 · '+label} title={condition(slot).reason||label} maxLength={3} value={slots[slot]} readOnly={locked} disabled={condition(slot).disabled} onChange={e=>change(slot,e.target.value)}/><button type="button" title={condition(slot).reason||label+' – žinynas'} aria-label={'37 · '+label+' – pasirinkti kodą'} aria-expanded={picker===slot} disabled={condition(slot).disabled} onClick={()=>{setPicker(picker===slot?null:slot);setQuery('')}}>↓</button></span></React.Fragment>)}
  </div>
  <div className="ex-additional-actions"><button type="button" disabled={locked||needsReview&&!reviewed} onClick={apply}>Pritaikyti</button><button type="button" onClick={onClose}>{ctx.readOnly?'Uždaryti':'Nutraukti'}</button></div>
  <div className="ex-additional-meta">Procedūra {state.requested||'…'}/{state.previous||'…'} · {date}<button type="button" aria-expanded={reviewOpen} onClick={()=>setReviewOpen(v=>!v)}>Visi kodai ({state.rows.length})</button></div>
  {stale&&<p role="alert">Deklaracija arba pasirinkta prekė pasikeitė. Uždarykite laukelį ir atverkite iš naujo.</p>}{error&&<p role="alert">{error}</p>}
  {picker!==null&&<section className="ex-additional-picker"><label>Paieška <input aria-label="37 · Ieškoti požymio" value={query} onChange={e=>setQuery(e.target.value)}/></label><div className="ex-additional-options"><table aria-label="37 · Galimi procedūros požymiai"><thead><tr><th>Kodas</th><th>Pavadinimas</th><th/></tr></thead><tbody>{choices.map(row=><tr key={row.code}><td>{row.code}</td><td>{row.description}</td><td><button type="button" disabled={locked||condition(picker).disabled||condition(picker).prohibited} onClick={()=>{change(picker,row.code);setPicker(null)}}>Pasirinkti</button></td></tr>)}</tbody></table>{!choices.length&&<p>Kodų nerasta. Patikrinkite prekės prašomą ir ankstesnę procedūrą, datą arba paiešką.</p>}</div><small>Žinyno kopija {catalog.source.snapshot_date}. {catalog.source.notice}</small></section>}
  {reviewOpen&&<section className="ex-additional-review"><strong>Visi esami prekės papildomų procedūrų kodai</strong><div className="ex-additional-options"><table aria-label="37 · Visi išsaugoti požymiai"><thead><tr><th>Eil.</th><th>Kodas</th><th>Duomenys</th></tr></thead><tbody>{state.rows.map((row,index)=>{const code=paperField(ctx.spec,initial,path+'/AdditionalProcedure['+(index+1)+']/additionalProcedure[1]').value,slot=additionalProcedureSlots.find(([key])=>state.indexes[key]===index),warning=state.warnings.find(w=>w.index===index);return <tr key={index}><td>{row.children.find(n=>n.tag==='sequenceNumber')?.text}</td><td>{code||'tuščia'}</td><td>{slot?slot[1]:'Papildoma eilutė – paliekama nepakeista'}{warning&&<span className="ex-additional-warning">{warning.reason}</span>}</td></tr>})}</tbody></table></div>
   {needsReview&&<label className="ex-additional-ack"><input type="checkbox" checked={reviewed} disabled={locked} onChange={e=>setReviewed(e.target.checked)}/>Peržiūrėjau visus kodus. Papildomas eilutes ir nekeičiamus kodus išsaugoti nepakeistus.</label>}
   <button type="button" onClick={fullData}>Atverti visų eilučių redagavimą</button><small>{catalog.source.notice}</small>
  </section>}
 </dialog>,document.body);
}

// The collapsed field occupies the existing 38×21 rectangle. Installed Avilda
// expands its three code rows to 210×65 logical pixels. Web Apply/Cancel and
// imported-row review are separate controls below that unchanged native area.
export default function ExAdditionalProcedures({ctx,scale=1.25}){
 const [opened,setOpened]=useState(null),[error,setError]=useState('');
 let summary='';
 try{const date=additionalProcedureDate(ctx.spec,ctx.tree,today());summary=additionalProcedureState(ctx.spec,ctx.tree,ctx.projection.p.goods,catalog,date).summary}catch{}
 function open(e){try{const path=ctx.projection.p.goods,date=additionalProcedureDate(ctx.spec,ctx.tree,today());additionalProcedureState(ctx.spec,ctx.tree,path,catalog,date);const r=e.currentTarget.getBoundingClientRect();setError('');setOpened({initial:ctx.tree,path,date,anchor:{left:r.left,top:r.top}})}catch(e){setError(e.message)}}
 return <><button type="button" className="ex-additional-summary" aria-label="37 · Išskleisti papildomų procedūrų požymius" aria-expanded={Boolean(opened)} title={error||'37 · Nacionalinis ir Bendrijos požymiai'} onClick={open}>{summary||'…'}{error&&' !'}</button>{error&&<span className="ex-additional-open-error" role="alert">{error}<button type="button" onClick={()=>{setError('');ctx.open(ctx.projection.p.goods+'/AdditionalProcedure')}}>Atverti duomenis</button></span>}{opened&&<ProcedureEditor ctx={ctx} {...opened} scale={scale} onClose={()=>setOpened(null)}/>}</>;
}
