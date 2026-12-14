import {paperField,replacePaperNode} from './paperBlankModel.js';

const PROFILE='ex-ie515-3.10',SHIPMENT='Declaration/GoodsShipment[1]',CONSIGNMENT=SHIPMENT+'/Consignment[1]';
const NODE_LIMIT=20000,previews=new WeakMap();
const rows=(node,tag)=>(node?.children||[]).filter(n=>n.tag===tag);
const fail=message=>{throw new Error(message)};
function scalar(node,tag){
 const found=rows(node,tag);
 if(found.length>1||found[0]&&(typeof found[0].text!=='string'||!Array.isArray(found[0].children)||found[0].children.length))fail('Nevienareikšmis laukas: '+tag+'.');
 return found[0]?.text||'';
}
function countValue(value,maximum){
 if(typeof value==='string'&&!/^[0-9]{1,3}$/.test(value)||typeof value!=='string'&&typeof value!=='number')fail('Įrašykite sveiką prekių skaičių.');
 const number=Number(value);
 if(!Number.isSafeInteger(number)||number<1||number>maximum)fail(`Prekių skaičius turi būti nuo 1 iki ${maximum}.`);
 return number;
}
function state(spec,tree){
 if(spec?.id!==PROFILE||spec.tree?.tag!=='Declaration'||tree?.tag!=='Declaration'||!Array.isArray(tree.children))fail('Prekių skaičiaus keitimas skirtas EX / IE515 blankui.');
 const shipment=paperField(spec,tree,SHIPMENT),schema=shipment.schema?.children?.find(s=>s.tag==='GoodsItem');
 if(!shipment.node||shipment.ambiguous||!Array.isArray(shipment.node.children)||!schema||schema.system||schema.min!==1||!Number.isSafeInteger(schema.max)||schema.max<1)fail('Prekių siuntos struktūra nevienareikšmė.');
 const goods=rows(shipment.node,'GoodsItem'),maximum=Math.min(schema.max,999);
 if(!goods.length||goods.length>maximum||goods.some(g=>!Array.isArray(g.children)))fail('Esamas prekių skaičius neatitinka EX blanko struktūros.');
 const numberSchema=schema.children.find(s=>s.tag==='goodsItemNumber');
 if(!numberSchema||numberSchema.system||numberSchema.children.length||numberSchema.max!==1)fail('Prekės numerio schema nepasiekiama.');
 return {shipment,schema,goods,maximum};
}
function conditionsKey(conditions){
 if(!Array.isArray(conditions)||conditions.some(c=>!c||typeof c.path!=='string'||typeof c.status!=='string'))fail('Neatpažintos laukų taikymo sąlygos.');
 return JSON.stringify(conditions);
}
function conditionMatches(condition,path){
 const wanted=condition.split('/'),actual=path.split('/');
 if(wanted.length>actual.length)return false;
 return wanted.every((part,i)=>{
  const a=/^([A-Za-z][A-Za-z0-9]*)(?:\[([1-9]\d*)\])?$/.exec(part),b=/^([A-Za-z][A-Za-z0-9]*)(?:\[([1-9]\d*)\])?$/.exec(actual[i]);
  return a&&b&&a[1]===b[1]&&(!a[2]||a[2]===(b[2]||'1'));
 });
}
function guardPath(conditions,path,before,after){
 if(before===after||after===undefined)return; // Deleting prohibited data is a correction.
 for(const c of conditions)if(c.status==='prohibited'&&conditionMatches(c.path,path))fail('Pakeitimas negalimas pagal šio lauko sąlygas: '+(c.reason||path));
}
function guardAdded(conditions,node,path){
 // A new repeated group itself must be available, even while still incomplete.
 guardPath(conditions,path,undefined,node);
 const seen={};for(const child of node.children){const i=seen[child.tag]=(seen[child.tag]||0)+1;
  if(child.children.length)guardAdded(conditions,child,path+'/'+child.tag+`[${i}]`);
  else if(child.text)guardPath(conditions,path+'/'+child.tag+`[${i}]`,'',child.text);
 }
}
function guardMoved(conditions,node,oldPath,newPath){
 // Moving a populated group into a different positional condition is a change.
 guardPath(conditions,newPath,undefined,node);
 const seen={};for(const child of node.children){const i=seen[child.tag]=(seen[child.tag]||0)+1;
  if(child.children.length)guardMoved(conditions,child,oldPath+'/'+child.tag+`[${i}]`,newPath+'/'+child.tag+`[${i}]`);
  else if(child.text)guardPath(conditions,newPath+'/'+child.tag+`[${i}]`,undefined,child.text);
 }
}
function requiredNode(schema){
 // Use the actual required structure, not all empty optional scalar fields.
 // Existing field editors already materialize optional leaves when filled.
 const children=[];
 for(const child of schema.children){
  if(child.system)continue;
  if(!Number.isSafeInteger(child.min)||child.min<0||child.min>999)fail('Netinkama privalomų duomenų schema.');
  for(let i=0;i<child.min;i++){
   let node=requiredNode(child);
   if(node.children.some(c=>c.tag==='sequenceNumber'))node={...node,children:node.children.map(c=>c.tag==='sequenceNumber'?{...c,text:String(i+1)}:c)};
   children.push(node);
  }
 }
 return {tag:schema.tag,text:'',children};
}
function setNodeText(node,schema,tag,text){
 scalar(node,tag);
 if(rows(node,tag).length)return {...node,children:node.children.map(n=>n.tag===tag?{...n,text}:n)};
 const leaf=schema.children.find(s=>s.tag===tag);if(!leaf||leaf.children.length||leaf.system)fail('Privalomas laukas nepasiekiamas: '+tag);
 const order=schema.children.indexOf(leaf),children=[...node.children];
 const at=children.findIndex(n=>schema.children.findIndex(s=>s.tag===n.tag)>order);
 children.splice(at<0?children.length:at,0,{tag:leaf.tag,text,children:[]});return {...node,children};
}
const numberNode=(node,schema,text)=>setNodeText(node,schema,'goodsItemNumber',text);
function commonProcedure(goods){
 const pairs=goods.map(g=>{const found=rows(g,'Procedure');if(found.length!==1)return null;
  const requestedProcedure=scalar(found[0],'requestedProcedure'),previousProcedure=scalar(found[0],'previousProcedure');
  return /^\d{2}$/.test(requestedProcedure)&&/^\d{2}$/.test(previousProcedure)?{requestedProcedure,previousProcedure}:null;
 });
 return pairs[0]&&pairs.every(p=>p&&p.requestedProcedure===pairs[0].requestedProcedure&&p.previousProcedure===pairs[0].previousProcedure)?pairs[0]:null;
}
function withProcedure(node,schema,pair){
 if(!pair)return node;
 const childSchema=schema.children.find(s=>s.tag==='Procedure');if(!childSchema||childSchema.system)fail('Procedūros grupė nepasiekiama.');
 let procedure=rows(node,'Procedure')[0]||requiredNode(childSchema);
 for(const [tag,value] of Object.entries(pair))procedure=setNodeText(procedure,childSchema,tag,value);
 if(rows(node,'Procedure').length)return {...node,children:node.children.map(n=>n.tag==='Procedure'?procedure:n)};
 const order=schema.children.indexOf(childSchema),children=[...node.children],at=children.findIndex(n=>schema.children.findIndex(s=>s.tag===n.tag)>order);
 children.splice(at<0?children.length:at,0,procedure);return {...node,children};
}
function nodeCount(tree){
 let count=0;const stack=[{node:tree,depth:0}];
 while(stack.length){const {node,depth}=stack.pop();
  if(!node||typeof node.tag!=='string'||typeof node.text!=='string'||!Array.isArray(node.children)||depth>64)fail('Deklaracijos duomenų struktūra netinkama.');
  if(++count>NODE_LIMIT)fail('Pakeitimas viršytų 20 000 deklaracijos duomenų elementų ribą. Sumažinkite pridedamų prekių skaičių.');
  for(const child of node.children)stack.push({node:child,depth:depth+1});
 }return count;
}
function summary(node,index){
 const code=rows(node,'CommodityCode');
 return {item:index,number:scalar(node,'goodsItemNumber'),path:SHIPMENT+`/GoodsItem[${index}]`,
  description:scalar(node,'descriptionOfGoods'),commodityCode:code.length===1?scalar(code[0],'harmonisedSystemSubheadingCode')+scalar(code[0],'combinedNomenclatureCode'):'',
  hasData:node.children.some(n=>n.tag!=='goodsItemNumber'&&(n.text||n.children.some(c=>c.text||c.children.length)))||Object.keys(node).some(k=>!['tag','text','children'].includes(k))};
}
function remapReferences(spec,tree,numberMap,removed,conditions,warnings){
 const field=paperField(spec,tree,CONSIGNMENT);
 if(field.ambiguous)fail('Transporto duomenys nevienareikšmiai.');
 let next=tree;const changes=[];
 const removedNumbers=new Set(removed.map(r=>r.number).filter(Boolean).map(n=>BigInt(n).toString()));
 for(const [i,equipment] of rows(field.node,'TransportEquipment').entries()){
  if(!Array.isArray(equipment.children))fail('Netinkama konteinerių struktūra.');
  const refs=rows(equipment,'GoodsReference');
  if(!refs.length){warnings.push('Transporto įranga '+(scalar(equipment,'containerIdentificationNumber')||String(i+1))+' be atskirų prekių nuorodų taikoma visoms prekėms. Patikrinkite jos priskyrimą po kiekio pakeitimo.');continue;}
  const seen=new Set();
  for(const [j,ref] of refs.entries()){
   const value=scalar(ref,'goodsItemNumber');
   if(!/^\d{1,5}$/.test(value)||BigInt(value)===0n)fail('Konteinerio prekės nuoroda netinkama. Pirmiausia ją sutvarkykite.');
   const key=BigInt(value).toString(),path=CONSIGNMENT+`/TransportEquipment[${i+1}]/GoodsReference[${j+1}]/goodsItemNumber[1]`;
   if(seen.has(key))fail('Konteinerio prekių nuorodos kartojasi. Pirmiausia jas sutvarkykite.');seen.add(key);
   if(removedNumbers.has(key))fail(`Prekė ${value} susieta su transporto įranga. Prieš ją pašalindami aiškiai pakeiskite konteinerio prekių priskyrimą.`);
   if(!numberMap.has(key))fail('Konteinerio nuoroda į neegzistuojančią prekę '+value+'. Pirmiausia ją sutvarkykite.');
   const target=numberMap.get(key);
   if(BigInt(target)===BigInt(value))continue; // Keep intentional leading zeros.
   guardPath(conditions,path,value,target);
   const node=paperField(spec,next,path);if(!node.available||!node.node||node.ambiguous||node.schema.system)fail('Konteinerio nuoroda nekeičiama.');
   next=replacePaperNode(spec,next,path,{...node.node,text:target});changes.push({path,from:value,to:target});
  }
 }
 return {tree:next,changes};
}

/** Preview only. Count reduction removes trailing goods; removeItem explicitly
 * removes one selected array position. Existing nonempty numbering must already
 * be numeric 1..N (leading zeros retained). Empty draft numbers are initialized
 * in the explicit preview; arbitrary inconsistent numbering is never repaired.
 * Known current-declaration container references are remapped together; external
 * previous-document identifiers and document-line numbers are never touched.
 */
export function previewExGoodsCount(spec,tree,{count,removeItem,selectedItem=1,readOnly=false,conditions=[]}={}){
 if(readOnly)fail('Blanką leidžiama tik peržiūrėti.');
 const key=conditionsKey(conditions),{shipment,schema,goods,maximum}=state(spec,tree),beforeCount=goods.length;
 if(!Number.isSafeInteger(selectedItem)||selectedItem<1||selectedItem>beforeCount)fail('Pasirinkta prekė neegzistuoja.');
 if((count===undefined)===(removeItem===undefined))fail('Pasirinkite kiekio keitimą arba vienos prekės pašalinimą.');
 if(removeItem!==undefined&&(!Number.isSafeInteger(removeItem)||removeItem<1||removeItem>beforeCount))fail('Pašalinama prekė neegzistuoja.');
 const afterCount=removeItem===undefined?countValue(count,maximum):beforeCount-1;
 if(afterCount<1)fail('Deklaracijoje turi likti bent viena prekė.');
 const request={...(removeItem===undefined?{count:afterCount}:{removeItem}),selectedItem};
 const operation=removeItem!==undefined?'remove':afterCount>beforeCount?'add':afterCount<beforeCount?'reduce':'none';
 if(operation==='none'){
  const preview={operation,beforeCount,afterCount,nextTree:tree,nextSelected:selectedItem,added:[],removed:[],renumbered:[],referenceChanges:[],warnings:[],requiresConfirmation:false};
  previews.set(preview,{spec,tree,snapshot:JSON.stringify(tree),request,conditionsKey:key,preview:JSON.stringify(preview)});return preview;
 }
 const retained=[],retainedBySource=new Map(),removed=[],renumbered=[],added=[],numberMap=new Map(),warnings=[];
 const inheritedProcedure=afterCount>beforeCount?commonProcedure(goods):null;
 for(const [i,node] of goods.entries()){
  const number=scalar(node,'goodsItemNumber');
  if(number&&(!/^\d{1,5}$/.test(number)||BigInt(number)!==BigInt(i+1)))fail('Esami prekių numeriai turi sudaryti seką nuo 1. Prieš keisdami kiekį sutvarkykite netaisyklingą numeraciją.');
  if(i+1===removeItem||removeItem===undefined&&i>=afterCount){removed.push(summary(node,i+1));continue;}
  const nextItem=retained.length+1,text=number&&BigInt(number)===BigInt(nextItem)?number:String(nextItem),path=SHIPMENT+`/GoodsItem[${i+1}]`,nextPath=SHIPMENT+`/GoodsItem[${nextItem}]`;
  let nextNode=node;
  if(path!==nextPath)guardMoved(conditions,node,path,nextPath);
  if(number!==text){guardPath(conditions,path+'/goodsItemNumber[1]',number,text);guardPath(conditions,nextPath+'/goodsItemNumber[1]',number,text);nextNode=numberNode(node,schema,text);renumbered.push({item:i+1,nextItem,from:number,to:text,path,nextPath});}
  if(number)numberMap.set(BigInt(number).toString(),String(nextItem));
  retained.push(nextNode);retainedBySource.set(node,nextNode);
 }
 for(let i=beforeCount;i<afterCount;i++){
  const item=i+1,node=withProcedure(numberNode(requiredNode(schema),schema,String(item)),schema,inheritedProcedure),path=SHIPMENT+`/GoodsItem[${item}]`;
  guardAdded(conditions,node,path);retained.push(node);added.push({item,number:String(item),path,procedure:inheritedProcedure});
 }
 // Preserve every sibling and its position; only replace/remove GoodsItem slots.
 let insertion=0;const children=[];
 shipment.node.children.forEach(child=>{if(child.tag!=='GoodsItem'){children.push(child);return;}if(retainedBySource.has(child))children.push(retainedBySource.get(child));insertion=children.length;});
 if(added.length)children.splice(insertion,0,...retained.slice(beforeCount));
 let next=replacePaperNode(spec,tree,SHIPMENT,{...shipment.node,children});
 const references=remapReferences(spec,next,numberMap,removed,conditions,warnings);next=references.tree;
 if(tree.paper_data?.mif||goods.some(g=>g.paper_data?.mif))warnings.push('Pasikeitė prekių sudėtis. Atverkite MĮF ir perskaičiuokite paskirstymą bei bendras sumas; ankstesnės reikšmės išsaugotos.');
 if(added.length&&goods.some(g=>rows(g,'Consignee').length))warnings.push('Naudojamas gavėjų sąrašas. Naujoms prekėms priskirkite gavėją.');
 if(added.length)warnings.push(inheritedProcedure?`Naujoms prekėms pritaikoma bendra procedūra ${inheritedProcedure.requestedProcedure}/${inheritedProcedure.previousProcedure}. Kiti prekės duomenys nekopijuojami.`:'Esamų prekių procedūros nevienodos arba neužpildytos. Naujų prekių procedūrą užpildykite atskirai.');
 warnings.push('Patikrinkite bendrą faktūrinę vertę (22), vietų skaičių (6) ir naujų prekių privalomus duomenis. Bendri duomenys automatiškai neperrašyti.');
 const nextSelected=removeItem!==undefined?Math.min(selectedItem>removeItem?selectedItem-1:selectedItem,afterCount):Math.min(selectedItem,afterCount);
 const preview={operation,beforeCount,afterCount,nextTree:next,nextSelected,added,removed,renumbered,referenceChanges:references.changes,warnings,nodeCount:nodeCount(next),maximum,inheritedProcedure,
  requiresConfirmation:removed.length>0||renumbered.length>0||references.changes.length>0};
 previews.set(preview,{spec,tree,snapshot:JSON.stringify(tree),request,conditionsKey:key,preview:JSON.stringify(preview)});return preview;
}

export function exGoodsCountContextProblem(opened,current){
 if(!opened||!current||['spec','tree','selectedItem','recordId','clientId','userId'].some(k=>opened[k]!==current[k]))return 'Deklaracija, pasirinkta prekė arba naudotojo aplinka pasikeitė. Atverkite kiekio keitimą iš naujo.';
 if(current.readOnly)return 'Blanką leidžiama tik peržiūrėti.';
 if(conditionsKey(opened.conditions||[])!==conditionsKey(current.conditions||[]))return 'Pasikeitė laukų taikymo sąlygos. Peržiūrėkite pakeitimą iš naujo.';
 return '';
}
export function commitExGoodsCount(opened,current,preview,{confirmed=false}={}){
 const problem=exGoodsCountContextProblem(opened,current);if(problem)fail(problem);
 const saved=previews.get(preview);
 if(!saved||saved.spec!==opened.spec||saved.tree!==opened.tree||saved.request.selectedItem!==opened.selectedItem||saved.snapshot!==JSON.stringify(current.tree)||saved.preview!==JSON.stringify(preview))fail('Kiekio pakeitimo peržiūra pasikeitė. Paruoškite ją iš naujo.');
 if(saved.conditionsKey!==conditionsKey(current.conditions||[]))fail('Pasikeitė laukų taikymo sąlygos. Peržiūrėkite pakeitimą iš naujo.');
 if(preview.requiresConfirmation&&!confirmed)fail('Patvirtinkite parodytą prekių pašalinimą ir numerių pakeitimus.');
 return previewExGoodsCount(current.spec,current.tree,{...saved.request,readOnly:current.readOnly,conditions:current.conditions||[]}).nextTree;
}

// Undo has different condition paths after adding/removing goods. Compare the
// inverse data delta against CURRENT conditions, not the old condition array.
// Identity/record/client/user and "no intervening edit" checks remain with UI.
export function exGoodsUndoProblem(spec,before,after,{conditions=[],readOnly=false}={}){
 try{
  if(readOnly)fail('Blanką leidžiama tik peržiūrėti.');
  conditionsKey(conditions);state(spec,before);state(spec,after);nodeCount(before);nodeCount(after);
  const metadata=node=>Object.fromEntries(Object.entries(node||{}).filter(([k])=>!['tag','text','children'].includes(k)));
  function inverse(current,restored,path){
   if(!restored||current===restored||JSON.stringify(current)===JSON.stringify(restored))return;
   if(!current||current.tag!==restored.tag){
    if(restored.children.length)guardAdded(conditions,restored,path);
    else if(restored.text||Object.keys(metadata(restored)).length)guardPath(conditions,path,undefined,restored);
    return;
   }
   if(restored.text&&restored.text!==current.text)guardPath(conditions,path,current.text,restored.text);
   if(JSON.stringify(metadata(current))!==JSON.stringify(metadata(restored)))guardPath(conditions,path,metadata(current),metadata(restored));
   const tags=new Set([...current.children,...restored.children].map(n=>n.tag));
   for(const tag of tags){const old=rows(current,tag),next=rows(restored,tag);
    for(let i=0;i<Math.max(old.length,next.length);i++)inverse(old[i],next[i],path+'/'+tag+`[${i+1}]`);
   }
  }
  inverse(after,before,'Declaration');return '';
 }catch(error){return error?.message||String(error);}
}
