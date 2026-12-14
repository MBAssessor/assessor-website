import React,{useState} from 'react';
import ExNativeDialog from './ExNativeDialog';
import ExRecipientRow from './ExRecipientRow';
import {commitSupplementDraft} from './supplementLayout';
import {exRecipients,emptyRecipient,applyRecipientList,applySingleRecipient,recipientTableValues} from './exRecipients';
import './ExRecipients.css';

export default function ExRecipients({ctx,mode='list',scale=1.25,anchor,onClose,onSelect}){
 const [initial]=useState(ctx.tree),[source]=useState(()=>exRecipients(ctx.spec,ctx.tree));
 const [rows,setRows]=useState(()=>source.rows),[selected,setSelected]=useState(0),[error,setError]=useState(''),[editing,setEditing]=useState(null),[help,setHelp]=useState(false);
 const single=mode==='single',locked=ctx.readOnly||single,chosen=rows[selected];
 const apply=(index=selected)=>{try{
  if(ctx.readOnly){onClose();return}
  if(single&&!rows[index])throw new Error('Pasirinkite vieną gavėją visoms prekėms.');
  if(onSelect){onSelect(rows[index].node);onClose();return}
  const draft=single?applySingleRecipient(ctx.spec,initial,rows[index].node):applyRecipientList(ctx.spec,initial,rows);
  ctx.onChange(commitSupplementDraft(initial,ctx.tree,draft));onClose();
 }catch(e){setError(e.message)}};
 const edit=(index,event)=>{if(!rows[index])return;setSelected(index);const r=event?.currentTarget.getBoundingClientRect();setEditing({index,row:structuredClone(rows[index]),anchor:r?{left:r.left,top:r.bottom}:anchor})};
 const add=event=>{if(locked)return;const r=event?.currentTarget.getBoundingClientRect();setEditing({index:rows.length,row:{node:emptyRecipient(ctx.spec),goods:''},anchor:r?{left:r.left,top:r.bottom}:anchor})};
 const remove=()=>{if(locked||!chosen)return;setRows(rows.filter((_,i)=>i!==selected));setSelected(Math.max(0,selected-1));setError('')};
 const key=(event,index)=>{
  if(event.key==='Enter'){event.preventDefault();single?apply(index):edit(index,event)}
  else if(event.key==='Insert'||event.key==='+'){event.preventDefault();add(event)}
  else if(event.key==='Delete'){event.preventDefault();if(!locked){setRows(rows.filter((_,i)=>i!==index));setSelected(Math.max(0,index-1))}}
  else if(event.key==='ArrowDown'||event.key==='ArrowUp'){event.preventDefault();const next=Math.max(0,Math.min(rows.length-1,index+(event.key==='ArrowDown'?1:-1)));setSelected(next);event.currentTarget.parentElement.children[next]?.focus()}
 };
 return <ExNativeDialog title={onSelect?'Gavėjai – pasirinkti pristatymo vietą':single?'Gavėjai – pasirinkti bendrą gavėją':'Gavėjų (L08) sąrašas'} width={876} height={491} anchor={anchor} scale={scale} onClose={onClose} className="ex-recipients-native">
  <div className="ex-recipients-tools">
   <button type="button" title="Pritaikyti ir grįžti" aria-label="Pritaikyti gavėjų sąrašą" onClick={()=>apply()}>←</button>
   <button type="button" title="Naujas (Insert)" aria-label="Naujas gavėjas" disabled={locked} onClick={add}>＋</button>
   <button type="button" title="Redaguoti (Enter)" aria-label="Gavėjo rekvizitai" disabled={!chosen} onClick={e=>edit(selected,e)}>▤</button>
   <button type="button" title="Pašalinti (Delete)" aria-label="Pašalinti gavėją" disabled={locked||!chosen} onClick={remove}>×</button>
   <button type="button" title="Naudojimo paaiškinimas" className="ex-recipient-help" aria-expanded={help} onClick={()=>setHelp(!help)}>?</button>
  </div>
  {help&&<div className="ex-recipient-help-text">Enter arba dukart spustelėjus atveriama gavėjo eilutė. Insert prideda, Delete pašalina pasirinktą eilutę. Prekių numeriai: 1, 3-5. Rodyklė kairėn pritaiko visą sąrašą; Esc arba lango uždarymas atmeta pakeitimus.</div>}
  {error&&<p role="alert" className="ex-recipient-error">{error}</p>}
  {source.conflict&&<p role="alert" className="ex-recipient-error">Gavėjas yra ir bendrojoje dalyje, ir prie prekių. Patikslinkite priskyrimą.</p>}
  <div className="ex-recipients-grid"><table aria-label="Gavėjų sąrašas"><thead><tr>{['','Eil.Nr.','EORI kodas:','Pavadinimas','Adresas','Prekės'].map((h,i)=><th key={i}>{h}</th>)}</tr></thead><tbody>
   {rows.map((row,i)=><tr key={i} tabIndex={0} aria-selected={selected===i} aria-label={'Gavėjas '+(i+1)} onFocus={()=>setSelected(i)} onClick={()=>setSelected(i)} onDoubleClick={e=>single?apply(i):edit(i,e)} onKeyDown={e=>key(e,i)}><td>{selected===i?'›':''}</td>{recipientTableValues(ctx.spec,row,i).map((v,j)=><td key={j} title={v}>{v}</td>)}</tr>)}
   {!locked&&<tr tabIndex={0} aria-label="Pridėti gavėją" onDoubleClick={add} onKeyDown={e=>{if(['Enter','Insert','+'].includes(e.key)){e.preventDefault();add(e)}}}><td>+</td><td colSpan={5}/></tr>}
  </tbody></table></div>
  <footer>{single&&!ctx.readOnly&&<button type="button" onClick={()=>apply()}>Pasirinkti gavėją</button>}<span>Viso: {rows.length}</span></footer>
  {editing&&<ExRecipientRow ctx={{...ctx,readOnly:locked}} row={editing.row} index={editing.index} numbers={source.items.map(i=>i.number)} anchor={editing.anchor} scale={scale} onClose={()=>setEditing(null)} onSave={row=>{setRows(current=>editing.index===current.length?[...current,row]:current.map((r,i)=>i===editing.index?row:r));setSelected(editing.index);setEditing(null);setError('')}}/>}
 </ExNativeDialog>;
}
