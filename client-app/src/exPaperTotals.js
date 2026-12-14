import {paperField,setPaperValue} from './paperBlankModel.js';
import {paperValue,setLocalValue} from './exPaperData.js';
const scale=10n**12n;
function decimal(raw){
 const value=String(raw??'').trim();
 if(!/^\d{1,24}(?:\.\d{1,12})?$/.test(value))return null;
 const [whole,fraction='']=value.split('.');return BigInt(whole)*scale+BigInt(fraction.padEnd(12,'0'));
}
function format(value){const fraction=(value%scale).toString().padStart(12,'0').replace(/0+$/,'');return String(value/scale)+(fraction?'.'+fraction:'')}
export function exPaperTotals(spec,tree){
 const shipment=paperField(spec,tree,'Declaration/GoodsShipment[1]');
 const goods=(shipment.node?.children||[]).filter(n=>n.tag==='GoodsItem');
 const sum=(label,read,integer=false)=>{
  let result=0n;const issues=[];
  if(!goods.length)issues.push('Nėra prekių.');
  goods.forEach((g,i)=>{const raw=read(g),number=decimal(raw);if(number===null||(integer&&!/^\d+$/.test(raw)))issues.push(`Prekė ${i+1}: neužpildyta arba netinkama reikšmė.`);else result+=number});
  return {label,value:issues.length?null:format(result),issues};
 };
 const value=(node,tag)=>node?.children?.find(n=>n.tag===tag)?.text||'';
 return {count:goods.length,invoice:sum('22 · Faktūrinių verčių suma',g=>paperValue(g,'invoice_amount')),
  packages:declaredPackageTotal(goods),
  gross:sum('Bruto masė',g=>value(g,'grossMass')),net:sum('Neto masė',g=>value(g,'netMass'))};
}
export function applyExInvoiceTotal(spec,tree){
 const sums=exPaperTotals(spec,tree);
 if(sums.invoice.value===null)throw new Error('Užpildykite kiekvienos prekės 42 laukelį.');
 return setPaperValue(spec,tree,'Declaration/totalAmountInvoiced[1]',sums.invoice.value);
}
export function applyExPackageTotal(spec,tree){
 const sums=exPaperTotals(spec,tree);
 if(sums.packages.value===null)throw new Error('Užpildykite visų prekių pakuočių skaičius.');
 if(sums.packages.value.length>12)throw new Error('Vietų skaičius per didelis.');
 return setLocalValue(spec,tree,'Declaration','total_packages',sums.packages.value);
}


// Sum declared counts, not the number of packaging rows or nested packing.
// Zero means a shared package is counted on another item; do not invent one.
export function declaredPackageTotal(goods){
 let total=0n;const issues=[];
 if(!goods.length)issues.push('Nėra prekių.');
 goods.forEach((g,i)=>{
  const rows=(g.children||[]).filter(c=>c.tag==='Packaging');
  if(!rows.length)issues.push(`Prekė ${i+1}: nėra pakuočių duomenų.`);
  rows.forEach((row,j)=>{
   const raw=row.children?.find(c=>c.tag==='numberOfPackages')?.text;
   if(typeof raw!=='string'||!/^\d{1,12}$/.test(raw))issues.push(`Prekė ${i+1}, pakuotė ${j+1}: neužpildytas arba netinkamas skaičius.`);
   else total+=BigInt(raw);
  });
 });
 return {label:'6 · Deklaruotų vietų skaičius',value:issues.length?null:total.toString(),issues};
}
