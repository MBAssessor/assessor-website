import React,{useEffect,useRef,useState} from 'react';
import {apiPost} from './api';
const URL='/api/reference-data/goods-catalogue/import/';
export default function GoodsCatalogueImport({onClose,onDone}){
 const [file,setFile]=useState(null),[table,setTable]=useState(null),[mapping,setMapping]=useState({}),[namespace,setNamespace]=useState('spreadsheet');
 const [preview,setPreview]=useState(null),[selected,setSelected]=useState([]),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const alive=useRef(true);useEffect(()=>{alive.current=true;return()=>{alive.current=false}},[]);
 async function parse(picked,sheet=''){
  if(!picked)return;
  setError('');setBusy(true);setPreview(null);setTable(null);
  try{
   if(picked.size>512*1024)throw new Error('Failas viršija 512 KiB ribą. Padalinkite jį.');
   const content=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onerror=()=>reject(new Error('Failo nepavyko perskaityti.'));reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.readAsDataURL(picked)});
   const result=await apiPost(URL+'parse',{filename:picked.name,content,sheet});
   if(alive.current){setFile(picked);setTable(result);setMapping(result.mapping)}
  }catch(e){if(alive.current)setError(e.message)}finally{if(alive.current)setBusy(false)}
 }
 const payload=()=>({rows:table.rows,mapping,namespace});
 async function review(){setBusy(true);setError('');try{const result=await apiPost(URL+'preview',payload());if(alive.current){setPreview(result);setSelected(result.items.filter(r=>r.status==='new').map(r=>r.index))}}catch(e){if(alive.current)setError(e.message)}finally{if(alive.current)setBusy(false)}}
 async function commit(){setBusy(true);setError('');try{const result=await apiPost(URL+'commit',{...payload(),fingerprint:preview.fingerprint,selected});if(alive.current)onDone(result)}catch(e){if(alive.current){setError(e.message);setPreview(null)}}finally{if(alive.current)setBusy(false)}}
 return <section className="ex-goods-catalogue-import" aria-label="Prekių katalogo importas">
  <p>CSV arba XLSX, iki 512 KiB ir 500 prekių. Kodai pateikiami tekstu, kad išliktų pradiniai nuliai. Trys pavadinimo dalys sujungiamos tiksliai, neįterpiant tarpų.</p>
  <p>Šaltinio raktas leidžia aptikti pakeisto įrašo konfliktą. Be rakto tiksliai sutampantis turinys praleidžiamas, o pakeistas turinys sukurs naują įrašą. Esami įrašai neperrašomi.</p>
  <label>Failas <input type="file" accept=".csv,.xlsx" disabled={busy} onChange={e=>parse(e.target.files?.[0])}/></label>
  <label>Šaltinio grupė <input value={namespace} maxLength={60} disabled={busy} onChange={e=>{setNamespace(e.target.value);setPreview(null)}}/></label>
  {table?.sheets?.length>1&&<label>Excel lapas <select disabled={busy} value={table.sheet} onChange={e=>parse(file,e.target.value)}>{table.sheets.map(s=><option key={s}>{s}</option>)}</select></label>}
  {table&&<><div className="ex-goods-catalogue-mapping">{Object.entries(table.fields).map(([key,label])=><label key={key}>{label}<select disabled={busy} value={mapping[key]??''} onChange={e=>{setMapping(m=>{const next={...m};if(e.target.value==='')delete next[key];else next[key]=Number(e.target.value);return next});setPreview(null)}}><option value="">Neimportuoti</option>{table.headers.map((h,i)=><option value={i} key={i}>{i+1}. {h}</option>)}</select></label>)}</div><p>Eilučių: {table.rows.length}. {table.warnings?.join(' ')}</p><button type="button" disabled={busy} onClick={review}>Peržiūrėti importą</button></>}
  {error&&<p role="alert">{error}</p>}{busy&&<p role="status">Apdorojama…</p>}
  {preview&&<><div className="ex-goods-catalogue-grid"><table><thead><tr><th>Įkelti</th><th>Eil.</th><th>Kodas</th><th>Pavadinimas</th><th>Būsena</th></tr></thead><tbody>{preview.items.map(row=><tr key={row.index}><td><input type="checkbox" aria-label={'Importuoti eilutę '+row.row} disabled={busy||row.status!=='new'} checked={selected.includes(row.index)} onChange={e=>setSelected(s=>e.target.checked?[...s,row.index]:s.filter(i=>i!==row.index))}/></td><td>{row.row}</td><td>{row.goods?.source_code}</td><td>{row.goods?.description}</td><td>{({new:'Naujas',existing:'Jau yra',conflict:'Konfliktas',duplicate:'Kartojasi',invalid:'Klaida'})[row.status]}{row.goods&&!row.goods.active?' · neaktyvus':''} {row.message}</td></tr>)}</tbody></table></div><button type="button" disabled={busy||!selected.length} onClick={commit}>Įkelti pasirinktus ({selected.length})</button></>}
  <button type="button" disabled={busy} onClick={onClose}>Grįžti į katalogą</button>
 </section>;
}
