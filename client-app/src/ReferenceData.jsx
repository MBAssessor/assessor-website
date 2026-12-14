import EoriManualCheck from './EoriManualCheck';
import PartyRegistry from './PartyRegistry';
import {referenceLabel} from './referenceLabel';
import React,{useEffect,useState} from 'react';
import {apiGet,apiPost} from './api';
import {useAuth} from './auth';

const panel={border:'1px solid #64748b',borderRadius:8,padding:12,margin:'10px 0',background:'#17243c',color:'#f1f5f9'};
export function CodeSearch({listId,onSelect}){
 const [q,setQ]=useState(''),[day,setDay]=useState(()=>new Date(Date.now()-new Date().getTimezoneOffset()*60000).toISOString().slice(0,10)),[all,setAll]=useState(false),[offset,setOffset]=useState(0),[data,setData]=useState(null),[error,setError]=useState('');
 useEffect(()=>{let alive=true;setData(null);setError('');const timer=setTimeout(()=>apiGet(`/api/reference-data/lists/${encodeURIComponent(listId)}?${new URLSearchParams({q,on:day,include_expired:String(all),offset:String(offset)})}`).then(d=>{if(alive)setData(d)}).catch(e=>{if(alive)setError(e.message)}),250);return()=>{alive=false;clearTimeout(timer)}},[listId,q,day,all,offset]);
 return <div style={panel}><ClassifierUsage listId={listId}/><label>Ieškoti kodo arba aprašymo <input value={q} onChange={e=>{setQ(e.target.value);setOffset(0)}}/></label> <label>Galiojimo data <input type="date" value={day} onChange={e=>{setDay(e.target.value);setOffset(0)}}/></label> <label><input type="checkbox" checked={all} onChange={e=>{setAll(e.target.checked);setOffset(0)}}/>Rodyti ir negaliojančius</label>
 {error&&<p role="alert">{error}</p>}{!data&&!error&&<p>Ieškoma…</p>}
 {data&&<><p><strong>{data.list.name}</strong> · {listId} · versija {data.list.version} · atnaujinta {data.list.last_change}</p>
 <p>Oficiali iMDAS kopija. Kodo galiojimas savaime nepatvirtina jo tinkamumo pasirinktai procedūrai.</p>
 {!data.items.length&&<p>Atitinkančių kodų nerasta.</p>}
 <div style={{maxHeight:360,overflow:'auto'}}>{data.items.map((r,i)=>{const valid=(!r.valid_from||r.valid_from<=day)&&(!r.valid_to||r.valid_to>=day);const selectable=['SimpleItem','Country','DocumentType','CustomsOffice'].includes(data.list.kind);return <div key={i} style={{padding:8,borderBottom:'1px solid #64748b'}}>
 <strong>{r.code}</strong> — {referenceLabel(r.label)||'Aprašymo nėra'} <small>({r.valid_from||'…'} – {r.valid_to||'…'})</small>
 {onSelect&&selectable&&<button type="button" disabled={!valid} onClick={()=>onSelect(r.code)}>Pasirinkti kodą</button>}
 {['Correlation','CommodityCode','CustomsOffice'].includes(data.list.kind)&&<details><summary>Sąryšiai ir požymiai</summary><pre style={{whiteSpace:'pre-wrap'}}>{JSON.stringify(r.attributes,null,2)}</pre></details>}
 </div>})}</div><button type="button" disabled={!offset} onClick={()=>setOffset(Math.max(0,offset-50))}>Ankstesni</button> <button type="button" disabled={!data.has_more} onClick={()=>setOffset(offset+50)}>Kiti</button></>}
 </div>
}
export function CodePicker({listId,onSelect}){const [open,setOpen]=useState(false);return <div><button type="button" onClick={()=>setOpen(!open)}>{open?'Uždaryti žinyną':'Pasirinkti iš žinyno'} ({listId})</button>{open&&<CodeSearch listId={listId} onSelect={code=>{onSelect(code);setOpen(false)}}/>}</div>}

export function PartyCatalog({onSelect}){return <section style={{background:'#f0f0f0',color:'#111',padding:14}}><h3>Bendri organizacijų ir atstovų registrai</h3><PartyRegistry onSelect={onSelect}/></section>}
export default function ReferenceData(){
 const {me}=useAuth(); const canManage=['admin','manager'].includes(String(me?.role_name||'').toLowerCase());
 const [open,setOpen]=useState(false),[catalog,setCatalog]=useState(null),[id,setId]=useState(''),[q,setQ]=useState(''),[error,setError]=useState('');
 useEffect(()=>{if(!open)return;let alive=true;apiGet('/api/reference-data/lists').then(d=>{if(alive)setCatalog(d)}).catch(e=>{if(alive)setError(e.message)});return()=>{alive=false}},[open]);
 return <><EoriManualCheck/><details onToggle={e=>setOpen(e.currentTarget.open)} style={panel}><summary style={{fontWeight:700,cursor:'pointer'}}>Žinynai · prekių kodai · procedūros · organizacijų registras</summary>{open&&<>{canManage&&<PartyCatalog/>}{error&&<p role="alert">{error}</p>}{catalog&&<><h4>Oficialūs muitinės kodų sąrašai ({catalog.items.length})</h4><p>Gauta {catalog.provenance.retrieved_utc.slice(0,10)} · <a href={catalog.provenance.source_url}>Oficialus iMDAS šaltinis</a>. NTKS sąrašai šiame pakete nepriskiriami pagal panašų pavadinimą.</p><label>Rasti žinyną <input value={q} onChange={e=>setQ(e.target.value)}/></label><select aria-label="Muitinės žinynas" value={id} onChange={e=>setId(e.target.value)} style={{maxWidth:'100%'}}><option value="">Pasirinkite žinyną</option>{catalog.items.filter(c=>(c.id+' '+c.name).toLowerCase().includes(q.toLowerCase())).map(c=><option key={c.id} value={c.id}>{c.id} — {c.name} ({c.count})</option>)}</select>{id&&<CodeSearch key={id} listId={id}/>}</>}</>}</details></>
}

function ClassifierUsage({listId}){
 const [data,setData]=useState(null),[type,setType]=useState(''),[error,setError]=useState('');
 useEffect(()=>{let alive=true;setData(null);setError('');apiGet('/api/reference-data/usage/'+encodeURIComponent(listId)).then(d=>{if(alive)setData(d)}).catch(e=>{if(alive)setError(e.message)});return()=>{alive=false}},[listId]);
 return <details style={{marginBottom:12}}><summary>Kada ir kur naudojamas šis klasifikatorius</summary>{error&&<p role="alert">{error}</p>}{data&&<><p>{data.notice}</p><label>Deklaracijos tipas <select value={type} onChange={e=>setType(e.target.value)}><option value="">Visi tipai</option>{[...new Set(data.items.map(x=>x.record_type))].map(t=><option key={t}>{t}</option>)}</select></label>{!data.items.length&&<p>Tiesioginio susiejimo su dabartiniais formų laukais nerasta. Tai gali būti pagalbinis sąryšių sąrašas; jo negalima priskirti laukui vien pagal pavadinimą.</p>}<div style={{maxHeight:400,overflow:'auto'}}>{data.items.filter(x=>!type||x.record_type===type).map((x,i)=><details key={i} style={{padding:8,borderBottom:'1px solid #64748b'}}><summary>{x.record_type} · {x.message} · {x.label} {x.de&&('· DE '+x.de)}</summary><p>{x.path} · versija {x.version} · {x.status==='D'?'Taikoma pagal sąlygas':x.min?'Privaloma naudojamoje grupėje':'Pasirenkama pagal struktūrą'}</p><p>{x.description}</p><a href={x.source_url} target="_blank" rel="noreferrer">Muitinės instrukcija {x.source_page&&('· p. '+x.source_page)}</a>{x.rules.map(r=><div key={r.id}><strong>{r.id}</strong><p style={{whiteSpace:'pre-wrap'}}>{r.text}</p></div>)}</details>)}</div></>}</details>
}
