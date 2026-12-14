import React,{useState} from 'react';
import FieldDialog from './FieldDialog';
import TemplateTotals from './TemplateTotals.jsx';
import {goodsSummary} from './goodsSummary';
import {goodsTags} from './customsPresentation';
import {calculateTemplateTotals} from './templateTotals.js';
import {exGoods,mifValue} from './exEditorMetadata.js';

// Display the current tree, including unsaved edits; never write back from review.
export default function GoodsOverview({tree,profileId,editorMetadata}){
 const [open,setOpen]=useState(false);
 const rows=[];
 let supportedTotals=false;
 const value=(node,tag)=>{const found=(node.children||[]).filter(n=>n.tag===tag);return found.length===1?found[0].text||'':''};
 const mif=profileId==='ex-ie515-3.10'?new Map(exGoods(tree).map(g=>[g.node,mifValue(editorMetadata,g.path)])):null;
 function visit(node,path,currency=''){
  if(node.tag==='Declaration'||node.tag==='GoodsShipment')currency=value(node,'invoiceCurrency')||currency;
  if(node.tag==='GoodsShipment'&&(node.children||[]).some(n=>n.tag==='GoodsItem'))supportedTotals=true;
  if(goodsTags.includes(node.tag))rows.push({...goodsSummary(node),path,invoice:mif?.has(node)?mif.get(node).display:value(node,'itemAmountInvoiced'),mifState:mif?.get(node)?.status,currency:value(node,'invoiceCurrency')||currency,statistical:value(node,'statisticalValue')});
  (node.children||[]).forEach((n,i)=>visit(n,path+'.'+i,currency));
 }
 visit(tree,'0');
 const totals=calculateTemplateTotals(tree);
 // Reuse the existing arithmetic only when it covers this exact table population.
 // A cross-shipment/cross-structure total needs its own explicit aggregation contract.
 const single=totals.shipments.length===1&&totals.count===rows.length?totals.shipments[0]:null;
 const sum=value=>value??'Neskaičiuojama';
 return <>
  <button type="button" onClick={()=>setOpen(true)}>Prekių suvestinė ({rows.length})</button>
  {open&&<FieldDialog title="Prekių suvestinė" className="customs-goods-overview" onClose={()=>setOpen(false)}>
   <p>Rodomi dabartiniai formos duomenys, įskaitant neišsaugotus pakeitimus. Peržiūra jų nekeičia.</p>
   {supportedTotals?<TemplateTotals tree={tree}/>:<p>Šios struktūros bendrų sumų palyginimas dar nepalaikomas.</p>}
   <div className="customs-overview-table"><table><thead><tr>
    {['Eilė','Deklaruotas prekės nr.','Aprašymas','HS / KN / TARIC','Bruto, kg','Neto, kg','Sąskaitos vertė','Valiuta','Statistinė vertė'].map(label=><th key={label} scope="col">{label}</th>)}
   </tr></thead><tbody>{rows.map((row,i)=><tr key={row.path}>
    <td>{i+1}</td><td>{row.number||'—'}</td><td>{row.description||'Neužpildyta'}</td>
    <td>{[row.hs,row.cn,row.taric].map(v=>v||'—').join(' / ')}</td><td>{row.gross||'—'}</td><td>{row.net||'—'}</td>
    <td data-mif-state={row.mifState}>{row.invoice||'—'}</td><td>{row.invoice?row.currency||'Nenurodyta':'—'}</td><td>{row.statistical||'—'}</td>
   </tr>)}</tbody><tfoot><tr>
    <th scope="row" colSpan={4}>Suma ({rows.length} eilučių)</th>
    <td>{sum(single?.gross.value)}</td><td>{sum(single?.net.value)}</td>
    <td>{sum(single?totals.invoice.value:null)}</td><td>{single&&totals.invoice.value!==null?totals.currency:'—'}</td>
    <td>{sum(single?.statistical.value)}</td>
   </tr></tfoot></table></div>
   {!single&&rows.length>0&&<p>Bendra šios lentelės suma neskaičiuojama. Palaikomų siuntų sumos pateiktos atskirai aukščiau.</p>}
   {!rows.length&&<p>Prekių dar nėra.</p>}
  </FieldDialog>}
 </>;
}
