import React,{useEffect,useRef,useState} from 'react';
import {api,apiPost} from './api';
import {useAuth} from './auth';
import FieldDialog from './FieldDialog';
import {commitSupplementDraft} from './supplementLayout';
import {EX_GOODS_FIELDS,previewExGoodsImport,appendExGoods,canReplaceEmptyExGoods} from './exGoodsImport';
import './ExGoodsImport.css';
import {GROUP_CATALOG,groupField} from './exGoodsGroups.js';

export default function ExGoodsImport({ctx,onClose}){
 const {me}=useAuth();
 const [owner]=useState(()=>({user:me?.id,client:me?.client_id}));
 const identityChanged=owner.user!==me?.id||owner.client!==me?.client_id;
 const [profiles,setProfiles]=useState(null),[profileName,setProfileName]=useState(''),[profileBusy,setProfileBusy]=useState(false);
 const [constants,setConstants]=useState({}),[constantKey,setConstantKey]=useState('origin'),[constantValue,setConstantValue]=useState('');
 const [fieldSearch,setFieldSearch]=useState('');
 const [targets,setTargets]=useState([]),[groupTag,setGroupTag]=useState('SupportingDocument'),[groupSlot,setGroupSlot]=useState('1'),[baseSlot,setBaseSlot]=useState('1'),[groupLeaf,setGroupLeaf]=useState('referenceNumber');
 const [initial]=useState(ctx.tree),[file,setFile]=useState(null),[encoding,setEncoding]=useState('utf-8-sig');
 const [table,setTable]=useState(null),[mapping,setMapping]=useState({}),[preview,setPreview]=useState(null),[selected,setSelected]=useState([]);
 const availableFields={...EX_GOODS_FIELDS,...Object.fromEntries([...targets,...Object.keys(mapping),...Object.keys(constants)].filter(k=>groupField(k)).map(k=>[k,groupField(k).label]))};
 const [firstRowHeader,setFirstRowHeader]=useState(true);
 const [busy,setBusy]=useState(false),[error,setError]=useState(''),[replaceEmpty,setReplaceEmpty]=useState(false);
 const pending=useRef(null),active=useRef(true);
 useEffect(()=>{active.current=true;return()=>{active.current=false;pending.current?.abort()}},[]);
 const close=()=>{pending.current?.abort();onClose()};
 const invalidate=()=>{setPreview(null);setSelected([]);setError('')};
 async function parse(chosen,enc=encoding,sheet='',header=firstRowHeader,preset=null){
  if(ctx.readOnly||identityChanged)return;
  pending.current?.abort();const controller=new AbortController();pending.current=controller;
  invalidate();setTable(null);setBusy(true);
  try{
   if(!chosen||chosen.size>512*1024)throw new Error('Pasirinkite ne didesnį nei 512 KB failą.');
   const bytes=new Uint8Array(await chosen.arrayBuffer());let raw='';
   for(let i=0;i<bytes.length;i+=8192)raw+=String.fromCharCode(...bytes.subarray(i,i+8192));
   const result=await apiPost('/api/reference-data/ex-goods-import/parse',{filename:chosen.name,content:btoa(raw),encoding:enc,sheet,first_row_is_header:header},{signal:controller.signal});
   if(active.current&&pending.current===controller&&!controller.signal.aborted){setTable(result);setMapping((preset||profiles?.profiles.find(p=>p.name===profileName)||(chosen===file?{mapping}:null))?.mapping||result.mapping)}
  }catch(e){if(active.current&&pending.current===controller&&!controller.signal.aborted)setError(e.message)}
  finally{if(active.current&&pending.current===controller)setBusy(false)}
 }
 function inspect(){
  invalidate();
  try{const result=previewExGoodsImport(table,mapping,constants);setPreview(result);setSelected(result.items.filter(r=>r.status==='valid').map(r=>r.index))}catch(e){setError(e.message)}
 }
 function apply(){
  if(ctx.readOnly||identityChanged)return;
  try{
   if(!preview||!selected.length)throw new Error('Pirmiausia patikrinkite ir pasirinkite prekių eilutes.');
   const fresh=previewExGoodsImport(table,mapping,constants);
   const rows=selected.map(i=>{const item=fresh.items[i];if(item?.status!=='valid')throw new Error('Importo peržiūra pasikeitė. Pakartokite patikrą.');return item.data});
   const invoiceInputs=new WeakMap();
   const next=appendExGoods(ctx.spec,initial,rows,{replaceEmptyPlaceholder:replaceEmpty,invoiceInputs,statisticalSources:selected.map(i=>({source_name:table.source.name,source_sha256:table.source.sha256,input_mode:mapping.statistical_value!==undefined?'column':'constant',row:fresh.items[i].row,...(mapping.statistical_value!==undefined?{column:mapping.statistical_value+1}:{})}))});
   ctx.onChange(commitSupplementDraft(initial,ctx.tree,next),{invoiceInputs});onClose();
  }catch(e){setError(e.message)}
 }
 async function loadProfiles(){
  if(identityChanged)return;setProfileBusy(true);setError('');
  try{const value=await api('/api/reference-data/ex-goods-import/profiles/me');if(value.actor_user_id!==owner.user||value.client_id!==owner.client)throw Error('Pasikeitė naudotojo aplinka.');if(active.current)setProfiles(value)}catch(e){if(active.current)setError(e.message)}finally{if(active.current)setProfileBusy(false)}
 }
 async function saveProfile(){
  if(identityChanged||!profiles)return;
  try{setProfileBusy(true);setError('');const name=profileName.trim();if(!name)throw Error('Įrašykite šablono pavadinimą.');
   const item={name,mapping,constants,first_row_is_header:firstRowHeader,encoding};
   const list=[...profiles.profiles.filter(p=>p.name.toLocaleLowerCase()!==name.toLocaleLowerCase()),item];
   const value=await api('/api/reference-data/ex-goods-import/profiles/me',{method:'PUT',body:JSON.stringify({profiles:list,expected_revision:profiles.revision,expected_client_id:owner.client,expected_actor_user_id:owner.user})});
   if(value.actor_user_id!==owner.user||value.client_id!==owner.client)throw Error('Pasikeitė naudotojo aplinka.');if(active.current)setProfiles(value);
  }catch(e){if(active.current)setError(e.message)}finally{if(active.current)setProfileBusy(false)}
 }
 function chooseProfile(name){
  const p=profiles?.profiles.find(p=>p.name===name);setProfileName(name);if(!p)return;
  invalidate();setConstants(p.constants);setMapping(p.mapping);setFirstRowHeader(p.first_row_is_header);setEncoding(p.encoding);if(file)parse(file,p.encoding,table?.sheet||'',p.first_row_is_header,p);
 }
 function template(){
  const text='\ufeff'+Object.keys(availableFields).join(';')+'\r\n';
  const url=URL.createObjectURL(new Blob([text],{type:'text/csv;charset=utf-8'})),a=document.createElement('a');
  a.href=url;a.download='EX-prekiu-importo-sablonas.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
 }
 const empty=canReplaceEmptyExGoods(ctx.spec,initial);
 return <FieldDialog portal className="ex-goods-import-dialog" title="31 · Importuoti prekes iš Excel / CSV" onClose={close} footer={<><button type="button" disabled={busy||ctx.readOnly||identityChanged||!selected.length} onClick={apply}>Pridėti pasirinktas prekes ({selected.length})</button><button type="button" onClick={close}>Nutraukti</button></>}>
  <section className="ex-goods-import" aria-label="EX prekių importas">
   <p>Pasirinktos eilutės papildys šį deklaracijos juodraštį. Esami prekių ir organizacijų duomenys išsaugomi.</p>
   <p>Iki 500 eilučių, 60 stulpelių ir 512 KB. Pirmą eilutę galima praleisti kaip antraštę arba įtraukti kaip duomenis. Kodo pradžios nulius išsaugokite tekstu. Dešimtainiai kiekiai nuskaitomi be apvalinimo; formulės neimportuojamos.</p>
   <button type="button" onClick={template}>Atsisiųsti CSV stulpelių šabloną</button>
   {identityChanged&&<p role="alert">Pasikeitė naudotojas. Atverkite importą iš naujo; duomenys neperkelti.</p>}
   <fieldset disabled={profileBusy||identityChanged||ctx.readOnly}><legend>Mano importo šablonai</legend>
    <button type="button" onClick={loadProfiles}>Atnaujinti mano šablonus</button>
    {profiles&&<><label>Šablonas <select aria-label="Importo šablonas" value={profiles.profiles.some(p=>p.name===profileName)?profileName:''} onChange={e=>chooseProfile(e.target.value)}><option value="">Naujas šablonas</option>{profiles.profiles.map(p=><option key={p.name}>{p.name}</option>)}</select></label>
    <label>Pavadinimas <input aria-label="Importo šablono pavadinimas" value={profileName} maxLength={80} onChange={e=>setProfileName(e.target.value)}/></label><button type="button" onClick={saveProfile}>Išsaugoti mano šabloną</button></>}
   </fieldset>
   <fieldset disabled={busy||ctx.readOnly||identityChanged}><legend>1. Failas ir stulpelių susiejimas</legend>
    <label>Failas <input type="file" accept=".xlsx,.csv,.tsv" onChange={e=>{const chosen=e.target.files[0];setFile(chosen||null);if(chosen)parse(chosen);else{setTable(null);invalidate()}}}/></label>
    <label>Pirma failo eilutė <select aria-label="Pirma failo eilutė" value={firstRowHeader?'header':'data'} onChange={e=>{const header=e.target.value==='header';setFirstRowHeader(header);if(file)parse(file,encoding,table?.sheet||'',header)}}><option value="header">Praleisti — stulpelių pavadinimai</option><option value="data">Įtraukti — prekių duomenys</option></select></label>
    <label>Koduotė <select value={encoding} onChange={e=>{setEncoding(e.target.value);if(file)parse(file,e.target.value)}}><option value="utf-8-sig">UTF-8</option><option value="cp1257">Windows-1257</option></select></label>
    {table?.sheets?.length>1&&<label>Excel lapas <select value={table.sheet} onChange={e=>parse(file,encoding,e.target.value)}>{table.sheets.map(s=><option key={s}>{s}</option>)}</select></label>}
    {table&&<><p>Perskaityta eilučių: {table.rows.length}. Privalomi susiejimai: prekės aprašymas ir 8 skaitmenų kodas. Nesusieti stulpeliai praleidžiami.</p>
     <fieldset><legend>Pasikartojantis dokumentas arba mokestis</legend>
      <label>Grupė <select aria-label="Importo pasikartojanti grupė" value={groupTag} onChange={e=>{setGroupTag(e.target.value);setGroupLeaf(Object.keys(GROUP_CATALOG[e.target.value].fields)[0]);setGroupSlot('1')}}>{Object.entries(GROUP_CATALOG).map(([k,g])=><option key={k} value={k}>{g.label}</option>)}</select></label>
      <label>Įrašo vieta <input aria-label="Importo grupės įrašo vieta" type="number" min="1" max={GROUP_CATALOG[groupTag].max} value={groupSlot} onChange={e=>setGroupSlot(e.target.value)}/></label>
      <label>Laukas <select aria-label="Importo grupės laukas" value={groupLeaf} onChange={e=>setGroupLeaf(e.target.value)}>{Object.entries(GROUP_CATALOG[groupTag].fields).map(([k,d])=><option key={k} value={k}>{d.label}</option>)}</select></label>
      {groupLeaf.startsWith('TaxBase/')&&<label>Pagrindo vieta <input aria-label="Importo mokesčio pagrindo vieta" type="number" min="1" max={GROUP_CATALOG[groupTag].base_max} value={baseSlot} onChange={e=>setBaseSlot(e.target.value)}/></label>}
      <button type="button" onClick={()=>{const key=`group:${groupTag}:${groupSlot}:`+(groupLeaf.startsWith('TaxBase/')?`TaxBase:${baseSlot}:${groupLeaf.slice(8)}`:groupLeaf);if(!groupField(key)){setError('Pasirinkite galiojančią įrašo vietą.');return}setTargets(t=>[...new Set([...t,key])]);setFieldSearch('');setConstantKey(key)}}>Pridėti pasirenkamą lauką</button>
      <p>Vienos prekės eilutės stulpeliai priskiriami konkretiems grupės įrašams. Įrašai ir pagrindai numeruojami iš eilės nuo 1. Trūkstami kodai ar sumos nekuriami.</p>
     </fieldset>
     <label>Ieškoti blanko lauko <input aria-label="Ieškoti importo lauko" value={fieldSearch} onChange={e=>setFieldSearch(e.target.value)}/></label>
     <div className="ex-goods-import-scroll"><table><thead><tr><th>Failo stulpelis</th><th>Blanko laukas</th><th>Pirmos eilutės reikšmė</th></tr></thead><tbody>{table.headers.map((header,i)=><tr key={i}><td>{header||`Stulpelis ${i+1}`}</td><td><select aria-label={`Susieti stulpelį ${i+1}: ${header}`} value={Object.keys(mapping).find(k=>mapping[k]===i)||''} onChange={e=>{invalidate();const key=e.target.value;setMapping(old=>{const next=Object.fromEntries(Object.entries(old).filter(([k,v])=>v!==i&&k!==key));if(key)next[key]=i;return next})}}><option value="">Neimportuoti</option>{Object.entries(availableFields).filter(([key,label])=>key===(Object.keys(mapping).find(k=>mapping[k]===i))||label.toLocaleLowerCase().includes(fieldSearch.toLocaleLowerCase())).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></td><td>{table.rows[0]?.[i]}</td></tr>)}</tbody></table></div>
     <fieldset><legend>Konstantos visoms importo eilutėms</legend>
      <select aria-label="Konstantos laukas" value={constantKey} onChange={e=>setConstantKey(e.target.value)}>{Object.entries(availableFields).map(([k,v])=><option value={k} key={k}>{v}</option>)}</select>
      <input aria-label="Konstantos reikšmė" value={constantValue} maxLength={512} onChange={e=>setConstantValue(e.target.value)}/><button type="button" onClick={()=>{invalidate();if(!constantValue.trim()){setError('Įrašykite konstantos reikšmę.');return}setConstants(c=>({...c,[constantKey]:constantValue.trim()}))}}>Pridėti konstantą</button>
      {Object.entries(constants).map(([k,v])=><p key={k}>{availableFields[k]}: {v} <button type="button" aria-label={`Pašalinti konstantą ${availableFields[k]}`} onClick={()=>{invalidate();setConstants(c=>Object.fromEntries(Object.entries(c).filter(([key])=>key!==k)))}}>Pašalinti</button></p>)}
      <p>Stulpelis ir konstanta tam pačiam laukui negalimi. Konflikto atveju pašalinkite vieną susiejimą; reikšmės tyliai neperrašomos.</p>
     </fieldset>
     <button type="button" onClick={inspect}>2. Patikrinti importą</button>
    </>}
   </fieldset>
   {table?.warnings?.map((warning,i)=><p key={i} className="ex-goods-import-note">{warning}</p>)}
   {busy&&<p role="status">Skaitomas failas…</p>}{error&&<p role="alert">{error}</p>}
   {preview&&<><p>Tinkamų eilučių: {preview.counts.valid}. Klaidų: {preview.counts.invalid}. Pažymėkite pridedamas eilutes.</p>
    <div className="ex-goods-import-scroll"><table><thead><tr><th>Pridėti</th><th>Eilutė</th><th>Nr.</th><th>Prekės kodas</th><th>Aprašymas</th><th>42 · Suma</th><th>46 · EUR</th><th>Patikra</th></tr></thead><tbody>{preview.items.map(r=><tr key={r.index}><td><input type="checkbox" aria-label={`Pridėti eilutę ${r.row}`} disabled={r.status!=='valid'||ctx.readOnly} checked={selected.includes(r.index)} onChange={e=>setSelected(s=>e.target.checked?[...s,r.index].sort((a,b)=>a-b):s.filter(i=>i!==r.index))}/></td><td>{r.row}</td><td>{r.data?.goods_number||'Automatinis'}</td><td>{r.data?.commodity_code}</td><td>{r.data?.description}</td><td>{r.data?.invoice_amount??'—'}</td><td>{r.data?.statistical_value??'—'}</td><td>{r.message||'Galima pridėti į juodraštį'}</td></tr>)}</tbody></table></div>
    {empty&&<label><input type="checkbox" checked={replaceEmpty} disabled={ctx.readOnly} onChange={e=>setReplaceEmpty(e.target.checked)}/> Pakeisti vienintelę visiškai tuščią prekės eilutę importuotomis prekėmis</label>}
    <p>Faktūrinė vertė perkeliama į 42 laukelį. Statistinė vertė importuojama tiesiai į 46 laukelį EUR, išsaugant failo ir eilutės šaltinį; ji nėra pažymima kaip MĮF skaičiavimas. Trūkstama 42 suma iš 46 neatkuriama. Procedūros įrašomos tik nurodžius abi reikšmes. Klasifikatorių ir procedūrų derinių patikrą atlikite deklaracijoje; naujoms prekėms papildykite trūkstamus gavėjus bei kitus privalomus duomenis.</p>
   </>}
  </section>
 </FieldDialog>;
}
