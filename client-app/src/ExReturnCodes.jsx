import React,{useEffect,useRef,useState} from 'react';
import ExNativeDialog from './ExNativeDialog';
import {commitSupplementDraft} from './supplementLayout';
import {RETURN_CODE_COLUMNS,RETURN_CODE_GEOMETRY,returnCodeState,returnCodeAvailability,returnCodeChoices,normalizeReturnCode,normalizeReturnValue,assignLegacyReturnCode,applyReturnCodeRows} from './exReturnCodes';
import catalog from './exReturnCodeCatalog.json';
import './ExRecipients.css';
import './ExReturnCodes.css';

function ReturnCodePicker({value,onChoose,onClose,scale}){
 const [query,setQuery]=useState(''),[selected,setSelected]=useState(0),items=returnCodeChoices(catalog,query);
 const choose=row=>{if(row)onChoose(row.code)};
 return <ExNativeDialog title="BŽŪP papildomi kodai" width={700} height={520} scale={scale} onClose={onClose} className="ex-return-picker">
  <label>Kodas arba pavadinimas <input autoFocus value={query} maxLength={150} onChange={event=>{setQuery(event.target.value);setSelected(0)}} onKeyDown={event=>{if(event.key==='Enter'){event.preventDefault();choose(items[selected])}}}/></label>
  <p>Įdiegtas mdokum žinynas · versija {catalog.source.versions.join(', ')}. Galiojimas deklaracijos dienai nepatvirtintas.</p>
  <div className="ex-return-picker-grid"><table aria-label="BŽŪP kodų žinynas"><thead><tr><th>Kodas</th><th>Pavadinimas</th></tr></thead><tbody>{items.map((row,index)=><tr key={row.code} tabIndex={0} aria-selected={index===selected} onClick={()=>setSelected(index)} onFocus={()=>setSelected(index)} onDoubleClick={()=>choose(row)} onKeyDown={event=>{
   if(event.key==='Enter'){event.preventDefault();choose(row)}
   if(['ArrowUp','ArrowDown','Home','End'].includes(event.key)){event.preventDefault();const target=event.key==='Home'?0:event.key==='End'?items.length-1:Math.max(0,Math.min(items.length-1,index+(event.key==='ArrowDown'?1:-1)));setSelected(target);event.currentTarget.parentElement.children[target]?.focus()}
  }}><td>{row.code}{row.code===value?' ✓':''}</td><td>{row.label}</td></tr>)}</tbody></table>{!items.length&&<p>Kodų nerasta.</p>}</div>
  <footer><button type="button" disabled={!items[selected]} onClick={()=>choose(items[selected])}>Pasirinkti</button><button type="button" onClick={onClose}>Nutraukti</button></footer>
 </ExNativeDialog>;
}

export default function ExReturnCodes({ctx,path,scale,anchor,onClose}){
 const [initial]=useState(ctx.tree),[source]=useState(()=>{try{return returnCodeState(ctx.spec,ctx.tree,path)}catch(error){return {rows:[],error:error.message}}});
 const [rows,setRows]=useState(source.rows),[selected,setSelected]=useState(0),[editing,setEditing]=useState(null);
 const [conversion,setConversion]=useState(null),[picker,setPicker]=useState(null),[error,setError]=useState('');
 const grid=useRef(null),pendingFocus=useRef(null),stale=ctx.tree!==initial;
 const availability=returnCodeAvailability(ctx.spec,initial,path,{readOnly:ctx.readOnly,conditions:ctx.conditions||[]});
 const locked=Boolean(source.error)||stale||!availability.editable;
 useEffect(()=>{if(pendingFocus.current==null||editing||picker||conversion)return;grid.current?.querySelector(`[data-return-row="${pendingFocus.current}"]`)?.focus();pendingFocus.current=null},[editing,picker,conversion,rows]);
 const flush=()=>{
  if(!editing)return rows;
  if(locked)throw new Error('Sąrašo redaguoti negalima.');
  const value=editing.key==='code'?normalizeReturnCode(editing.value):normalizeReturnValue(editing.value);
  const next=rows.map((row,index)=>index===editing.index?{...row,[editing.key]:value}:row);
  setRows(next);setEditing(null);setError('');return next;
 };
 const legacy=index=>{
  try{const draft=flush(),row=draft[index];if(!row)return;let value='';try{value=normalizeReturnValue(row.legacyQuantity)}catch{}
   setSelected(index);setConversion({index,code:row.mode==='native'?row.code:'',value:row.mode==='native'?row.value:value,error:'',legacyTitle:row.legacyTitle,legacyQuantity:row.legacyQuantity,native:row.mode==='native'});
  }catch(error){setError(error.message)}
 };
 const begin=(index,key='code')=>{try{
  if(rows[index]?.mode==='legacy'){legacy(index);return}
  if(locked)return;
  const draft=flush(),row=draft[index];if(!row)return;
  if(row.mode==='legacy'){legacy(index);return}
  setSelected(index);setEditing({index,key,value:row[key]});setError('');
 }catch(error){setError(error.message)}};
 const choose=index=>{try{
  if(locked)return;
  // A partial code is a useful picker starting point, not a committed value.
  // Keep that cell draft while the picker is open so cancelling loses nothing.
  const draft=editing?.index===index&&editing.key==='code'?rows:flush();if(!draft[index])return;
  if(draft[index].mode==='legacy'){legacy(index);return}
  setSelected(index);setPicker({index,legacy:false});setError('');
 }catch(error){setError(error.message)}};
 const add=()=>{try{
  if(locked||rows.length>=1000)return;
  const draft=flush(),index=draft.length;
  setRows([...draft,{sourceIndex:null,mode:'native',code:'',value:'',hasLegacy:false,legacyTitle:'',legacyQuantity:''}]);setSelected(index);setEditing({index,key:'code',value:''});
 }catch(error){setError(error.message)}};
 const remove=()=>{try{
  if(locked||!rows[selected])return;
  const draft=flush(),next=draft.filter((_,index)=>index!==selected),index=Math.max(0,selected-1);
  setRows(next);setSelected(index);setEditing(null);pendingFocus.current=index;
 }catch(error){setError(error.message)}};
 const select=index=>{try{if(editing&&editing.index!==index)flush();setSelected(index)}catch(error){setError(error.message)}};
 const apply=()=>{try{
  if(ctx.readOnly){onClose();return}
  if(locked)throw new Error(stale?'Deklaracija pasikeitė. Atverkite sąrašą iš naujo.':availability.reason||source.error);
  const draft=flush(),next=applyReturnCodeRows(ctx.spec,initial,path,draft,catalog,{readOnly:ctx.readOnly,conditions:ctx.conditions||[]});
  ctx.onChange(commitSupplementDraft(initial,ctx.tree,next));onClose();
 }catch(error){setError(error.message)}};
 const rowKey=(event,index)=>{
  if(event.target!==event.currentTarget)return;
  if(['ArrowUp','ArrowDown','Home','End'].includes(event.key)){event.preventDefault();const target=event.key==='Home'?0:event.key==='End'?rows.length-1:Math.max(0,Math.min(rows.length-1,index+(event.key==='ArrowDown'?1:-1)));select(target);event.currentTarget.parentElement.children[target]?.focus()}
  if(event.key==='F2'||event.key==='Enter'){event.preventDefault();if(event.ctrlKey||event.metaKey)apply();else begin(index)}
  if(event.key==='F3'){event.preventDefault();choose(index)}
  if(event.key==='Insert'||event.key==='+'){event.preventDefault();add()}
  if(event.key==='Delete'){event.preventDefault();remove()}
 };
 const cellKey=(event,index)=>{
  if(event.key==='Escape'){event.preventDefault();event.stopPropagation();pendingFocus.current=index;setEditing(null);setError('')}
  if(event.key==='F3'){event.preventDefault();event.stopPropagation();choose(index)}
  if(event.key==='Enter'||event.key==='Tab'){event.preventDefault();event.stopPropagation();try{
   if(event.ctrlKey||event.metaKey){apply();return}
   const key=editing.key,draft=flush();
   if(key==='code'&&!event.shiftKey)setEditing({index,key:'value',value:draft[index].value});
   else if(key==='value'&&event.shiftKey)setEditing({index,key:'code',value:draft[index].code});
   else pendingFocus.current=index;
  }catch(error){setError(error.message)}}
 };
 const assign=()=>{try{
  if(locked)throw new Error('Sąrašo redaguoti negalima.');
  const next=assignLegacyReturnCode(rows[conversion.index],conversion.code,conversion.value,catalog);
  setRows(current=>current.map((row,index)=>index===conversion.index?next:row));pendingFocus.current=conversion.index;setConversion(null);setError('');
 }catch(error){setConversion(current=>({...current,error:error.message}))}};
 return <>
  <ExNativeDialog title="Papildomi kodai eksporto grąžinamosioms išmokoms" width={RETURN_CODE_GEOMETRY.width} height={RETURN_CODE_GEOMETRY.height} scale={scale} anchor={anchor} onClose={onClose} className="ex-recipients-native ex-return-codes-native">
   <div className="ex-recipients-tools"><button type="button" aria-label="Pritaikyti papildomus kodus" title="Pritaikyti ir grįžti (Ctrl+Enter)" disabled={locked&&!ctx.readOnly} onClick={apply}>←</button><button type="button" aria-label="Naujas papildomas kodas" title="Naujas (Insert)" disabled={locked||rows.length>=1000} onClick={add}>＋</button><button type="button" aria-label="Redaguoti papildomą kodą" title="Redaguoti (F2)" disabled={locked||!rows[selected]} onClick={()=>begin(selected)}>a|e</button><button type="button" aria-label="Pašalinti papildomą kodą" title="Pašalinti (Delete)" disabled={locked||!rows[selected]} onClick={remove}>×</button><button type="button" aria-label="Peržiūrėti ankstesnį laisvą įrašą" title="Ankstesnis laisvas įrašas" disabled={!rows[selected]?.hasLegacy} onClick={()=>legacy(selected)}>ⓘ</button></div>
   <p className="ex-return-local-note">Vietiniai blanko duomenys. Šie kodai EX deklaracijos XML nepapildo.</p>
   {rows.some(row=>row.mode==='legacy')&&<p className="ex-return-legacy-note">Ankstesni laisvi įrašai išsaugoti. Atverkite eilutę, kad aiškiai priskirtumėte žinyno kodą.</p>}
   {(source.error||error||stale)&&<p className="ex-recipient-error" role="alert">{source.error||error||(stale?'Deklaracija pasikeitė. Atverkite sąrašą iš naujo.':'')}</p>}
   <div ref={grid} className="ex-recipients-grid ex-return-codes-grid"><table aria-label="BŽŪP papildomų kodų sąrašas"><colgroup><col style={{width:20}}/>{RETURN_CODE_COLUMNS.map(column=><col key={column.key} style={{width:column.width*1.25}}/>)}</colgroup><thead><tr><th/>{RETURN_CODE_COLUMNS.map(column=><th key={column.key} style={{width:'auto'}} title={column.key==='code'?'Žinyno kodas (6 ženklai)':''}>{column.label}</th>)}</tr></thead><tbody>{rows.map((row,index)=><tr key={row.sourceIndex==null?'new-'+index:'source-'+row.sourceIndex} data-return-row={index} tabIndex={0} aria-selected={selected===index} className={row.mode==='legacy'?'ex-return-legacy-row':''} onFocus={()=>select(index)} onClick={event=>{if(!event.target.closest('input,button'))select(index)}} onKeyDown={event=>rowKey(event,index)}><td>{selected===index?'›':''}</td>{RETURN_CODE_COLUMNS.map(column=>{
    const isEditing=editing?.index===index&&editing.key===column.key,value=row.mode==='legacy'?(column.key==='code'?row.legacyTitle:row.legacyQuantity):row[column.key];
    const label=column.key==='code'?catalog.codes.find(item=>item.code===value)?.label:'';
    return <td key={column.key} className={column.key==='value'?'ex-return-value':''} onDoubleClick={()=>begin(index,column.key)}>{isEditing?<div className="ex-native-list-cell"><input autoFocus aria-label={`${column.key==='code'?'Kodas':'Kiekis'} · ${index+1}`} aria-invalid={Boolean(error)} value={editing.value} maxLength={Math.max(column.key==='code'?6:15,editing.value.length)} inputMode={column.key==='value'?'decimal':undefined} onChange={event=>{setEditing({...editing,value:event.target.value});setError('')}} onKeyDown={event=>cellKey(event,index)}/>{column.key==='code'&&<button type="button" aria-label="Parinkti mdokum kodą" title="Parinkti kodą (F3)" onClick={()=>choose(index)}>↓</button>}</div>:<span title={[value,label,row.mode==='legacy'?'Ankstesnis laisvas įrašas':''].filter(Boolean).join(' · ')}>{value||'\u00a0'}{row.mode==='legacy'&&column.key==='code'&&<small>Laisvas įrašas</small>}</span>}</td>;
   })}</tr>)}{!locked&&<tr tabIndex={0} aria-label="Pridėti papildomą kodą" onDoubleClick={add} onKeyDown={event=>{if(['Enter','Insert','+'].includes(event.key)){event.preventDefault();add()}}}><td>+</td><td colSpan={2}/></tr>}</tbody></table></div>
   <footer><span>Viso: {rows.length}</span><button type="button" onClick={onClose}>{ctx.readOnly?'Uždaryti':'Nutraukti'}</button></footer>
  </ExNativeDialog>
  {conversion&&<ExNativeDialog title={locked||conversion.native?'Ankstesnis laisvas įrašas':'Priskirti kodą ankstesniam įrašui'} width={580} height={380} scale={scale} onClose={()=>setConversion(null)} className="ex-return-conversion">
   <p>{locked||conversion.native?'Originalus aprašymas ir kiekis išsaugoti.':'Originalus aprašymas ir kiekis bus išsaugoti. Naują kodą bei kiekį patvirtinate atskirai.'}</p><dl><dt>Ankstesnis aprašymas</dt><dd>{conversion.legacyTitle||'—'}</dd><dt>Ankstesnis kiekis</dt><dd>{conversion.legacyQuantity||'—'}</dd></dl>
   <label>Kodas <div><input aria-label="Priskiriamas kodas" value={conversion.code} maxLength={6} readOnly={locked||conversion.native} onChange={event=>setConversion({...conversion,code:event.target.value,error:''})} onKeyDown={event=>{if(event.key==='F3'&&!locked&&!conversion.native){event.preventDefault();setPicker({index:conversion.index,legacy:true})}}}/><button type="button" aria-label="Parinkti kodą ankstesniam įrašui" disabled={locked||conversion.native} onClick={()=>setPicker({index:conversion.index,legacy:true})}>↓</button></div></label>
   <label>Kiekis <input aria-label="Priskiriamas kiekis" inputMode="decimal" value={conversion.value} maxLength={15} readOnly={locked||conversion.native} onChange={event=>setConversion({...conversion,value:event.target.value,error:''})}/></label>
   {conversion.error&&<p role="alert">{conversion.error}</p>}<footer>{!conversion.native&&<button type="button" disabled={locked} onClick={assign}>Priskirti kodą</button>}<button type="button" onClick={()=>setConversion(null)}>{locked||conversion.native?'Uždaryti':'Nutraukti'}</button></footer>
  </ExNativeDialog>}
  {picker&&<ReturnCodePicker scale={scale} value={picker.legacy?conversion?.code:rows[picker.index]?.code} onClose={()=>{pendingFocus.current=picker.index;setPicker(null)}} onChoose={code=>{
   if(locked)return;
   if(picker.legacy)setConversion(current=>current?{...current,code,error:''}:current);
   else {setRows(current=>current.map((row,index)=>index===picker.index?{...row,code}:row));setEditing(null)}
   pendingFocus.current=picker.index;setPicker(null);
  }}/>} 
 </>;
}
