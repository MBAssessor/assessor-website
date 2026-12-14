import React,{useEffect,useState} from 'react';
import {apiPost} from './api';
import {registryNames} from './PartyCard';
import './PartyImport.css';

const labels={new:'Naujas',existing:'Jau registre',duplicate:'Pasikartoja faile',invalid:'Klaida'};
function download(text,name,type='text/csv;charset=utf-8'){
 const url=URL.createObjectURL(new Blob(['\ufeff',text],{type})),a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
const csvCell=s=>'"'+String(/^[=+@\-\t\r]/.test(String(s??''))?"'"+s:s??'').replaceAll('"','""')+'"';
export default function PartyImport({kind,onGuard,onClose,onDone}){
 const [file,setFile]=useState(null),[encoding,setEncoding]=useState('utf-8-sig'),[table,setTable]=useState(null),[mapping,setMapping]=useState({}),[preview,setPreview]=useState(null),[selected,setSelected]=useState([]),[busy,setBusy]=useState(false),[error,setError]=useState(''),[done,setDone]=useState(null),[showRow,setShowRow]=useState(null);
 useEffect(()=>{onGuard?.({dirty:Boolean(file)&&!done,busy});return()=>onGuard?.({dirty:false,busy:false})},[file,done,busy,onGuard]);
 function invalidate(){setPreview(null);setSelected([]);setDone(null);setShowRow(null);setError('')}
 async function parse(chosen,enc=encoding,sheet=''){
  invalidate();setBusy(true);setTable(null);
  try{
   if(!chosen||chosen.size>512*1024)throw new Error('Pasirinkite ne didesnį nei 512 KB failą.');
   const bytes=new Uint8Array(await chosen.arrayBuffer());let raw='';for(let i=0;i<bytes.length;i+=8192)raw+=String.fromCharCode(...bytes.subarray(i,i+8192));
   const result=await apiPost('/api/reference-data/parties/import-file/parse',{filename:chosen.name,content:btoa(raw),encoding:enc,sheet});setTable(result);setMapping(result.mapping);
  }catch(e){setError(e.message)}finally{setBusy(false)}
 }
 const body=()=>({registry_kind:kind,rows:table.rows,mapping});
 async function inspect(){setBusy(true);setError('');setPreview(null);try{const result=await apiPost('/api/reference-data/parties/import-file/preview',body());setPreview(result);setSelected(result.items.filter(r=>r.status==='new').map(r=>r.index))}catch(e){setError(e.message)}finally{setBusy(false)}}
 async function commit(){setBusy(true);setError('');try{setDone(await apiPost('/api/reference-data/parties/import-file/commit',{...body(),fingerprint:preview.fingerprint,selected}));setSelected([])}catch(e){setError(e.message);if(e.status===409)setPreview(null)}finally{setBusy(false)}}
 function template(){const fields=['name','eori','company_code','country','street','postcode','city','phone','email','representative_name','certificate_number','organization_eori','organization_code'];download(fields.map(csvCell).join(';')+'\r\n','registro-importo-sablonas.csv')}
 function report(){download(['Eilutė;Būsena;Pavadinimas;Pranešimas',...preview.items.map(r=>[r.row,labels[r.status],r.name,r.message].map(csvCell).join(';'))].join('\r\n'),'registro-importo-patikra.csv')}
 return <section className="registry-import" aria-label="Registro importas">
  <h3>Importuoti į registrą: {registryNames[kind]}</h3>
  <p>Įrašai bus sukurti jūsų kliento aplinkoje. Esami įrašai neperrašomi. Pirma patikrinkite stulpelius ir rezultatą, tada patvirtinkite įkėlimą.</p>
  <p>Excel (.xlsx), CSV, TSV arba JSON · iki 500 eilučių ir 512 KB. Pirma eilutė – stulpelių pavadinimai. Kodus, telefonus ir sąskaitas laikykite tekstu. Seną .xls išsaugokite kaip .xlsx arba CSV.</p>
  {kind==='representative'&&<p>Atstovams pirmiausia importuokite įmones. Susiekite stulpelį „Atstovaujamos įmonės EORI“ arba „Atstovaujamos įmonės kodas“.</p>}
  <div className="registry-toolbar"><button type="button" onClick={template}>Atsisiųsti CSV šabloną</button><button type="button" disabled={busy} onClick={()=>{if(!file||done||window.confirm('Uždaryti neįrašytą importo peržiūrą?'))onClose()}}>Grįžti į registrą</button></div>
  <fieldset disabled={busy||Boolean(done)}><legend>1. Failas ir stulpeliai</legend>
  <label>Importo failas <input type="file" accept=".xlsx,.csv,.tsv,.json" onChange={e=>{const f=e.target.files[0];setFile(f);if(f)parse(f)}}/></label>
  <label>CSV / JSON koduotė <select value={encoding} onChange={e=>{setEncoding(e.target.value);if(file)parse(file,e.target.value)}}><option value="utf-8-sig">UTF-8</option><option value="cp1257">Windows-1257 (Baltijos)</option></select></label>
  {table?.sheets.length>1&&<label>Excel lapas <select value={table.sheet} onChange={e=>parse(file,encoding,e.target.value)}>{table.sheets.map(s=><option key={s}>{s}</option>)}</select></label>}
  {table&&<><p>Perskaityta eilučių: {table.rows.length}.</p>{table.warnings.map(w=><p key={w}>{w}</p>)}
  <div className="registry-grid" style={{maxHeight:260,overflow:'auto'}}><table><thead><tr><th>Failo stulpelis</th><th>Registro laukas</th><th>Pirmos eilutės reikšmė</th></tr></thead><tbody>{table.headers.map((header,i)=><tr key={i}><td>{header||`Stulpelis ${i+1}`}</td><td><select aria-label={`Stulpelis ${i+1}: ${header}`} value={Object.keys(mapping).find(k=>mapping[k]===i)||''} onChange={e=>{invalidate();setMapping(m=>{const next=Object.fromEntries(Object.entries(m).filter(([k,v])=>v!==i&&k!==e.target.value));if(e.target.value)next[e.target.value]=i;return next})}}><option value="">Neimportuoti</option>{Object.entries(table.fields).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></td><td style={{maxWidth:350,overflowWrap:'anywhere'}}>{table.rows[0][i]}</td></tr>)}</tbody></table></div>
  <button type="button" onClick={inspect}>2. Patikrinti importą</button></>}
  </fieldset>
  {busy&&<p role="status">Apdorojama…</p>}{error&&<p role="alert">{error}</p>}
  {preview&&<><h4>Patikros rezultatas</h4><p>Nauji: {preview.counts.new} · Jau registre: {preview.counts.existing} · Pasikartoja: {preview.counts.duplicate} · Klaidos: {preview.counts.invalid}</p>
  <button type="button" onClick={report}>Atsisiųsti patikros CSV</button>
  <div className="registry-grid" style={{maxHeight:300,overflow:'auto'}}><table><thead><tr><th>Įkelti</th><th>Eilutė</th><th>Pavadinimas</th><th>Būsena</th><th>Paaiškinimas</th><th>Duomenys</th></tr></thead><tbody>{preview.items.map(r=><tr key={r.index}><td><input type="checkbox" aria-label={`Importuoti eilutę ${r.row}`} disabled={busy||Boolean(done)||r.status!=='new'} checked={selected.includes(r.index)} onChange={e=>setSelected(s=>e.target.checked?[...s,r.index]:s.filter(i=>i!==r.index))}/></td><td>{r.row}</td><td>{r.name}</td><td>{labels[r.status]}</td><td>{r.message}</td><td><button type="button" onClick={()=>setShowRow(showRow===r.index?null:r.index)}>Peržiūrėti</button></td></tr>)}</tbody></table></div>
  {showRow!==null&&<div className="registry-import-detail"><h4>Lentelės eilutė {showRow+2}</h4><dl>{Object.entries(preview.items[showRow].party?{...preview.items[showRow].party,...preview.items[showRow].party.details}:Object.fromEntries(table.headers.map((h,i)=>[h,table.rows[showRow][i]]))).filter(([k,v])=>v&&v!==true&&k!=='details'&&k!=='registry_kind'&&k!=='role'&&k!=='organization_id').map(([k,v])=><React.Fragment key={k}><dt>{table.fields[k]||k}</dt><dd>{Array.isArray(v)?v.map(x=>[x.code,x.number,x.note].filter(Boolean).join(' · ')).join('; '):String(v)}</dd></React.Fragment>)}</dl></div>}
  {!done&&<button type="button" disabled={busy||!selected.length} onClick={commit}>3. Importuoti pasirinktus ({selected.length})</button>}</>}
  {done&&<div role="status"><p>Importas baigtas. Sukurta įrašų: {done.created}. Praleista: {done.skipped}.</p><button type="button" onClick={onDone}>Rodyti registrą</button></div>}
 </section>;
}
