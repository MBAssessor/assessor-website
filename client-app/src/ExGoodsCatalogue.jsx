import React,{useEffect,useRef,useState} from 'react';
import {useAuth} from './auth';
import {apiGet,apiPost,apiPatch} from './api';
import FieldDialog from './FieldDialog';
import GoodsCatalogueImport from './GoodsCatalogueImport';
import {applyGoodsCatalogue,goodsCataloguePreview} from './exGoodsCatalogue';
import './ExGoodsCatalogue.css';
const URL='/api/reference-data/goods-catalogue';
const empty=()=>({source_code:'',description1:'',description2:'',description3:'',logic_warning:'',active:true,version:0});
function editable(row){const base=empty();for(const key of Object.keys(base))if(row?.[key]!==undefined)base[key]=row[key];return base}

export default function ExGoodsCatalogue({ctx,onClose}){
 const {me}=useAuth(),[initial]=useState(ctx.tree),[path]=useState(ctx.projection.p.goods);
 const latest=useRef(ctx),alive=useRef(true);latest.current=ctx;
 useEffect(()=>{alive.current=true;return()=>{alive.current=false}},[]);
 const [q,setQ]=useState(''),[offset,setOffset]=useState(0),[inactive,setInactive]=useState(false),[allClients,setAllClients]=useState(false),[rev,setRev]=useState(0);
 const [result,setResult]=useState(null),[selected,setSelected]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
 const [editing,setEditing]=useState(null),[form,setForm]=useState(empty),[importing,setImporting]=useState(false);
 const [changeCode,setChangeCode]=useState(true),[changeDescription,setChangeDescription]=useState(true);
 const targetClientId=Number(me?.client_id),isAdmin=String(me?.role_name||'').toLowerCase()==='admin';
 const readOnly=Boolean(ctx.readOnly),canManage=!readOnly&&!allClients;
 function close(){alive.current=false;onClose()}
 useEffect(()=>{
  const controller=new AbortController();setResult(null);setSelected(null);setError('');
  const timer=setTimeout(()=>apiGet(URL+'?'+new URLSearchParams({q,offset,include_inactive:String(inactive),all_clients:String(allClients)}),{signal:controller.signal}).then(data=>{if(alive.current&&!controller.signal.aborted)setResult(data)}).catch(e=>{if(alive.current&&!controller.signal.aborted)setError(e.message)}),150);
  return()=>{clearTimeout(timer);controller.abort()};
 },[q,offset,inactive,allClients,rev]);
 function pick(row){if(busy)return;setSelected(row);setChangeCode(true);setChangeDescription(true);setError('')}
 const options={targetClientId,changeCode,changeDescription,readOnly,conditions:ctx.conditions||[]};
 let preview=null,previewError='';
 if(selected){try{preview=goodsCataloguePreview(ctx.spec,initial,path,{...selected,code:selected.ex_code},options)}catch(e){previewError=e.message}}
 function edit(row){setEditing(row||{id:null});setForm(editable(row));setError('')}
 async function save(){setError('');setBusy(true);try{const data=editing.id?await apiPatch(URL+'/'+encodeURIComponent(editing.id),form):await apiPost(URL,form);if(alive.current){setEditing(null);setNotice('Katalogo įrašas išsaugotas.');setRev(r=>r+1)}}catch(e){if(alive.current)setError(e.message)}finally{if(alive.current)setBusy(false)}}
 async function apply(){
  if(!selected||readOnly||allClients)return;
  setError('');setBusy(true);
  try{
   const choice=await apiPost(URL+'/'+encodeURIComponent(selected.id)+'/selection',{version:selected.version,record_id:ctx.recordId||null});
   if(!alive.current)return;
   const current=latest.current;
   if(current.projection.p.goods!==path)throw new Error('Pasirinkta prekė pasikeitė. Atverkite katalogą iš naujo.');
   const next=applyGoodsCatalogue(current.spec,initial,current.tree,path,choice,{...options,readOnly:current.readOnly,conditions:current.conditions||[]});
   current.onChange(next);close();
  }catch(e){if(alive.current)setError(e.message)}finally{if(alive.current)setBusy(false)}
 }
 return <FieldDialog portal className="ex-goods-catalogue" title={editing?'Prekės katalogo kortelė':importing?'Prekių katalogo importas':'Mano prekės · kliento katalogas'} onClose={close} footer={<>{!editing&&!importing&&<button type="button" disabled={busy||readOnly||allClients||!selected||Boolean(previewError)} onClick={apply}>Taikyti pasirinktus laukus</button>}<button type="button" onClick={close}>Uždaryti</button></>}>
  {importing?<GoodsCatalogueImport onClose={()=>setImporting(false)} onDone={data=>{setImporting(false);setNotice('Įkelta: '+data.created+'.');setRev(r=>r+1)}}/>:editing?<section className="ex-goods-catalogue-card">
   <label>Šaltinio kodas (8 arba 10 skaitmenų)<input aria-label="Šaltinio kodas (8 arba 10 skaitmenų)" maxLength={10} value={form.source_code} disabled={busy||!canManage} onChange={e=>setForm(f=>({...f,source_code:e.target.value}))}/></label>
   {['description1','description2','description3'].map((key,i)=><label key={key}>Pavadinimo dalis {i+1}<textarea aria-label={'Pavadinimo dalis '+(i+1)} rows={2} maxLength={170} value={form[key]} disabled={busy||!canManage} onChange={e=>setForm(f=>({...f,[key]:e.target.value}))}/></label>)}
   <label>Pastaba loginei kontrolei<textarea aria-label="Pastaba loginei kontrolei" rows={3} maxLength={2000} value={form.logic_warning} disabled={busy||!canManage} onChange={e=>setForm(f=>({...f,logic_warning:e.target.value}))}/></label>
   <label><input type="checkbox" checked={form.active} disabled={busy||!canManage} onChange={e=>setForm(f=>({...f,active:e.target.checked}))}/>Aktyvus</label>
   <p className="ex-goods-catalogue-full">Pilnas aprašas ({(form.description1+form.description2+form.description3).length}/510): {form.description1+form.description2+form.description3}</p>
   <p>Dalys sujungiamos be įterptų tarpų. EX kodui naudojami pirmi 8 skaitmenys; visas šaltinio kodas lieka kataloge.</p>
   <button type="button" disabled={busy||!canManage} onClick={save}>Išsaugoti kortelę</button><button type="button" disabled={busy} onClick={()=>{setEditing(null);setError('')}}>Nutraukti</button>
  </section>:<section>
   <div className="ex-goods-catalogue-toolbar"><button type="button" disabled={busy||!canManage} onClick={()=>edit(null)}>Naujas</button><button type="button" disabled={busy||!canManage||!selected} onClick={()=>edit(selected)}>Redaguoti</button><button type="button" disabled={busy||!canManage} onClick={()=>setImporting(true)}>Importuoti CSV / XLSX</button><button type="button" disabled={busy} onClick={()=>setRev(r=>r+1)}>Atnaujinti</button>
    <label>Paieška<input value={q} maxLength={150} disabled={busy} onChange={e=>{setQ(e.target.value);setOffset(0)}} placeholder="Kodas arba pavadinimas"/></label>
    <label><input type="checkbox" checked={inactive} disabled={busy} onChange={e=>{setInactive(e.target.checked);setOffset(0)}}/>Neaktyvūs</label>
   </div>
   {isAdmin&&<label><input type="checkbox" checked={allClients} disabled={busy} onChange={e=>{setAllClients(e.target.checked);setOffset(0)}}/>Visos klientų aplinkos (tik peržiūra)</label>}
   <p>Katalogo pasirinkimas leidžia taikyti tik kodą ir aprašą. Tai asmeninių prekių įrašai; kodo galiojimą tikrinkite KN/TARIC.</p>
   {!result&&!error&&<p role="status">Skaitomas katalogas…</p>}
   {result&&<><div className="ex-goods-catalogue-grid"><table><thead><tr>{allClients&&<th>Kliento aplinka</th>}<th>Kodas</th><th>Pavadinimas</th><th>Būsena</th></tr></thead><tbody>{result.items.map(row=><tr key={row.id} tabIndex={0} aria-selected={selected?.id===row.id} onClick={()=>pick(row)} onFocus={()=>pick(row)} onKeyDown={e=>{if(e.key==='Enter'){e.preventDefault();pick(row)}}}>{allClients&&<td>{row.client_name} · {row.client_id}</td>}<td>{row.source_code}</td><td>{row.description}</td><td>{row.active?'Aktyvus':'Neaktyvus'}</td></tr>)}</tbody></table></div>{!result.items.length&&<p>Įrašų nerasta. Sukurkite kortelę arba importuokite failą.</p>}<div className="ex-goods-catalogue-toolbar"><button type="button" disabled={!offset||busy} onClick={()=>setOffset(v=>Math.max(0,v-100))}>Ankstesni</button><span>{result.items.length?`${offset+1}–${offset+result.items.length}`:'0'}</span><button type="button" disabled={!result.has_more||busy} onClick={()=>setOffset(v=>v+100)}>Kiti</button></div></>}
   {selected&&<div className="ex-goods-catalogue-preview"><h4>Pasirinkto įrašo peržiūra</h4><p className="ex-goods-catalogue-full">{selected.source_code} · {selected.description}</p>{selected.logic_warning&&<p role="note">{selected.logic_warning}</p>}
    {!allClients&&<><label><input type="checkbox" checked={changeCode} disabled={readOnly||busy} onChange={e=>setChangeCode(e.target.checked)}/>Taikyti 33 kodą</label><label><input type="checkbox" checked={changeDescription} disabled={readOnly||busy} onChange={e=>setChangeDescription(e.target.checked)}/>Taikyti 31 aprašą</label></>}
    {preview&&<><p>33 kodas: {preview.codeBefore||'tuščia'} → {preview.codeAfter||'tuščia'}</p><div className="ex-goods-catalogue-diff"><div><b>Dabartinis aprašas</b><p>{preview.descriptionBefore||'tuščia'}</p></div><div><b>Aprašas po pasirinkimo</b><p>{preview.descriptionAfter||'tuščia'}</p></div></div></>}
    {previewError&&!allClients&&<p role="alert">{previewError}</p>}
   </div>}
  </section>}
  {error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}
 </FieldDialog>;
}
