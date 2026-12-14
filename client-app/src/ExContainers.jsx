import React,{useState} from 'react';
import ExNativeDialog from './ExNativeDialog';
import {commitSupplementDraft} from './supplementLayout';
import {exContainerState,exContainerEditable,appendPastedContainers} from './exContainers';
import {applyExContainerMode,exContainerModeState,setExContainerMode} from './exContainerMode';
import './ExContainers.css';

export default function ExContainers({ctx,scale,anchor,onClose}){
 const [initial]=useState(ctx.tree),[path]=useState(ctx.projection.p.goods);
 const [source]=useState(()=>{try{return exContainerState(ctx.spec,ctx.tree,path)}catch(e){return {rows:[],error:e.message,max:0}}});
 const [rows,setRows]=useState(source.rows),[selected,setSelected]=useState(0),[editing,setEditing]=useState(null),[error,setError]=useState(''),[paste,setPaste]=useState(null);
 const stale=initial!==ctx.tree,locked=ctx.readOnly||stale||Boolean(source.error),conditions=ctx.conditions||[];
 const addCondition=exContainerEditable(conditions),canAdd=!locked&&rows.length<source.max&&!addCondition.disabled&&!addCondition.prohibited;
 const rowCondition=row=>exContainerEditable(conditions,row?.sourceIndex==null?null:source.rows.find(r=>r.sourceIndex===row.sourceIndex));
 const close=()=>{
  if(!locked)try{
   const mode=exContainerModeState(ctx.spec,ctx.tree,path);
   if(mode.mode==='containers'&&!mode.hasContainers)ctx.onChange(setExContainerMode(ctx.spec,ctx.tree,path,'marks',{readOnly:ctx.readOnly,conditions}));
  }catch(e){setError(e.message);return}
  onClose();
 };
 const change=(i,number)=>setRows(current=>current.map((r,j)=>i===j?{...r,number}:r));
 const add=()=>{if(!canAdd)return;setRows([...rows,{sourceIndex:null,number:''}]);setSelected(rows.length);setEditing(rows.length)};
 const remove=()=>{if(locked||!rows[selected]||rowCondition(rows[selected]).disabled)return;setRows(rows.filter((_,i)=>i!==selected));setSelected(Math.max(0,selected-1));setEditing(null)};
 const apply=()=>{if(ctx.readOnly){onClose();return}if(locked)return;try{const next=applyExContainerMode(ctx.spec,initial,path,rows,{readOnly:ctx.readOnly,conditions});ctx.onChange(commitSupplementDraft(initial,ctx.tree,next));onClose()}catch(e){setError(e.message)}};
 const applyPaste=()=>{try{if(!canAdd)return;const next=appendPastedContainers(rows,paste,source.max);setRows(next);setPaste(null);setSelected(rows.length<next.length?rows.length:selected);setError('')}catch(e){setError(e.message)}};
 const keys=(e,i)=>{if(e.target!==e.currentTarget)return;
  if(['Insert','+'].includes(e.key)){e.preventDefault();add()}
  if(['Enter','F2'].includes(e.key)&&!locked&&!rowCondition(rows[i]).disabled){e.preventDefault();setEditing(i)}
  if(e.key==='Delete'){e.preventDefault();remove()}
  if(['ArrowUp','ArrowDown'].includes(e.key)){e.preventDefault();const next=Math.max(0,Math.min(rows.length-1,i+(e.key==='ArrowDown'?1:-1)));setSelected(next);e.currentTarget.parentElement.children[next]?.focus()}
 };
 return <ExNativeDialog title={'Prekės nr. '+(source.current||'…')+' konteineriai'} width={375} height={500} scale={scale} anchor={anchor} onClose={close} className="ex-containers">
  <div className="ex-container-tools"><button type="button" title="Pritaikyti ir grįžti" aria-label="Pritaikyti konteinerių sąrašą" disabled={stale||Boolean(source.error)} onClick={apply}>←</button><button type="button" title="Nauja eilutė (Insert)" aria-label="Naujas konteineris" disabled={!canAdd} onClick={add}>＋</button><button type="button" title="Redaguoti (F2)" aria-label="Redaguoti konteinerį" disabled={locked||!rows[selected]||rowCondition(rows[selected]).disabled} onClick={()=>setEditing(selected)}>a|e</button><button type="button" title="Pašalinti iš šios prekės (Delete)" aria-label="Pašalinti konteinerį iš prekės" disabled={locked||!rows[selected]||rowCondition(rows[selected]).disabled} onClick={remove}>×</button><button type="button" title="Įklijuoti po vieną numerį eilutėje" aria-label="Įklijuoti konteinerių numerius" disabled={!canAdd} onClick={()=>setPaste('')}>Įklijuoti</button></div>
  {(source.error||error||stale)&&<p role="alert" className="ex-container-error">{source.error||error||(stale?'Deklaracija pasikeitė. Uždarykite langą ir atverkite jį iš naujo.':'')}</p>}
  {paste!==null?<div className="ex-container-paste"><label>Po vieną konteinerio numerį eilutėje<textarea autoFocus aria-label="Konteinerių numeriai po vieną eilutėje" maxLength={18000} value={paste} onChange={e=>setPaste(e.target.value)}/></label><p>Numeriai pridedami prie šios prekės. Pasikartojantys įklijuoti numeriai praleidžiami.</p><button type="button" disabled={!canAdd} onClick={applyPaste}>Pridėti numerius</button><button type="button" onClick={()=>setPaste(null)}>Nutraukti įklijavimą</button></div>:<div className="ex-container-grid"><table aria-label="Šios prekės konteineriai"><colgroup><col style={{width:20}}/><col style={{width:312.5}}/></colgroup><thead><tr><th/><th>Numeris</th></tr></thead><tbody>{rows.map((row,i)=>{
   const condition=rowCondition(row),disabled=locked||condition.disabled;
   return <tr key={row.sourceIndex==null?'new-'+i:'source-'+row.sourceIndex} tabIndex={0} aria-selected={selected===i} onFocus={()=>setSelected(i)} onClick={()=>setSelected(i)} onDoubleClick={()=>{if(!disabled)setEditing(i)}} onKeyDown={e=>keys(e,i)}><td>{selected===i?'›':''}</td><td>{editing===i&&!disabled?<input autoFocus aria-label={'Konteinerio numeris · '+(i+1)} value={row.number} maxLength={Math.max(17,row.number.length)} onChange={e=>change(i,e.target.value)} onKeyDown={e=>{if(e.key==='Enter'){e.preventDefault();setEditing(null)}}}/>:<span title={condition.reason||row.number}>{row.number||'\u00a0'}</span>}</td></tr>;
  })}{canAdd&&<tr tabIndex={0} aria-label="Pridėti konteinerį" onDoubleClick={add} onKeyDown={e=>{if(['Insert','Enter','+'].includes(e.key)){e.preventDefault();add()}}}><td>+</td><td/></tr>}</tbody></table></div>}
  {rows[selected]?.shared&&<p className="ex-container-note">Bendras {rows[selected].ownerCount} prekėms. Pakeitimas bus taikomas tik šiai prekei.</p>}
  {rows[selected]&&rowCondition(rows[selected]).reason&&<p className="ex-container-note">{rowCondition(rows[selected]).reason}</p>}
  <footer><span>Viso: {rows.filter(r=>r.number.trim()).length}</span><button type="button" onClick={close}>{ctx.readOnly?'Uždaryti':'Nutraukti'}</button></footer>
 </ExNativeDialog>;
}
