import React,{useState} from 'react';
import FieldDialog from './FieldDialog';
import {EX_COST_SHIPMENT_PATH,exGoods,validateManualCosts} from './exEditorMetadata.js';

const stateOf=(value,present)=>!present?'unavailable':value===null?'known-empty':'known';
const id=()=>crypto.randomUUID();
const emptyCosts=()=>({shipment_path:EX_COST_SHIPMENT_PATH,mode:'manual',lines:[]});

export default function ExAdditionalCosts({tree,metadata,context,readOnly=false,busy=false,currency='',onApply}){
 const [draft,setDraft]=useState(null),[snapshot,setSnapshot]=useState(null),[error,setError]=useState(''),[confirmEmpty,setConfirmEmpty]=useState(false);
 const goods=exGoods(tree).filter(g=>g.path.startsWith(EX_COST_SHIPMENT_PATH+'/GoodsItem['));
 const identities=metadata?.goods_identity_v1||[];
 const available=metadata?.mif_non_insurance_costs_v1;
 function open(){if(busy)return;setDraft(structuredClone(available||emptyCosts()));setSnapshot({tree,metadata,context});setError('');setConfirmEmpty(false)}
 function close(){setDraft(null);setSnapshot(null);setError('');setConfirmEmpty(false)}
 function updateLine(index,change){setDraft(current=>({...current,lines:current.lines.map((line,i)=>i===index?{...line,...change}:line)}))}
 function setTotal(index,state){setDraft(current=>({...current,lines:current.lines.map((line,i)=>{
  if(i!==index)return line;
  const next={...line};if(state==='unavailable')delete next.total_amount_text;
  else next.total_amount_text=state==='known-empty'?null:'';
  return next;
 })}));}
 function setItem(index,goodsId,state,value){
  setDraft(current=>({...current,lines:current.lines.map((line,i)=>i!==index?line:{...line,items:[...line.items.filter(item=>item.goods_id!==goodsId),...(state==='unavailable'?[]:[{goods_id:goodsId,amount_text:state==='known-empty'?null:value}])]})}));
 }
 function save(){
  if(!draft||readOnly||busy)return;
  if(!snapshot||snapshot.tree!==tree||snapshot.metadata!==metadata||snapshot.context!==context){setError('Blankas pasikeitė. Atverkite papildomas išlaidas iš naujo.');return}
  if(!draft.lines.length&&!confirmEmpty){setError('Tuščią išlaidų sąrašą patvirtinkite atskirai.');return}
  try{validateManualCosts(draft,identities,tree);onApply(draft,snapshot);close()}
  catch(e){setError(e.message)}
 }
 return <>
  <button type="button" disabled={busy} onClick={open}>12 MIF · Papildomos išlaidos (rankiniu būdu)</button>
  {draft&&<FieldDialog title="12 MIF · Papildomos išlaidos" closeLabel="Nutraukti" onClose={close}>
   <p>Ne draudimo papildomos išlaidos. Šios sumos įvedamos ranka, nepaskirstomos ir automatiškai neperrašomos į XML, D42 ar mokesčius. Valiuta: <strong>{currency||'nenurodyta'}</strong> (bendras deklaracijos sąskaitos valiutos laukas).</p>
   {!available&&<p role="status">Išlaidų šaltinis nepasiekiamas. Dar neįvesta ir nepatvirtinta tuščia.</p>}
   {!draft.lines.length&&<p>Rankinių išlaidų eilučių nėra.</p>}
   {draft.lines.map((line,index)=><section key={line.line_id} style={{padding:12,border:'1px solid #64748b',margin:'12px 0'}} aria-label={`Išlaidų eilutė ${index+1}`}>
    <h4>Išlaidų eilutė {index+1}</h4>
    <label>Aprašymas <input aria-label={`Išlaidų eilutė ${index+1}: aprašymas`} maxLength={120} disabled={readOnly||busy} value={line.label} onChange={e=>updateLine(index,{label:e.target.value})}/></label>
    <label>Bendra suma – būsena <select aria-label={`Išlaidų eilutė ${index+1}: bendra suma – būsena`} disabled={readOnly||busy} value={stateOf(line.total_amount_text,Object.hasOwn(line,'total_amount_text'))} onChange={e=>setTotal(index,e.target.value)}>
     <option value="unavailable">Neįvesta</option><option value="known-empty">Patvirtinta tuščia</option><option value="known">Įvesta suma</option>
    </select></label>
    {stateOf(line.total_amount_text,Object.hasOwn(line,'total_amount_text'))==='known'&&<label>Bendra suma <input aria-label={`Išlaidų eilutė ${index+1}: bendra suma`} disabled={readOnly||busy} value={line.total_amount_text} onChange={e=>updateLine(index,{total_amount_text:e.target.value})} inputMode="decimal" placeholder="0 arba 0012.3400"/></label>}
    <p>Prekių dalys įvedamos atskirai. Neįvesta reikšmė nėra nulis; eilučių ir prekių sumos čia automatiškai nesulyginamos.</p>
    {goods.map((good,goodsIndex)=>{
     const goodsId=identities.find(identity=>identity.path===good.path)?.goods_id;
     if(!goodsId)return <p key={good.path} role="alert">Prekės tapatybė nepasiekiama: {goodsIndex+1}</p>;
     const item=line.items.find(item=>item.goods_id===goodsId),state=stateOf(item?.amount_text,Boolean(item));
     return <div key={goodsId} style={{margin:'8px 0'}}>
      <label>Prekė {goodsIndex+1}: būsena <select aria-label={`Išlaidų eilutė ${index+1}: prekė ${goodsIndex+1} – būsena`} disabled={readOnly||busy} value={state} onChange={e=>setItem(index,goodsId,e.target.value,'')}>
       <option value="unavailable">Neįvesta</option><option value="known-empty">Patvirtinta tuščia</option><option value="known">Įvesta suma</option>
      </select></label>
      {state==='known'&&<label>Prekė {goodsIndex+1}: suma <input aria-label={`Išlaidų eilutė ${index+1}: prekė ${goodsIndex+1} – suma`} disabled={readOnly||busy} value={item.amount_text} onChange={e=>setItem(index,goodsId,'known',e.target.value)} inputMode="decimal" placeholder="0 arba 0012.3400"/></label>}
     </div>;
    })}
    {!readOnly&&<button type="button" disabled={busy} onClick={()=>setDraft(current=>({...current,lines:current.lines.filter((_,i)=>i!==index)}))}>Pašalinti išlaidų eilutę {index+1}</button>}
   </section>)}
   {!readOnly&&<>
    <button type="button" disabled={busy||draft.lines.length>=100} onClick={()=>setDraft(current=>({...current,lines:[...current.lines,{line_id:id(),label:'',items:[]}]}))}>Pridėti išlaidų eilutę</button>
    {!draft.lines.length&&<label style={{display:'block',margin:'12px 0'}}><input type="checkbox" checked={confirmEmpty} onChange={e=>setConfirmEmpty(e.target.checked)}/> Patvirtinu, kad ne draudimo papildomų išlaidų nėra</label>}
    <p><button type="button" disabled={busy||(!draft.lines.length&&!confirmEmpty)} onClick={save}>Išsaugoti rankines išlaidas</button></p>
   </>}
   {error&&<p role="alert">{error}</p>}
  </FieldDialog>}
 </>;
}
