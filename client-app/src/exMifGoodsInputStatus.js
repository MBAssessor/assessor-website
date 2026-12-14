import {paperField} from './paperBlankModel.js';

const PROFILE='ex-ie515-3.10',S='Declaration/GoodsShipment[1]';
const object=value=>value!==null&&typeof value==='object'&&!Array.isArray(value);
// Use MIF input precision, without floating-point conversion or rounding.
function decimal(value,places){
 if(typeof value!=='string')return null;
 const text=value.trim().replace(',','.');
 if(!new RegExp(`^\\d{1,16}(?:\\.\\d{1,${places}})?$`).test(text))return null;
 const [whole,fraction='']=text.split('.');
 const normalized=whole.replace(/^0+(?=\d)/,'')+(fraction.replace(/0+$/,'')?'.'+fraction.replace(/0+$/,''):'');
 return normalized;
}
export function mifGoodsInputStatus(spec,tree){
 const unavailable={kind:'unavailable',notice:false,complete:false,affected:[],incomplete:[],unknown:[],unallocated:[],trackedCount:0};
 if(spec?.id!==PROFILE||tree?.tag!=='Declaration')return unavailable;
 let shipment;try{shipment=paperField(spec,tree,S)}catch{return unavailable}
 if(!shipment.available||shipment.ambiguous||!Array.isArray(shipment.node?.children))return unavailable;
 const affected=[],incomplete=[],unknown=[],unallocated=[];let trackedCount=0;
 const header=tree.paper_data,allocation=header?.mif;
 // A saved, typed common allocation is evidence; mere 46 values or a
 // default checked modal option are not. Do not infer legacy provenance.
 const distributed=object(header)&&(header.profile===undefined||header.profile===PROFILE)&&(header.version===undefined||header.version===1)&&object(allocation)&&allocation.distribute===true&&decimal(allocation.gross,6)!==null&&Array.isArray(allocation.rows)&&allocation.rows.length===2&&['01EK','02EK'].every(code=>allocation.rows.filter(row=>row?.code===code).length===1);
 const items=shipment.node.children.filter(node=>node.tag==='GoodsItem');
 items.forEach((item,index)=>{
  const path=S+`/GoodsItem[${index+1}]`,fields=item.children||[];
  const number=fields.filter(n=>n.tag==='goodsItemNumber');
  const identity={path,index,number:number.length===1&&number[0].text||String(index+1)};
  const paper=item.paper_data,source=paper?.mif?.calculated_from;
  if(!object(paper)||paper.profile!==undefined&&paper.profile!==PROFILE||paper.version!==undefined&&paper.version!==1||!object(source)||decimal(source.gross,6)===null||decimal(source.invoice,2)===null){
   unknown.push(identity);
   if(distributed&&(!paper||object(paper)&&(paper.profile===undefined||paper.profile===PROFILE)&&(paper.version===undefined||paper.version===1)&&paper.mif===undefined))unallocated.push(identity);
   return;
  }
  trackedCount++;
  const mass=fields.filter(n=>n.tag==='grossMass');
  const current={gross:mass.length===1&&Array.isArray(mass[0].children)&&!mass[0].children.length?mass[0].text:null,invoice:paper.values?.invoice_amount};
  const changes=[],problems=[];
  for(const [key,places] of [['gross',6],['invoice',2]]){
   const value=decimal(current[key],places);
   if(value===null)problems.push(key);
   else if(value!==decimal(source[key],places))changes.push(key);
  }
  const row={...identity,previous:{gross:source.gross,invoice:source.invoice},current,changes};
  if(changes.length)affected.push(row);
  if(problems.length)incomplete.push({...row,problems});
 });
 return {kind:incomplete.length?'incomplete':affected.length?'changed':unallocated.length?'unallocated':!trackedCount?'untracked':unknown.length?'partial':'same',
  notice:affected.length>0||incomplete.length>0||unallocated.length>0,complete:trackedCount>0&&!unknown.length&&!incomplete.length,
  trackedCount,affected,incomplete,unknown,unallocated};
}
