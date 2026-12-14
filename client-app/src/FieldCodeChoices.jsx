import {referenceLabel} from './referenceLabel';
import FieldDialog from './FieldDialog';
import React,{useEffect,useRef,useState} from 'react';
import {apiPost} from './api';

export function fieldContext(root,goods){
 const value=(n,tag)=>(n?.children||[]).find(c=>c.tag===tag)?.text||'';
 const procedure=(goods?.children||[]).find(c=>c.tag==='Procedure');
 return {declaration_type:value(root,'declarationType'),additional_declaration_type:value(root,'additionalDeclarationType'),requested_procedure:value(procedure,'requestedProcedure'),previous_procedure:value(procedure,'previousProcedure')};
}
export default function FieldCodeChoices({schema,spec,root,goods,value,onChange,qualifier='',portal=false,busy=false,context:formContext=null}){
 const ref=useRef(null),[open,setOpen]=useState(false),[visible,setVisible]=useState(false),[q,setQ]=useState(''),[offset,setOffset]=useState(0),[result,setResult]=useState(null),[error,setError]=useState('');
 const context=JSON.stringify({...fieldContext(root,goods),cc_qualifier:qualifier});
 const guarded=spec.id==='ex-ie515-3.10'&&spec.mode==='new_declaration';
 const live=useRef(null);live.current={root,goods,spec,formContext,context,q,offset,busy,open,visible,path:schema.path};
 const same=s=>{const v=live.current;return v.open&&v.visible&&v.spec.id===s.spec.id&&v.path===s.path&&v.context===s.context&&v.q===s.q&&v.offset===s.offset&&(!guarded||(v.root===s.root&&v.goods===s.goods&&v.formContext===s.formContext))};
 const data=result&&same(result.snapshot)?result.data:null;
 const guardRoot=guarded?root:null,guardGoods=guarded?goods:null,guardContext=guarded?formContext:null,guardBusy=guarded&&busy;
 function close(){setOpen(false);if(guarded)setResult(null)}

 useEffect(()=>{setOffset(0)},[context]);
 useEffect(()=>{if(!open||!visible||guardBusy)return;let alive=true;const snapshot=live.current;setResult(null);setError('');const timer=setTimeout(()=>apiPost('/api/reference-data/field-choices',{profile_id:spec.id,path:schema.path,...JSON.parse(context),q,offset}).then(d=>{if(alive&&same(snapshot))setResult({data:d,snapshot})}).catch(e=>{if(alive&&same(snapshot))setError(e.message)}),200);return()=>{alive=false;clearTimeout(timer)}},[open,visible,spec.id,schema.path,context,q,offset,guardRoot,guardGoods,guardContext,guardBusy]);
 return <div ref={ref} className="customs-code-trigger"><button type="button" disabled={guardBusy} aria-haspopup="dialog" onClick={()=>{if(guardBusy)return;setVisible(true);setOpen(true)}} title={schema.label+' – pasirinkti kodą'}>▾ Žinynas</button>{open&&<FieldDialog portal={portal} title={schema.label+' – kodų žinynas'} onClose={close}>
 <small><strong>{schema.label}</strong> · {spec.record_type} / {spec.message} · žinynas {schema.codelist}</small>
 {error&&<p role="alert">{error}</p>}
 {data?.available===false?<p>{data.notice}</p>:<><label style={{display:'block'}}>Ieškoti šio lauko kodo <input value={q} onFocus={()=>setVisible(true)} onChange={e=>{setQ(e.target.value);setOffset(0)}} placeholder="Kodas arba pavadinimas" style={{width:'100%',boxSizing:'border-box'}}/></label>
 {!data&&!error&&<p role="status">Įkeliami lauko kodai…</p>}
 {data&&<div className="customs-code-table"><table><thead><tr><th>Kodas</th><th>Pavadinimas</th><th>Veiksmas</th></tr></thead><tbody>{data.items.map((r,i)=><tr key={r.code+'-'+i} aria-selected={r.code===value}><td>{r.code}</td><td>{referenceLabel(r.label)||'Aprašymo nėra'}</td><td><button type="button" disabled={guardBusy} onClick={()=>{if(guarded&&(live.current.busy||!same(result.snapshot)))return;onChange(r.code);close()}}>Pasirinkti {r.code}</button></td></tr>)}</tbody></table>{!data.items.length&&<p>Kodų pagal šią paiešką nerasta.</p>}</div>}

 {data&&<>{data.binding_rule&&<p>{data.binding_rule}: Lietuvos sąrašas taikomas, kai kodo šalies patikslinimas neužpildytas arba LT.</p>}<small>{data.notice}</small>{data.filters.length>0&&<p style={{margin:'4px 0'}}>Atrinkta pagal: {Object.entries(JSON.parse(context)).filter(([,v])=>v).map(([k,v])=>`${({declaration_type:'deklaraciją',additional_declaration_type:'deklaracijos požymį',requested_procedure:'procedūrą',previous_procedure:'ankstesnę procedūrą',cc_qualifier:'kodo šalį'})[k]} ${v}`).join(', ')} ({data.filters.map(f=>f.list).join(', ')}).</p>}{(offset>0||data.has_more)&&<div><button type="button" disabled={!offset} onClick={()=>setOffset(Math.max(0,offset-50))}>Ankstesni kodai</button><button type="button" disabled={!data.has_more} onClick={()=>setOffset(offset+50)}>Kiti kodai</button></div>}</>}
 </>}
 </FieldDialog>} </div>
}
