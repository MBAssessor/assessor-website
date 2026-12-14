import {blankNode,paperField,replacePaperNode,setPaperValue} from './paperBlankModel.js';
import {EX_PROFILE} from './exPaperData.js';

const value=(n,t)=>n?.children?.find(c=>c.tag===t)?.text||'';
const children=(n,t)=>n?.children?.filter(c=>c.tag===t)||[];
const SCALE=1000000n;
// Decimal arithmetic; rates are explicitly entered by the declarant. This is
// an arithmetic editor, not a TARIC tariff selection/assessment service.
function decimal(raw,places=2,digits=16){
 const text=String(raw??'').trim().replace(',','.');
 if(!new RegExp(`^\\d+(?:\\.\\d{1,${places}})?$`).test(text))throw new Error('Įrašykite neneigiamą skaičių (iki '+places+' skaitmenų po kablelio).');
 const [w,f='']=text.split('.');
 if((w+f.replace(/0+$/,'')).replace(/^0+/,'').length>digits)throw new Error('Skaičius viršija duomenų elemento dydį.');
 return BigInt(w)*SCALE+BigInt(f.padEnd(6,'0'));
}
const format=(n,p=2)=>String(n/SCALE)+(p?'.'+String(n%SCALE).padStart(6,'0').slice(0,p):'');
const normalized=(raw,p=2,d=16)=>format(decimal(raw,p,d),p);
const money=n=>{const v=format(n);decimal(v);return v};
export function taxValueChanged(before,now){if(before===now)return false;try{return decimal(before)!==decimal(now)}catch{return true}}
export const newTaxBase=()=>({sequenceNumber:'',taxRate:'',amount:'',quantity:'',measurementUnitAndQualifier:'',taxAmount:''});
export const newTax=()=>({sequenceNumber:'',taxType:'',methodOfPayment:'',payableTaxAmount:'',bases:[newTaxBase()]});
export function taxDraft(spec,tree,path){
 if(spec.id!==EX_PROFILE||paperField(spec,tree,path).node?.tag!=='GoodsItem')throw new Error('Pasirinkite EX prekę.');
 return children(paperField(spec,tree,path).node,'DutiesAndTaxes').map(node=>({node,...Object.fromEntries(['sequenceNumber','taxType','methodOfPayment','payableTaxAmount'].map(t=>[t,value(node,t)])),bases:children(node,'TaxBase').map(base=>({node:base,...Object.fromEntries(['sequenceNumber','taxRate','amount','quantity','measurementUnitAndQualifier','taxAmount'].map(t=>[t,value(base,t)]))}))}));
}
export function calculateTaxBase(base){
 const amount=String(base.amount).trim(),quantity=String(base.quantity).trim();
 if(!!amount===!!quantity)throw new Error('Pagrindui įrašykite sumą arba kiekį, bet ne abu.');
 if(quantity&&!base.measurementUnitAndQualifier.trim())throw new Error('Kiekiui pasirinkite matavimo vienetą.');
 const a=decimal(amount||quantity,amount?2:6),rate=decimal(base.taxRate,3,17);
 if(amount&&a===0n)throw new Error('Pagrindo suma turi būti didesnė už nulį.');
 // Amount × percentage / 100, or quantity × EUR per declared unit.
 const den=SCALE*(amount?100n:1n)*10000n,n=a*rate;
 return {...base,taxAmount:money((n/den+(n%den*2n>=den?1n:0n))*10000n)};
}
export function sumTaxBases(tax){return money(tax.bases.reduce((n,b)=>n+decimal(b.taxAmount),0n))}
export function taxTotal(taxes){return taxes.length?money(taxes.reduce((n,t)=>n+decimal(t.payableTaxAmount),0n)):''}
export function taxTableRows(taxes){return taxes.flatMap((tax,ti)=>tax.bases.map((base,bi)=>({ti,bi,type:bi?'':tax.taxType,basis:base.amount||[base.quantity,base.measurementUnitAndQualifier].filter(Boolean).join(' '),rate:base.taxRate,amount:base.taxAmount,payment:bi?'':tax.methodOfPayment})))}
// A row editor changes one base, while retaining every other base and any
// independently declared payable amount. Opening/cancelling never writes a tree.
export function taxRowDraft(taxes,{ti,bi=0}){
 const tax=taxes[ti]||newTax(),base=tax.bases[bi];
 if(!Number.isInteger(ti)||ti<0||ti>taxes.length||!base)throw new Error('Mokesčio eilutė neberasta.');
 return {...tax,base:{...base}};
}
export function mergeTaxRow(taxes,{ti,bi=0},row){
 taxRowDraft(taxes,{ti,bi});
 const old=taxes[ti],bases=(old?.bases||[newTaxBase()]).map((b,i)=>i===bi?{...b,...row.base}:b);
 let payable=old?.payableTaxAmount||'';
 // Only follow the calculated sum when payable already followed it.
 let linked=!old;try{if(old)linked=!taxValueChanged(old.payableTaxAmount,sumTaxBases(old))}catch{}
 if(linked){try{payable=sumTaxBases({bases})}catch{payable=''}}
 const next={...(old||newTax()),taxType:row.taxType,methodOfPayment:row.methodOfPayment,bases,payableTaxAmount:payable};
 return old?taxes.map((t,i)=>i===ti?next:t):[...taxes,next];
}
export function applyTaxRow(spec,tree,path,taxes,selection,row){
 const result=applyTaxes(spec,tree,path,mergeTaxRow(taxes,selection,row));
 const previous=paperField(spec,tree,path).node?.paper_data?.tax_review;
 // Reviewing one row must not clear a warning that applies to all other rows.
 if(!previous)return result;
 const goods=paperField(spec,result,path).node;
 return replacePaperNode(spec,result,path,{...goods,paper_data:{...goods.paper_data,tax_review:previous}});
}
function numbers(rows){
 const used=new Set();
 rows.forEach(r=>{if(r.sequenceNumber){if(!/^[1-9]\d{0,4}$/.test(r.sequenceNumber)||used.has(r.sequenceNumber))throw new Error('Eilutės numeris netinkamas arba kartojasi.');used.add(r.sequenceNumber)}});
 return rows.map(r=>{if(r.sequenceNumber)return r.sequenceNumber;let i=1;while(used.has(String(i)))i++;used.add(String(i));return String(i)});
}
function build(schema,original,values,bases){
 const n=original||blankNode(schema),fields=new Set(Object.keys(values));
 const items=[...n.children.filter(c=>!fields.has(c.tag)&&(bases===undefined||c.tag!=='TaxBase')),...Object.entries(values).filter(([,v])=>v!=='').map(([tag,text])=>({tag,text,children:[]})),...(bases||[])];
 return {...n,children:items.sort((a,b)=>schema.children.findIndex(s=>s.tag===a.tag)-schema.children.findIndex(s=>s.tag===b.tag))};
}
export function applyTaxes(spec,tree,path,taxes){
 taxDraft(spec,tree,path);
 if(!Array.isArray(taxes)||taxes.length>99)throw new Error('Leidžiama iki 99 mokesčių.');
 const field=paperField(spec,tree,path),ts=paperField(spec,tree,path+'/DutiesAndTaxes').schema,bs=ts.children.find(s=>s.tag==='TaxBase');
 const seq=numbers(taxes);
 const nodes=taxes.map((tax,i)=>{
  if(!/^[A-Z0-9]{3}$/.test(tax.taxType))throw new Error('Pasirinkite 3 simbolių mokesčio rūšį.');
  if(!/^[A-Z0-9]?$/.test(tax.methodOfPayment))throw new Error('Mokėjimo būdo kodas turi būti vieno simbolio.');
  if(!tax.bases.length||tax.bases.length>99)throw new Error('Mokesčiui reikia 1–99 pagrindo eilučių.');
  const bseq=numbers(tax.bases),bases=tax.bases.map((base,j)=>{
   const amount=base.amount.trim(),quantity=base.quantity.trim(),unit=base.measurementUnitAndQualifier.trim();
   if(!!amount===!!quantity)throw new Error('Pagrindui įrašykite sumą arba kiekį, bet ne abu.');
   if(quantity?!/^[A-Z0-9]{1,4}$/.test(unit):!!unit)throw new Error('Matavimo vienetas pildomas tik kartu su kiekiu.');
   if(amount&&decimal(amount)===0n)throw new Error('Pagrindo suma turi būti didesnė už nulį.');
   return build(bs,base.node,{sequenceNumber:bseq[j],taxRate:normalized(base.taxRate,3,17),amount:amount?normalized(amount):'',quantity:quantity?normalized(quantity,6):'',measurementUnitAndQualifier:unit,taxAmount:normalized(base.taxAmount)});
  });
  return build(ts,tax.node,{sequenceNumber:seq[i],taxType:tax.taxType,methodOfPayment:tax.methodOfPayment,payableTaxAmount:normalized(tax.payableTaxAmount)},bases);
 });
 let goods={...field.node,children:[...field.node.children.filter(c=>!['DutiesAndTaxes','totalDutiesAndTaxesAmount'].includes(c.tag)),...nodes]};
 goods.children.sort((a,b)=>field.schema.children.findIndex(s=>s.tag===a.tag)-field.schema.children.findIndex(s=>s.tag===b.tag));
 const paper={...(goods.paper_data||{version:1,profile:EX_PROFILE})};
 if(taxes.length)paper.tax_review={statistical_value:value(goods,'statisticalValue')};else delete paper.tax_review;
 goods={...goods,paper_data:paper};
 let result=replacePaperNode(spec,tree,path,goods);
 if(taxes.length)result=setPaperValue(spec,result,path+'/totalDutiesAndTaxesAmount[1]',taxTotal(taxes));
 return result;
}
