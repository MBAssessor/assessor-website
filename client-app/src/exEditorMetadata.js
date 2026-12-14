// Typed editor data is separate from the XML tree. Missing invoice source is not zero.
import {FX_CONTEXT_KEY,validateFxContext,retainFxContext} from './valuationFxContext.js';
const uuidPattern=/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const canonicalCostLineUuidPattern=/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;
const amountPattern=/^[0-9]+(?:\.[0-9]+)?$/;
const nextId=()=>crypto.randomUUID();
export function exGoods(tree){
 const out=[];let sn=0;
 for(const shipment of tree?.children||[]){
  if(shipment.tag!=='GoodsShipment')continue;
  sn++;let gn=0;
  for(const node of shipment.children||[])if(node.tag==='GoodsItem')out.push({node,path:`Declaration/GoodsShipment[${sn}]/GoodsItem[${++gn}]`});
 }
 return out;
}
export function validateInvoiceText(value){
 if(value===null)return null;
 if(typeof value!=='string'||value.length>200||!amountPattern.test(value))throw Error('MIF suma turi būti neneigiamas dešimtainis skaičius su tašku, iki 200 simbolių.');
 return value;
}
export const EX_COST_SHIPMENT_PATH='Declaration/GoodsShipment[1]';
export function validateManualCosts(costs,identities,tree){
 if(!costs||typeof costs!=='object'||Array.isArray(costs)||Object.keys(costs).some(k=>!['shipment_path','mode','lines'].includes(k))||
    costs.shipment_path!==EX_COST_SHIPMENT_PATH||costs.mode!=='manual'||!Array.isArray(costs.lines)||costs.lines.length>100)
  throw Error('Netinkamos rankinių ne draudimo išlaidų eilutės.');
 if((tree?.children||[]).filter(n=>n.tag==='GoodsShipment').length!==1)throw Error('Rankinės išlaidos galimos tik vienai EX prekių siuntai.');
 const allowed=new Set((identities||[]).filter(i=>i.path.startsWith(EX_COST_SHIPMENT_PATH+'/GoodsItem[')).map(i=>i.goods_id));
 const lineIds=new Set();
 for(const line of costs.lines){
  if(!line||typeof line!=='object'||Array.isArray(line)||Object.keys(line).some(k=>!['line_id','label','total_amount_text','items'].includes(k))||
     !canonicalCostLineUuidPattern.test(line.line_id)||lineIds.has(line.line_id)||typeof line.label!=='string'||line.label.length<1||line.label.length>120||
     !Array.isArray(line.items))throw Error('Netinkama arba pasikartojanti išlaidų eilutė.');
  lineIds.add(line.line_id);if(Object.hasOwn(line,'total_amount_text'))validateInvoiceText(line.total_amount_text);
  const itemIds=new Set();
  for(const item of line.items){
   if(!item||typeof item!=='object'||Array.isArray(item)||Object.keys(item).some(k=>!['goods_id','amount_text'].includes(k))||
      !allowed.has(item.goods_id)||itemIds.has(item.goods_id)||!Object.hasOwn(item,'amount_text'))throw Error('Išlaidų dalis nesusieta su viena šios siuntos preke.');
   itemIds.add(item.goods_id);validateInvoiceText(item.amount_text);
  }
 }
 return costs;
}
export function initializeExMetadata(tree,input={},uuid=nextId){
 const goods=exGoods(tree),identities=input?.goods_identity_v1;
 if(identities==null&&input?.mif_item_invoice_v1!=null)throw Error('MIF šaltiniui trūksta prekių tapatybių.');
 const ids=identities==null?goods.map(g=>({goods_id:uuid(),path:g.path})):structuredClone(identities);
 if(!Array.isArray(ids)||ids.length!==goods.length)throw Error('Prekių tapatybės neatitinka šio blanko.');
 const paths=new Set(goods.map(g=>g.path)),used=new Set(),seen=new Set();
 for(const i of ids){
  if(!i||Object.keys(i).some(k=>!['goods_id','path'].includes(k))||!uuidPattern.test(i.goods_id)||used.has(i.goods_id)||seen.has(i.path)||!paths.has(i.path))throw Error('Neatpažinta arba pasikartojanti prekės tapatybė.');
  used.add(i.goods_id);seen.add(i.path);
 }
 const invoices=input?.mif_item_invoice_v1==null?[]:structuredClone(input.mif_item_invoice_v1),known=new Set();
 if(!Array.isArray(invoices))throw Error('Netinkamas MIF šaltinis.');
 for(const m of invoices){
  if(!m||Object.keys(m).some(k=>!['goods_id','invoice_amount_text'].includes(k))||!used.has(m.goods_id)||known.has(m.goods_id))throw Error('MIF suma nesusieta su viena šio blanko preke.');
  validateInvoiceText(m.invoice_amount_text);known.add(m.goods_id);
 }
 const costs=input?.mif_non_insurance_costs_v1;
 if(costs===null)throw Error('Nežinoma išlaidų kilmė negali būti patvirtinta kaip tuščia.');
 const fx=input?.[FX_CONTEXT_KEY];
 return {goods_identity_v1:ids,mif_item_invoice_v1:invoices,...(costs===undefined?{}:{mif_non_insurance_costs_v1:structuredClone(validateManualCosts(costs,ids,tree))}),...(fx===undefined?{}:{[FX_CONTEXT_KEY]:validateFxContext(tree,fx)})};
}
export function setManualCosts(metadata,tree,costs){
 const validated=structuredClone(validateManualCosts(costs,metadata?.goods_identity_v1,tree));
 if(JSON.stringify(metadata?.mif_non_insurance_costs_v1)===JSON.stringify(validated))return {metadata,changed:false};
 return {metadata:{...metadata,mif_non_insurance_costs_v1:validated},changed:true};
}
export function mifValue(metadata,path){
 const id=metadata?.goods_identity_v1?.find(i=>i.path===path)?.goods_id;
 const source=id&&metadata?.mif_item_invoice_v1?.find(m=>m.goods_id===id);
 return !source?{status:'unavailable',text:null,display:'Šaltinis nepasiekiamas',goodsId:id}:
  source.invoice_amount_text===null?{status:'known-empty',text:null,display:'0',goodsId:id}:
  {status:'known',text:source.invoice_amount_text,display:source.invoice_amount_text,goodsId:id};
}
export function setMifInvoice(metadata,path,value){
 validateInvoiceText(value);const current=mifValue(metadata,path);
 if(!current.goodsId)throw Error('Pasikeitė prekės tapatybė. Atverkite MIF iš naujo.');
 if(current.status!=='unavailable'&&current.text===value)return {metadata,changed:false};
 const rows=metadata.mif_item_invoice_v1.filter(m=>m.goods_id!==current.goodsId);
 return {changed:true,metadata:{...metadata,mif_item_invoice_v1:[...rows,{goods_id:current.goodsId,invoice_amount_text:value}]}};
}
// Import amounts are explicit, ephemeral inputs bound to the newly inserted nodes.
// Rebase only across the existing contract/container transformations, not storage.
export function rebaseExInvoiceInputs(before,after,inputs){
 if(inputs===undefined)return undefined;
 if(!(inputs instanceof WeakMap))throw Error('Netinkami importo MIF šaltiniai.');
 const target=new Map(exGoods(after).map(g=>[g.path,g.node])),rebased=new WeakMap();
 for(const g of exGoods(before))if(inputs.has(g.node)){
  const node=target.get(g.path);if(!node)throw Error('Importuota prekė pasikeitė. Pakartokite importo peržiūrą.');
  rebased.set(node,inputs.get(g.node));
 }
 return rebased;
}
export function reconcileExMetadata(before,after,metadata,{copies=new WeakMap(),invoiceInputs=new WeakMap(),uuid=nextId}={}){
 if(!(invoiceInputs instanceof WeakMap))throw Error('Netinkami importo MIF šaltiniai.');
 const oldGoods=exGoods(before),newGoods=exGoods(after),oldIds=new Map(metadata.goods_identity_v1.map(i=>[i.path,i.goods_id]));
 const byNode=new Map(oldGoods.map(g=>[g.node,oldIds.get(g.path)])),newNodes=new Set(newGoods.map(g=>g.node)),used=new Set();
 const identities=[],invoices=[],sources=new Map(metadata.mif_item_invoice_v1.map(m=>[m.goods_id,m]));
 for(const g of newGoods){
  let id=byNode.get(g.node),source=id;
  const imported=invoiceInputs.has(g.node);
  if(imported&&(id||copies.has(g.node)))throw Error('Importas negali perrašyti esamos prekės MIF sumos.');
  const copySource=copies.get(g.node);
  if(copySource){source=byNode.get(copySource);if(!source)throw Error('Kopijuojamos prekės MIF tapatybė pasikeitė.');id=uuid()}
  if(!id&&!imported&&oldGoods.length===newGoods.length){
   const previous=oldGoods.find(x=>x.path===g.path),candidate=oldIds.get(g.path);
   if(previous&&!newNodes.has(previous.node)&&!used.has(candidate)){id=candidate;source=id}
  }
  if(!id){id=uuid();source=null}
  if(used.has(id))throw Error('Prekės tapatybė susieta daugiau nei vieną kartą.');
  used.add(id);identities.push({goods_id:id,path:g.path});
  if(imported){
   const amount=invoiceInputs.get(g.node);
   if(amount===null)throw Error('Importo tuščia suma nėra patvirtintas nulis.');
   validateInvoiceText(amount);invoices.push({goods_id:id,invoice_amount_text:amount});
  }else if(sources.has(source))invoices.push({...sources.get(source),goods_id:id});
 }
 const costs=metadata.mif_non_insurance_costs_v1;
 const retained=costs===undefined?{}:{mif_non_insurance_costs_v1:{...costs,lines:costs.lines.map(line=>({...line,items:line.items.filter(item=>used.has(item.goods_id))}))}};
 return initializeExMetadata(after,{goods_identity_v1:identities,mif_item_invoice_v1:invoices,...retained,...retainFxContext(after,metadata[FX_CONTEXT_KEY])},uuid);
}
export function copyExDraft(tree,metadata,uuid=nextId){
 const blocked=new Set(['mrn','lrn','signature','attachment','attachments','messageidentification','preparationdateandtime']);
 function clean(n){if(blocked.has(n.tag.toLowerCase()))return null;return {...n,children:(n.children||[]).map(clean).filter(Boolean)}}
 const copied=clean(tree),ids=new Map();
 const identities=metadata.goods_identity_v1.map(i=>{const id=uuid();ids.set(i.goods_id,id);return {...i,goods_id:id}});
 const costs=metadata.mif_non_insurance_costs_v1;
 const copiedCosts=costs===undefined?{}:{mif_non_insurance_costs_v1:{...costs,lines:costs.lines.map(line=>({...line,line_id:uuid(),items:line.items.map(item=>({...item,goods_id:ids.get(item.goods_id)}))}))}};
 return {tree:copied,metadata:initializeExMetadata(copied,{goods_identity_v1:identities,mif_item_invoice_v1:metadata.mif_item_invoice_v1.map(m=>({...m,goods_id:ids.get(m.goods_id)})),...copiedCosts,...retainFxContext(copied,metadata[FX_CONTEXT_KEY],{copy:true})},uuid)};
}
