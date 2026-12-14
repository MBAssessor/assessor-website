import React,{useLayoutEffect,useRef,useState} from 'react';
import ExNativeDialog from './ExNativeDialog';
import FieldCodeChoices from './FieldCodeChoices';
import {commitSupplementDraft} from './supplementLayout';
import {nativeListState,nativeCell,setNativeCell,newNativeRow,applyNativeList} from './exNativeLists';
import {conditionalFieldState} from './bdTypeModel';
import './ExRecipients.css';

export default function ExNativeList({ctx,path,kind,scale,anchor,single=false,onClose}){
 const [initial]=useState(ctx.tree),[source]=useState(()=>nativeListState(ctx.spec,ctx.tree,path,kind));
 const [rows,setRows]=useState(source.rows),[selected,setSelected]=useState(0),[editing,setEditing]=useState(null),[error,setError]=useState('');
 const {definition,schema}=source,locked=ctx.readOnly||single;
 const grid=useRef(null),pendingFocus=useRef(null);
 const cellState=(row,i,j)=>conditionalFieldState(ctx.conditions,path.replace(/\[\d+\]$/,'')+`[${i+1}]/${definition.columns[j][0]}[1]`,nativeCell(row,definition.columns[j][0]));
 const firstEditable=(row,i,start=0)=>definition.columns.findIndex((_,j)=>j>=start&&!cellState(row,i,j).disabled);
 const focusRow=i=>{pendingFocus.current=i;setSelected(i);setEditing(null)};
 useLayoutEffect(()=>{
  if(editing&&(locked||cellState(rows[editing[0]],editing[0],editing[1]).disabled)){focusRow(editing[0]);return}
  if(pendingFocus.current===null)return;
  const index=pendingFocus.current;pendingFocus.current=null;
  grid.current?.querySelectorAll('tbody > tr')[index]?.focus();
 },[rows,editing,selected,locked,ctx.conditions]);
 const edit=(i,j=0)=>{if(locked||!rows[i])return;const column=firstEditable(rows[i],i,j);setSelected(i);column<0?focusRow(i):setEditing([i,column])};
 const add=()=>{if(locked||rows.length>=schema.max)return;const row=newNativeRow(schema,rows),i=rows.length,column=firstEditable(row,i);setRows([...rows,row]);setSelected(i);if(column<0)focusRow(i);else setEditing([i,column])};
 const change=(i,tag,text)=>setRows(current=>current.map((r,j)=>i===j?setNativeCell(r,schema,tag,text):r));
 const remove=()=>{if(locked||!rows[selected])return;setRows(rows.filter((_,i)=>i!==selected));focusRow(Math.max(0,selected-1))};
 const moveEditor=(event,i,j)=>{
  if(event.key==='F3'&&!event.ctrlKey&&!event.altKey&&!event.metaKey){
   const picker=event.currentTarget.parentElement.querySelector('button');
   if(picker){event.preventDefault();event.stopPropagation();picker.click()}
   return;
  }
  if(event.isComposing||event.nativeEvent?.isComposing||event.ctrlKey||event.altKey||event.metaKey||!['Enter','Tab'].includes(event.key))return;
  event.preventDefault();event.stopPropagation();
  const step=event.key==='Tab'&&event.shiftKey?-1:1,width=definition.columns.length;
  for(let cell=i*width+j+step;cell>=0&&cell<rows.length*width;cell+=step){
   const row=Math.floor(cell/width),column=cell%width;
   if(!cellState(rows[row],row,column).disabled){setSelected(row);setEditing([row,column]);return}
  }
  // At the table boundary keep a real, keyboard-operable target. Never leave
  // focus on an editor that React removes. Native form-wide tab order differs.
  focusRow(i);
 };
 const apply=()=>{try{
  if(ctx.readOnly){onClose();return}
  if(single&&!rows[selected])throw new Error('Pasirinkite paliekamą eilutę.');
  ctx.onChange(commitSupplementDraft(initial,ctx.tree,applyNativeList(ctx.spec,initial,path,kind,single?[rows[selected]]:rows,!single)));onClose();
 }catch(e){setError(e.message)}};
 const key=(e,i)=>{if(e.target!==e.currentTarget)return;
  if(e.key==='Insert'||e.key==='+'){e.preventDefault();add()}
  if(e.key==='Enter'||e.key==='F2'){e.preventDefault();edit(i)}
  if(e.key==='Delete'){e.preventDefault();remove()}
  if(['ArrowUp','ArrowDown'].includes(e.key)){e.preventDefault();const n=Math.max(0,Math.min(rows.length-1,i+(e.key==='ArrowDown'?1:-1)));setSelected(n);e.currentTarget.parentElement.children[n]?.focus()}
 };
 return <ExNativeDialog title={definition.title+(single?' – viena eilutė':'')} width={definition.width} height={491} scale={scale} anchor={anchor} className="ex-recipients-native ex-native-list" onClose={onClose}>
  <div className="ex-recipients-tools"><button type="button" aria-label="Pritaikyti sąrašą" title="Pritaikyti ir grįžti" onClick={apply}>←</button><button type="button" aria-label="Nauja eilutė" title="Nauja (Insert)" disabled={locked||rows.length>=schema.max} onClick={add}>＋</button><button type="button" aria-label="Redaguoti eilutę" title="Redaguoti (F2)" disabled={locked||!rows[selected]} onClick={()=>edit(selected)}>a|e</button><button type="button" aria-label="Pašalinti eilutę" title="Pašalinti (Delete)" disabled={locked||!rows[selected]} onClick={remove}>×</button></div>
  {error&&<p role="alert" className="ex-recipient-error">{error}</p>}
  <div ref={grid} className="ex-recipients-grid"><table aria-label={definition.title} style={{minWidth:0,width:definition.width-30}}><colgroup><col style={{width:16}}/>{definition.columns.map(([tag,,width])=><col key={tag} style={{width}}/>)}</colgroup><thead><tr><th/>{definition.columns.map(([tag,label])=><th key={tag} style={{width:'auto'}}>{label}</th>)}</tr></thead><tbody>
   {rows.map((row,i)=><tr key={nativeCell(row,'sequenceNumber')} tabIndex={0} aria-selected={selected===i} onFocus={()=>setSelected(i)} onClick={()=>setSelected(i)} onKeyDown={e=>key(e,i)}><td>{selected===i?'›':''}</td>{definition.columns.map(([tag,label],j)=>{
    const field=schema.children.find(s=>s.tag===tag),value=nativeCell(row,tag),condition=cellState(row,i,j);
    return <td key={tag} onDoubleClick={()=>{if(!condition.disabled)edit(i,j)}}>{editing?.[0]===i&&editing?.[1]===j&&!locked?<div className="ex-native-list-cell"><input title={field.codelist?label+' (F3)':label} autoFocus aria-label={label+' – '+(i+1)} value={value} maxLength={Number(field.facets?.maxLength||field.facets?.length)||undefined} disabled={condition.disabled} onChange={e=>change(i,tag,e.target.value)} onKeyDown={e=>moveEditor(e,i,j)}/>{field.codelist&&!condition.disabled&&<FieldCodeChoices portal schema={field} spec={ctx.spec} root={ctx.tree} goods={ctx.goods} value={value} onChange={v=>change(i,tag,v)}/>}</div>:<span title={value}>{value||'\u00a0'}</span>}</td>;
   })}</tr>)}
   {!locked&&<tr tabIndex={0} aria-label="Pridėti eilutę" onDoubleClick={add} onKeyDown={e=>{if(['Insert','Enter','+'].includes(e.key)){e.preventDefault();add()}}}><td>+</td><td colSpan={definition.columns.length}/></tr>}
  </tbody></table></div><footer><span>Viso: {rows.length}</span></footer>
 </ExNativeDialog>;
}
