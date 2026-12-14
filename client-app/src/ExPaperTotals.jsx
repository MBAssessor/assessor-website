import React,{useState} from 'react';
import FieldDialog from './FieldDialog';
import {exPaperTotals,applyExInvoiceTotal,applyExPackageTotal} from './exPaperTotals';
import {paperField} from './paperBlankModel';
import {paperValue} from './exPaperData';
export default function ExPaperTotals({ctx,onClose}){
 const totals=exPaperTotals(ctx.spec,ctx.tree),[error,setError]=useState('');
 const apply=action=>{try{ctx.onChange(action(ctx.spec,ctx.tree));setError('')}catch(e){setError(e.message)}};
 return <FieldDialog portal title="Σ · Prekių sumos" className="ex-paper-list ex-unit-list" onClose={onClose}>
  <p>Skaičiuojama iš {totals.count} šio blanko prekių. Pasirinkite, kurią sumą įrašyti į blanką.</p>
  {error&&<p role="alert">{error}</p>}
  <table><thead><tr><th>Rodiklis</th><th>Prekių suma</th><th>Blanke</th><th/></tr></thead><tbody>{Object.entries(totals).filter(([,t])=>typeof t==='object').map(([key,total])=><tr key={key}><td>{total.label}</td><td>{total.value??'Nepakanka duomenų'}{total.issues.length>0&&<details><summary>Patikslinti</summary>{total.issues.map((issue,i)=><p key={i}>{issue}</p>)}</details>}</td><td>{key==='invoice'?paperField(ctx.spec,ctx.tree,'Declaration/totalAmountInvoiced[1]').value:key==='packages'?paperValue(ctx.tree,'total_packages'):''}</td><td>{['invoice','packages'].includes(key)&&!ctx.readOnly&&<button type="button" disabled={total.value===null} onClick={()=>apply(key==='invoice'?applyExInvoiceTotal:applyExPackageTotal)}>Įrašyti į {key==='invoice'?'22':'6'}</button>}</td></tr>)}</tbody></table>
 </FieldDialog>;
}
