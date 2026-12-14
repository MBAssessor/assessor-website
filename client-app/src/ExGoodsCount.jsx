import React,{useEffect,useMemo,useRef,useState} from 'react';
import FieldDialog from './FieldDialog';
import {useAuth} from './auth';
import {paperField} from './paperBlankModel';
import {previewExGoodsCount,commitExGoodsCount,exGoodsCountContextProblem,exGoodsUndoProblem} from './exGoodsCount';
import './ExGoodsCount.css';

const goodsPath='Declaration/GoodsShipment[1]/GoodsItem';

// Both the native box 5 and the toolbar edit a pending number. The actual
// declaration is changed only by the reviewed count operation.
export function ExGoodsCountField({count,readOnly,onRequest,label='Prekių skaičius',className=''}){
 const [value,setValue]=useState(String(count));
 useEffect(()=>setValue(String(count)),[count]);
 const apply=()=>{const requested=value;setValue(String(count));if(!readOnly&&requested!==String(count))onRequest(requested)};
 return <input className={className} aria-label={label} title="Įrašykite norimą skaičių ir paspauskite Enter arba pereikite į kitą lauką" inputMode="numeric" value={value} readOnly={readOnly} maxLength={6} onChange={e=>setValue(e.target.value)} onBlur={apply} onKeyDown={e=>{if(e.key==='Enter'){e.preventDefault();e.stopPropagation();apply()}if(e.key==='Escape'){e.preventDefault();e.stopPropagation();setValue(String(count))}}}/>;
}

function CountDialog({opened,current,initialCount,removeItem,onClose,onApply,onRefresh}){
 const [count,setCount]=useState(String(initialCount)),[error,setError]=useState('');
 const result=useMemo(()=>{try{return {plan:previewExGoodsCount(opened.spec,opened.tree,{count:removeItem?undefined:count,removeItem,selectedItem:opened.selectedItem,readOnly:opened.readOnly,conditions:opened.conditions})}}catch(e){return {error:e.message}}},[opened,count,removeItem]);
 const problem=exGoodsCountContextProblem(opened,current),plan=result.plan;
 const rows=plan?.removed||[],renumbered=plan?.renumbered||[],references=plan?.referenceChanges||[];
 const apply=()=>{try{const next=commitExGoodsCount(opened,current,plan,{confirmed:true});onApply(next,plan.nextSelected,opened,plan.warnings);onClose()}catch(e){setError(e.message)}};
 return <FieldDialog portal title={removeItem?'Pašalinti pasirinktą prekę':'Prekių skaičius'} className="ex-goods-count-dialog" onClose={onClose} footer={<><button type="button" disabled={Boolean(problem)||!plan||plan.nextTree===opened.tree} onClick={apply}>{rows.length?'Pašalinti nurodytas prekes':'Pritaikyti prekių skaičių'}</button><button type="button" onClick={onClose}>Nutraukti</button></>}>
  {!removeItem&&<label className="ex-goods-count-target">Norimas prekių skaičius <input aria-label="Norimas prekių skaičius" inputMode="numeric" maxLength={6} value={count} onChange={e=>{setCount(e.target.value);setError('')}} disabled={Boolean(problem)}/></label>}
  {plan&&<p>Dabar: <b>{plan.beforeCount}</b>. Po pakeitimo: <b>{plan.afterCount}</b>. Pridedama: <b>{plan.added.length}</b>. Pašalinama: <b>{rows.length}</b>.</p>}
  {(error||result.error||problem)&&<p role="alert">{problem||error||result.error}</p>}
  {problem&&!current.readOnly&&<button type="button" onClick={()=>{setError('');onRefresh()}}>Atnaujinti peržiūrą</button>}
  {!!rows.length&&<div className="ex-goods-count-preview"><table aria-label="Pašalinamos prekės"><thead><tr><th>Prekė</th><th>Kodas</th><th>Aprašymas</th></tr></thead><tbody>{rows.map(row=><tr key={row.item}><td>{row.number||row.item}</td><td>{row.commodityCode||'—'}</td><td>{row.description||'Neužpildyta prekė'}</td></tr>)}</tbody></table></div>}
  {!!renumbered.length&&<details open><summary>Numeracijos pakeitimai ({renumbered.length})</summary><div className="ex-goods-count-preview"><table aria-label="Prekių numeracijos pakeitimai"><thead><tr><th>Buvusi eilė</th><th>Buvęs numeris</th><th>Naujas numeris</th></tr></thead><tbody>{renumbered.map((row,i)=><tr key={i}><td>{row.item}</td><td>{row.from||'Neužpildyta'}</td><td>{row.to}</td></tr>)}</tbody></table></div></details>}
  {!!references.length&&<details open><summary>Konteinerių nuorodų pakeitimai ({references.length})</summary><ul>{references.map((row,i)=><li key={i}>{row.label||row.path}: {row.from} → {row.to}</li>)}</ul></details>}
  {(plan?.warnings||[]).map((warning,i)=><p key={i}>{warning}</p>)}
  {!!plan?.added.length&&<p>Naujos prekės sukuriamos pildymui. Esamų prekių aprašymai, kodai ir kiekiai nekopijuojami.</p>}
  {!!rows.length&&<p>{removeItem?'Pašalinama pasirinkta prekė.':'Mažinant bendrą skaičių šalinamos paskutinės prekės.'} Pakeitimą galima iškart atkurti, kol neatlikote kitų deklaracijos pakeitimų.</p>}
 </FieldDialog>;
}

export default function ExGoodsCount({ctx,item,onApplied,request,onRequestHandled}){
 const {me}=useAuth(),[dialog,setDialog]=useState(null),[undo,setUndo]=useState(null),[error,setError]=useState(''),[notice,setNotice]=useState([]),handled=useRef(null);
 const shipment=paperField(ctx.spec,ctx.tree,'Declaration/GoodsShipment[1]').node;
 const count=(shipment?.children||[]).filter(node=>node.tag==='GoodsItem').length;
 const maximum=paperField(ctx.spec,ctx.tree,goodsPath).schema?.max||999;
 const context={spec:ctx.spec,tree:ctx.tree,selectedItem:item,recordId:ctx.recordId,clientId:me?.client_id,userId:me?.id,readOnly:ctx.readOnly,conditions:ctx.conditions||[]};
 const open=(value,removeItem)=>{if(ctx.readOnly)return;setError('');setDialog({opened:context,initialCount:value,removeItem})};
 useEffect(()=>{if(request&&request!==handled.current){handled.current=request;open(request.count);onRequestHandled?.()}},[request]);
 function applied(next,selected,opened,warnings=[]){if(next!==ctx.tree){setUndo({before:opened.tree,after:next,spec:opened.spec,recordId:opened.recordId,clientId:opened.clientId,userId:opened.userId,selected:opened.selectedItem});ctx.onChange(next)}onApplied?.(selected);setNotice(warnings);setError('')}
 function add(){try{const plan=previewExGoodsCount(ctx.spec,ctx.tree,{count:count+1,selectedItem:item,readOnly:ctx.readOnly,conditions:ctx.conditions});if(plan.requiresConfirmation){open(count+1);return}const next=commitExGoodsCount(context,context,plan,{confirmed:false});applied(next,plan.nextSelected,context,plan.warnings)}catch(e){setError(e.message)}}
 const sameUndoContext=undo&&!ctx.readOnly&&ctx.tree===undo.after&&ctx.spec===undo.spec&&ctx.recordId===undo.recordId&&me?.client_id===undo.clientId&&me?.id===undo.userId;
 const undoProblem=sameUndoContext?exGoodsUndoProblem(ctx.spec,undo.before,undo.after,{conditions:ctx.conditions||[],readOnly:ctx.readOnly}):'';
 const canUndo=sameUndoContext&&!undoProblem;
 function restore(){if(!canUndo)return;ctx.onChange(undo.before);onApplied?.(undo.selected);setUndo(null);setNotice([]);setError('')}
 return <>
  <span className="ex-goods-count-controls"><label>Prekių skaičius <ExGoodsCountField count={count} readOnly={ctx.readOnly} onRequest={value=>open(value)}/></label><button type="button" disabled={ctx.readOnly||count>=maximum} onClick={add}>＋ Pridėti prekę</button><button type="button" disabled={ctx.readOnly||count<=1} onClick={()=>open(count-1,item)}>− Pašalinti pasirinktą</button>{canUndo&&<button type="button" onClick={restore}>Atkurti prekių sąrašą</button>}</span>
  {error&&<span role="alert" className="ex-goods-count-error">{error}</span>}
  {undoProblem&&<span role="status" className="ex-goods-count-error">Atkurti negalima: {undoProblem}</span>}
  {!!notice.length&&<details className="ex-goods-count-notice"><summary>Po kiekio pakeitimo patikrinkite</summary>{notice.map((text,index)=><p key={index}>{text}</p>)}</details>}
  {dialog&&<CountDialog {...dialog} current={context} onClose={()=>setDialog(null)} onApply={applied} onRefresh={()=>setDialog({...dialog,opened:context})}/>}
 </>;
}
