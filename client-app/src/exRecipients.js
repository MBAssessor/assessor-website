import {blankNode,paperField,paperPaths,replacePaperNode} from './paperBlankModel.js';
import {EX_PROFILE} from './exPaperData.js';
import {partyEditValues,applyParty} from './partyApplication.js';

const value=(node,tag)=>node?.children?.find(c=>c.tag===tag)?.text||'';
const identity=(schema,node)=>{const p=partyEditValues(schema,node);return p.eori.trim()?['eori',p.eori.trim()]:['address',p.name,p.details?.name2||'',p.street,p.country,p.postcode,p.city]};
const sameIdentity=(schema,a,b)=>JSON.stringify(identity(schema,a))===JSON.stringify(identity(schema,b));
function goods(spec,tree){
 if(spec.id!==EX_PROFILE)throw new Error('Gavėjų sąrašas skirtas EX blankui.');
 const p=paperPaths(spec),shipment=paperField(spec,tree,p.shipment);
 if(shipment.ambiguous||!shipment.node)throw new Error('Nepavyko vienareikšmiškai nustatyti prekių siuntos.');
 return shipment.node.children.filter(n=>n.tag==='GoodsItem').map((node,i)=>({node,path:p.shipment+`/GoodsItem[${i+1}]`,number:value(node,'goodsItemNumber')}));
}
export function recipientSchema(spec){return paperField(spec,null,paperPaths(spec).goods+'/Consignee[1]').schema}
export function emptyRecipient(spec){return blankNode(recipientSchema(spec))}

export function editRecipientRow(spec,row,key,value){
 if(typeof value!=='string')throw new Error('Netinkama gavėjo lauko reikšmė.');
 if(key==='goods')return {...row,goods:value};
 const rootKeys=['name','eori','country','postcode','city','street'],detailKeys=['name2','company_code'];
 if(!rootKeys.includes(key)&&!detailKeys.includes(key))throw new Error('Nežinomas gavėjo laukas.');
 const schema=recipientSchema(spec),before=partyEditValues(schema,row.node),newIdentity=key==='eori'&&value!==before.eori;
 let party=detailKeys.includes(key)?{...before,details:{...before.details,[key]:value}}:{...before,[key]:value};
 if(newIdentity)party={eori:value,name:'',street:'',country:'',postcode:'',city:'',registry_kind:'unclassified',details:{}};
 return {...row,node:applyParty(schema,row.node,party,{clearEmpty:true,replaceContacts:newIdentity}).next};
}
export function validateRecipientRow(spec,row,numbers){
 assertParty(spec,row.node);
 if(!parseRecipientGoods(row.goods,numbers).length)throw new Error('Gavėjui nurodykite bent vieną prekės numerį.');
 return row;
}
export function recipientTableValues(spec,row,index){
 const p=partyEditValues(recipientSchema(spec),row.node);
 return [String(index+1),p.eori,[p.name,p.details?.name2].filter(Boolean).join(' '),[p.street,[p.country,p.postcode].filter(Boolean).join('-'),p.city].filter(Boolean).join(' '),row.goods];
}

// Read the canonical goods nodes, not cached item numbers. Reordering, copying
// or deleting goods therefore cannot redirect a recipient to another item.
// Group only identical full cards; never merge different private card details.
export function exRecipients(spec,tree){
 const p=paperPaths(spec),items=goods(spec,tree),header=paperField(spec,tree,p.recipient),rows=[];
 let hasItems=false;
 for(const item of items){
  const nodes=item.node.children.filter(c=>c.tag==='Consignee');
  if(nodes.length>1)throw new Error('Prie prekės yra daugiau nei vienas gavėjas.');
  const node=nodes[0];if(!node)continue;hasItems=true;
  let row=rows.find(r=>JSON.stringify(r.node)===JSON.stringify(node));
  if(!row){row={node:structuredClone(node),numbers:[]};rows.push(row)}
  row.numbers.push(item.number);
 }
 if(header.ambiguous)throw new Error('Bendrojoje dalyje yra daugiau nei vienas gavėjas.');
 if(header.node)rows.unshift({node:structuredClone(header.node),numbers:hasItems?[]:items.map(i=>i.number)});
 return {mode:hasItems?'list':'single',conflict:hasItems&&Boolean(header.node),items,rows:rows.map(r=>({node:r.node,goods:r.numbers.join(', ')}))};
}

export function parseRecipientGoods(text,available){
 if(typeof text!=='string'||text.length>20000)throw new Error('Per ilgas prekių numerių sąrašas.');
 const allowed=new Set(available),result=[];
 if(!text.trim())return result;
 for(const part of text.split(',')){
  const m=/^\s*([1-9]\d{0,4})(?:\s*-\s*([1-9]\d{0,4}))?\s*$/.exec(part);
  if(!m)throw new Error('Prekių numerius įrašykite taip: 1, 3-5.');
  const start=Number(m[1]),end=Number(m[2]||m[1]);
  if(end<start||end-start>=allowed.size)throw new Error('Netinkamas prekių numerių intervalas.');
  for(let n=start;n<=end;n++){
   const id=String(n);
   if(!allowed.has(id))throw new Error(`Deklaracijoje nėra prekės Nr. ${id}.`);
   if(result.includes(id))throw new Error(`Prekės Nr. ${id} numeris pakartotas.`);
   result.push(id);
  }
 }
 return result;
}

function clearParty(spec,tree,path){
 const parent=path.slice(0,path.lastIndexOf('/')),field=paperField(spec,tree,parent);
 if(!field.node)return tree;
 return replacePaperNode(spec,tree,parent,{...field.node,children:field.node.children.filter(n=>n.tag!=='Consignee')});
}
function assertParty(spec,node){
 const p=partyEditValues(recipientSchema(spec),node);
 if(!p.eori.trim()&&!p.name.trim())throw new Error('Kiekvienam gavėjui įrašykite EORI arba pavadinimą ir rekvizitus.');
}

// Avilda D08.ValidateList/ValidateListD: at least two recipients, a non-empty
// goods-number list on every row and a recipient on every goods item.
export function applyRecipientList(spec,tree,rows){
 const items=goods(spec,tree),numbers=items.map(i=>i.number),schema=recipientSchema(spec);
 if(numbers.some(n=>! /^[1-9]\d{0,4}$/.test(n))||new Set(numbers).size!==numbers.length)throw new Error('Pirmiausia sutvarkykite unikalius teigiamus prekių numerius.');
 if(!Array.isArray(rows)||rows.length<2)throw new Error('Gavėjų sąraše turi būti bent du gavėjai.');
 if(rows.length>items.length)throw new Error('Kiekvienam gavėjui turi būti priskirta bent viena prekė.');
 const assigned=new Map();
 rows.forEach((row,index)=>{
  assertParty(spec,row.node);
  if(rows.slice(0,index).some(r=>sameIdentity(schema,r.node,row.node)))throw new Error('Tas pats gavėjas sąraše pakartotas. Sujunkite jo prekių numerius vienoje eilutėje.');
  const selected=parseRecipientGoods(row.goods,numbers);
  if(!selected.length)throw new Error(`Gavėjui Nr. ${index+1} nepriskirta prekių.`);
  for(const n of selected){if(assigned.has(n))throw new Error(`Prekė Nr. ${n} priskirta keliems gavėjams.`);assigned.set(n,row.node)}
 });
 const missing=numbers.filter(n=>!assigned.has(n));
 if(missing.length)throw new Error('Gavėjas nepriskirtas prekėms: '+missing.join(', ')+'.');
 let next=clearParty(spec,tree,paperPaths(spec).recipient);
 for(const item of items)next=replacePaperNode(spec,next,item.path+'/Consignee[1]',structuredClone(assigned.get(item.number)));
 return next;
}

// Only called after the user explicitly selects the common recipient in the
// conversion dialog. Opening/cancelling a dialog never changes the declaration.
export function applySingleRecipient(spec,tree,node){
 const items=goods(spec,tree);assertParty(spec,node);
 let next=replacePaperNode(spec,tree,paperPaths(spec).recipient,structuredClone(node));
 for(const item of items)next=clearParty(spec,next,item.path+'/Consignee[1]');
 return next;
}
