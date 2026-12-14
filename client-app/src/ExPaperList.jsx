import React,{useState} from 'react';
import FieldDialog from './FieldDialog';
import {paperField} from './paperBlankModel';
import {commitSupplementDraft} from './supplementLayout';
import {unitRows,applyUnitRows,localRows,setLocalRows} from './exPaperData';
import {exUnitRowState} from './exUnitModel';
import ExUnitChoices from './ExUnitChoices';

const units=[['title','Laukelis / aprašymas',200],['quantity','Kiekis',24],['unit','Matavimo vienetas',4]];
const returnCodes=[['title','Pavad.',200],['quantity','Kiekis',24]];
const cargo=[['description','Prekės aprašymas / ženklinimas',512],['packages','Vietų skaičius',12],['package_type','Pakuotė',10],['country','Šalis',2],['gross_mass','Bruto masė (kg)',24],['service_mark','Tarnybinės žymos',100],['commodity_code','Prekės kodas',10],['preference','Preferencija',10],['tax_rate','Mokesčio norma',24],['tax_amount','Mokesčio suma',24]];
export default function ExPaperList({ctx,path,kind,onClose}){
 const isUnit=kind==='units',isReturn=kind==='return',compact=isUnit||isReturn,key=isUnit?'additional_units':isReturn?'additional_return_codes':'cargo_description',columns=isUnit?units:isReturn?returnCodes:cargo;
 const [initial]=useState(ctx.tree),[rows,setRows]=useState(()=>isUnit?unitRows(ctx.spec,ctx.tree,path):localRows(paperField(ctx.spec,ctx.tree,path).node,key)),[error,setError]=useState('');
 const itemNumber=paperField(ctx.spec,ctx.tree,path+'/goodsItemNumber[1]').value;
 const title=isUnit?`Prekės nr. ${itemNumber} papildomi mato vienetai`:isReturn?'Papildomi kodai eksporto grąžinamosioms išmokoms':'31 · Krovinio specifikacija';
 const change=(i,k,v)=>setRows(current=>current.map((row,j)=>i===j?{...row,[k]:v}:row));
 const close=()=>onClose();
 const apply=()=>{try{
  if(ctx.readOnly)return;
  const draft=isUnit?applyUnitRows(ctx.spec,initial,path,rows,{conditions:ctx.conditions||[],readOnly:ctx.readOnly}):setLocalRows(ctx.spec,initial,path,key,rows);
  ctx.onChange(commitSupplementDraft(initial,ctx.tree,draft));onClose();
 }catch(e){setError(e.message)}};
 return <FieldDialog portal title={title} className={'ex-paper-list '+(compact?'ex-unit-list'+(isReturn?' ex-return-list':''):'ex-cargo-list')} onClose={close} footer={<>{!ctx.readOnly&&<button type="button" onClick={apply}>Pritaikyti</button>}<button type="button" onClick={close}>{ctx.readOnly?'Uždaryti':'Nutraukti'}</button></>}>
  {error&&<p role="alert">{error}</p>}
  <div className="ex-paper-list-tools">{!ctx.readOnly&&<button type="button" disabled={rows.length>=(isUnit?1002:1000)} onClick={()=>setRows([...rows,Object.fromEntries(columns.map(([key])=>[key,'']))])}>Pridėti eilutę</button>}<span>Įrašų: {rows.length}</span></div>
  <div className="ex-paper-list-scroll"><table><thead><tr>{!compact&&<th>Nr.</th>}{columns.map(([key,label])=><th key={key}>{isUnit&&key==='title'?'':isUnit&&key==='unit'?'Mato vnt.':label}</th>)}{!ctx.readOnly&&<th/>}</tr></thead><tbody>{rows.map((row,i)=>{
   const state=isUnit&&row._main?exUnitRowState(ctx.spec,initial,path,row._main,{conditions:ctx.conditions||[],readOnly:ctx.readOnly}):{editable:!ctx.readOnly,reason:''};
   return <tr key={row._main||i}>{!compact&&<td>{i+1}</td>}{columns.map(([key,label,length])=>{
    const locked=!state.editable||(isUnit&&Boolean(row._main)&&key==='title');
    const input=<input aria-label={`${label} · ${i+1}`} title={state.reason||label} value={row[key]||''} maxLength={Math.max(length,String(row[key]||'').length)} inputMode={isUnit&&key==='quantity'?'decimal':undefined} readOnly={locked} onChange={e=>change(i,key,e.target.value)}/>;
    return <td key={key}>{isUnit&&key==='unit'?<span className="ex-unit-list-cell">{input}<ExUnitChoices root={initial} value={row.unit} onChange={v=>change(i,'unit',v)} disabled={locked} label={`${row.title||'Papildoma eilutė '+(i-1)} · Mato vienetas`}/></span>:input}{isUnit&&key==='title'&&state.reason&&<small className="ex-unit-row-notice">{state.reason}</small>}</td>;
   })}{!ctx.readOnly&&<td>{!row._main&&<button type="button" aria-label={`Pašalinti eilutę ${i+1}`} onClick={()=>setRows(rows.filter((_,j)=>i!==j))}>×</button>}</td>}</tr>;
  })}</tbody></table></div>
 </FieldDialog>;
}
