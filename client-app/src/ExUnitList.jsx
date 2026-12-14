import React,{useEffect,useRef,useState} from 'react';
import ExNativeDialog from './ExNativeDialog';
import ExUnitChoices from './ExUnitChoices';
import {paperField} from './paperBlankModel';
import {unitRows,applyUnitRows} from './exPaperData';
import {exUnitRowState} from './exUnitModel';
import {commitSupplementDraft} from './supplementLayout';
import {EX_UNIT_COLUMNS,exUnitListGeometry,unitRowViews,firstUnitColumn,applyUnitCell,removeUnitRow,nextUnitCell,unitListKey} from './exUnitList';
import './ExRecipients.css';
import './ExUnitList.css';

export default function ExUnitList({ctx,path,scale,anchor,onClose}){
 const [initial]=useState(ctx.tree),[rows,setRows]=useState(()=>unitRows(ctx.spec,ctx.tree,path));
 const [selected,setSelected]=useState(0),[column,setColumn]=useState(1),[editing,setEditing]=useState(null);
 const [showInactive,setShowInactive]=useState(false),[error,setError]=useState('');
 const grid=useRef(null),pickerRequest=useRef(null),geometry=exUnitListGeometry();
 useEffect(()=>{
  if(!editing){pickerRequest.current=null;return}
  if(pickerRequest.current!==editing.index||editing.column!==2)return;
  const button=grid.current?.querySelector(`[data-unit-row="${editing.index}"] .ex-unit-choice-trigger`);
  if(!button)return;
  pickerRequest.current=null;
  if(!button.disabled)button.click();
 },[editing]);
 // Applicability is independent of whether this particular view is read-only.
 const states=Object.fromEntries(['41','313'].map(kind=>[kind,exUnitRowState(ctx.spec,initial,path,kind,{conditions:ctx.conditions||[]})]));
 const views=unitRowViews(rows,states,{showInactive,readOnly:ctx.readOnly});
 const current=views.visible.find(view=>view.index===selected)||views.visible[0];
 const canAdd=!ctx.readOnly&&rows.filter(row=>!row._main).length<1000;
 const item=paperField(ctx.spec,initial,path+'/goodsItemNumber[1]').value||path.match(/GoodsItem\[(\d+)\]$/)?.[1]||'—';
 const title=`Prekės nr. ${item} papildomi mato vienetai`;
 const focusRow=index=>queueMicrotask(()=>grid.current?.querySelector(`[data-unit-row="${index}"]`)?.focus());
 const viewFor=(index,draft=rows)=>unitRowViews(draft,states,{showInactive:true,readOnly:ctx.readOnly}).visible.find(view=>view.index===index);
 const flush=()=>{
  if(!editing)return rows;
  const view=viewFor(editing.index);
  if(!view)throw new Error('Redaguojama eilutė pasikeitė. Atverkite sąrašą iš naujo.');
  const next=rows.map((row,i)=>i===editing.index?applyUnitCell(row,EX_UNIT_COLUMNS[editing.column].key,editing.value,{editable:view.editable}):row);
  setRows(next);setEditing(null);setError('');return next;
 };
 const select=index=>{try{if(editing&&editing.index!==index)flush();setSelected(index);setError('')}catch(e){setError(e.message)}};
 const begin=(index,cell=firstUnitColumn(rows[index]),choose=false)=>{try{
  const draft=flush(),view=viewFor(index,draft);
  if(!view?.editable)return;
  const nextColumn=Math.max(firstUnitColumn(view.row),Math.min(2,cell));
  pickerRequest.current=choose&&nextColumn===2?index:null;
  setSelected(index);setColumn(nextColumn);setEditing({index,column:nextColumn,value:view.row[EX_UNIT_COLUMNS[nextColumn].key]||''});setError('');
 }catch(e){setError(e.message)}};
 const add=()=>{try{
  if(!canAdd)return;
  const draft=flush(),index=draft.length;
  setRows([...draft,{title:'',quantity:'',unit:''}]);setSelected(index);setColumn(0);setEditing({index,column:0,value:''});setError('');
 }catch(e){setError(e.message)}};
 const remove=()=>{try{
  if(!current||current.row._main||ctx.readOnly)return;
  const draft=flush(),next=removeUnitRow(draft,current.index,{readOnly:ctx.readOnly});
  setRows(next);setEditing(null);const target=Math.max(0,current.index-1);setSelected(target);focusRow(target);setError('');
 }catch(e){setError(e.message)}};
 const apply=()=>{try{
  if(ctx.readOnly){onClose();return}
  const draft=flush(),tree=applyUnitRows(ctx.spec,initial,path,draft,{conditions:ctx.conditions||[],readOnly:ctx.readOnly});
  ctx.onChange(commitSupplementDraft(initial,ctx.tree,tree));onClose();
 }catch(e){setError(e.message)}};
 const key=(event,index,cellEditing=false)=>{
  const view=viewFor(index),position=views.visible.findIndex(row=>row.index===index);
  const action=unitListKey({key:event.key,index:position,count:views.visible.length,column,editing:cellEditing,
   canEdit:view?.editable,canAdd,canRemove:Boolean(view&&!view.row._main&&!ctx.readOnly),ctrlKey:event.ctrlKey,metaKey:event.metaKey});
  if(!action)return;
  // Do not intercept ordinary input arrows/Delete or a child dialog's keys.
  event.preventDefault();event.stopPropagation();
  if(action.action==='cancelCell'){setEditing(null);setError('');focusRow(index);return}
  if(action.action==='apply'){apply();return}
  if(action.action==='add'){add();return}
  if(action.action==='remove'){remove();return}
  if(action.action==='select'){const next=views.visible[action.index].index;select(next);focusRow(next);return}
  if(action.action==='column'){setColumn(action.column);return}
  if(action.action==='edit'){begin(index,Math.max(column,firstUnitColumn(view.row)));return}
  if(action.action==='chooseUnit'){begin(index,2,true);return}
  if(action.action==='commitNext'){try{
   const draft=flush(),available=unitRowViews(draft,states,{showInactive,readOnly:ctx.readOnly}).visible;
   const target=nextUnitCell(available,index,editing.column,{backwards:event.shiftKey});
   if(target){const row=draft[target.rowIndex];setSelected(target.rowIndex);setColumn(target.column);setEditing({index:target.rowIndex,column:target.column,value:row[EX_UNIT_COLUMNS[target.column].key]||''})}
   else focusRow(index);
  }catch(e){setError(e.message)}}
 };
 return <ExNativeDialog title={title} width={geometry.width} height={geometry.height} scale={scale} anchor={anchor} className="ex-recipients-native ex-unit-list-native" onClose={onClose}>
  <div className="ex-recipients-tools">
   <button type="button" aria-label={ctx.readOnly?'Uždaryti sąrašą':'Pritaikyti sąrašą'} title="Pritaikyti ir grįžti (Ctrl+Enter)" onClick={apply}>←</button>
   <button type="button" aria-label="Nauja vienetų eilutė" title="Nauja (Insert)" disabled={!canAdd} onClick={add}>＋</button>
   <button type="button" aria-label="Redaguoti vienetų eilutę" title="Redaguoti (F2)" disabled={!current?.editable} onClick={()=>begin(current.index,firstUnitColumn(current.row))}>a|e</button>
   <button type="button" aria-label="Pašalinti vienetų eilutę" title={current?.row._main?'Pagrindinė eilutė išlieka susieta su blanku.':'Pašalinti (Delete)'} disabled={ctx.readOnly||!current||Boolean(current.row._main)} onClick={remove}>×</button>
  </div>
  {error&&<p role="alert" className="ex-recipient-error">{error}</p>}
  {views.inactive.length>0&&<div className="ex-unit-inactive-notice"><button type="button" aria-expanded={showInactive} onClick={()=>{try{flush();setShowInactive(!showInactive)}catch(e){setError(e.message)}}}>{showInactive?'Slėpti':'Rodyti'} neaktyvius pagrindinius laukus ({views.inactive.length})</button><span>{views.inactive.some(view=>view.hasValue)?'Išsaugotos jų reikšmės išlieka.':'Šiai formai netaikomos eilutės išlieka susietos su blanku.'}</span></div>}
  <div ref={grid} className="ex-recipients-grid ex-unit-list-grid"><table aria-label={title} style={{width:20+geometry.columns.reduce((sum,width)=>sum+width,0)}}><colgroup><col style={{width:20}}/>{geometry.columns.map((width,i)=><col key={i} style={{width}}/>)}</colgroup>
   <thead><tr><th aria-label="Eilutės žymeklis"/>{EX_UNIT_COLUMNS.map(cell=><th key={cell.key} style={{width:'auto'}}>{cell.label}</th>)}</tr></thead><tbody>
    {views.visible.map(view=><tr key={view.row._main||'local-'+view.index} data-unit-row={view.index} tabIndex={0} aria-selected={current?.index===view.index} aria-disabled={!view.editable} onFocus={()=>select(view.index)} onClick={event=>{if(!event.target.closest('input,button'))select(view.index)}} onKeyDown={event=>{if(event.target===event.currentTarget)key(event,view.index)}}>
     <td>{current?.index===view.index?'›':''}</td>{EX_UNIT_COLUMNS.map((cell,i)=>{
      const isEditing=editing?.index===view.index&&editing.column===i;
      return <td key={cell.key} data-active-cell={current?.index===view.index&&column===i?'true':undefined} onClick={()=>setColumn(i)} onDoubleClick={()=>begin(view.index,i)} className={cell.key==='quantity'?'ex-unit-quantity-cell':''}>
       {isEditing?<div className="ex-native-list-cell"><input autoFocus aria-label={`${cell.label||'Aprašymas'} · ${view.row.title||view.index+1}`} aria-invalid={Boolean(error)} value={editing.value} maxLength={Math.max(cell.key==='title'?200:cell.key==='unit'?4:24,editing.value.length)} inputMode={cell.key==='quantity'?'decimal':undefined} onChange={event=>{setEditing({...editing,value:event.target.value});setError('')}} onKeyDown={event=>key(event,view.index,true)}/>{cell.key==='unit'&&<ExUnitChoices root={initial} value={editing.value} onChange={value=>setEditing(current=>current?.index===view.index&&current.column===i?{...current,value}:current)} disabled={!view.editable} label={view.row.title||'Papildomos eilutės mato vienetas'}/>}</div>:<span title={[view.row[cell.key],view.reason].filter(Boolean).join(' · ')}>{view.row[cell.key]||'\u00a0'}{cell.key==='title'&&view.reason&&<small>{view.reason}</small>}</span>}
      </td>;
     })}
    </tr>)}
    {!ctx.readOnly&&<tr tabIndex={0} aria-label="Pridėti vienetų eilutę" onDoubleClick={add} onKeyDown={event=>{if(['Insert','Enter','+'].includes(event.key)){event.preventDefault();add()}}}><td>+</td><td colSpan={3}/></tr>}
   </tbody></table></div>
  <footer><span>Viso: {views.visible.length}</span><button type="button" onClick={onClose}>{ctx.readOnly?'Uždaryti':'Nutraukti'}</button></footer>
 </ExNativeDialog>;
}
