import {blankNode,paperField,paperPaths,replacePaperNode,setPaperValue} from './paperBlankModel.js';
import {principalValue,setPrincipal,changePrincipalEori,setLocalValue} from './exPaperData.js';
import {conditionalFieldState} from './bdTypeModel.js';
import {supplementRows,commitSupplementDraft} from './supplementLayout.js';

export const MDAS_CARRIER='Declaration/GoodsShipment[1]/Consignment[1]/Carrier[1]';
export const MDAS_CARRIER_EORI=MDAS_CARRIER+'/identificationNumber[1]';
export const MDAS_CULTURE_KEY='culture_license_item_number';
const normalize=path=>path.replace(/\[1\](?=\/|$)/g,'');
function conditionSignature(ctx){
 const paths=supplementRows(ctx.spec,ctx.kind,ctx.item).filter(row=>!row.readOnly&&!row.localKey).map(row=>normalize(row.path));
 const related=(a,b)=>a===b||a.startsWith(b+'/')||b.startsWith(a+'/')||a.startsWith(b+'[')||b.startsWith(a+'[');
 return JSON.stringify((ctx.conditions||[]).filter(row=>paths.some(path=>related(path,normalize(row.path)))).map(({path,status})=>({path:normalize(path),status})).sort((a,b)=>(a.path+a.status).localeCompare(b.path+b.status)));
}
export function captureMdasContext(context){return {...context,conditionSignature:conditionSignature(context)}}
export function mdasContextProblem(opened,current,{view=false}={}){
 if(current.readOnly&&(!view||!opened?.readOnly))return 'Blanką leidžiama tik peržiūrėti.';
 if(!opened||opened.spec!==current.spec||opened.tree!==current.tree||['recordId','clientId','userId','kind','item','readOnly'].some(key=>opened[key]!==current[key]))return 'Pasikeitė deklaracija, prekė arba naudotojo aplinka. Atverkite MDAS langą iš naujo.';
 if(opened.conditionSignature!==conditionSignature(current))return 'Pasikeitė šio lango laukų pildymo sąlygos. Atverkite MDAS langą iš naujo.';
 return '';
}
export function mdasFieldState(ctx,path){
 const field=paperField(ctx.spec,ctx.tree,path);
 if(ctx.readOnly||!field.available||field.ambiguous||field.schema?.system)return {editable:false,prohibited:false,reason:'Šio lauko dabar keisti negalima.'};
 let prohibited=false,reason='';
 for(let current=path;current;current=current.includes('/')?current.slice(0,current.lastIndexOf('/')):''){const state=conditionalFieldState(ctx.conditions||[],current,field.value);if(state.prohibited){prohibited=true;reason=state.reason||'Laukas šiai deklaracijai netaikomas; įrašytą reikšmę galima išvalyti.'}}
 return {editable:true,prohibited,reason};
}
function assertField(ctx,path,value,oldValue){
 const state=mdasFieldState(ctx,path),old=oldValue===undefined?paperField(ctx.spec,ctx.tree,path).value:oldValue;
 if(!state.editable||(state.prohibited&&value&&value!==old))throw new Error(state.reason);
}
function carrierField(ctx){
 if(ctx.spec.id!=='ex-ie515-3.10'||ctx.kind!=='general')throw new Error('Vežėjas pasirenkamas EX bendrų MDAS duomenų lange.');
 const field=paperField(ctx.spec,ctx.tree,MDAS_CARRIER),parent=paperField(ctx.spec,ctx.tree,MDAS_CARRIER.slice(0,MDAS_CARRIER.lastIndexOf('/'))).node;
 if(!field.available||field.ambiguous||(parent?.children||[]).filter(n=>n.tag==='Carrier').length>1)throw new Error('Vežėjo įrašas nevienareikšmis. Patikslinkite visus deklaracijos duomenis.');
 return field;
}
// Registry preview contains a full card although modern EX Carrier has only EORI.
export function mdasCarrierPicker(ctx){const field=carrierField(ctx);return {schema:{...field.schema,label:'Vežėjas'},node:{...(field.node||blankNode(field.schema)),registry_snapshot:principalValue(ctx.spec,ctx.tree)}}}
function tidyCarrier(ctx,next){
 const original=paperField(ctx.spec,ctx.tree,MDAS_CARRIER).node,field=paperField(ctx.spec,next,MDAS_CARRIER);
 if(field.node&&Object.hasOwn(field.node,'registry_snapshot')){const node={...field.node};delete node.registry_snapshot;return replacePaperNode(ctx.spec,next,MDAS_CARRIER,node)}
 // Clearing identity must not erase unrelated legacy metadata/unknown children.
 if(original&&!field.node){const extra=Object.keys(original).some(k=>!['tag','text','children','registry_snapshot'].includes(k))||original.children.some(n=>n.tag!=='identificationNumber');if(extra){const node={...original,children:original.children.map(n=>n.tag==='identificationNumber'?{...n,text:''}:n)};delete node.registry_snapshot;return replacePaperNode(ctx.spec,next,MDAS_CARRIER,node)}}
 return next;
}
export function setMdasCarrier(ctx,party){
 carrierField(ctx);
 if(!party||typeof party.eori!=='string'||!party.eori.trim())throw new Error('Pasirinktoje vežėjo kortelėje trūksta EORI. Pirmiausia papildykite kortelę.');
 assertField(ctx,MDAS_CARRIER_EORI,party.eori);
 return tidyCarrier(ctx,setPrincipal(ctx.spec,ctx.tree,party));
}
export function changeMdasCarrierEori(ctx,value){
 carrierField(ctx);assertField(ctx,MDAS_CARRIER_EORI,value);
 return tidyCarrier(ctx,changePrincipalEori(ctx.spec,ctx.tree,value));
}
export function changeMdasField(ctx,path,value){
 const row=supplementRows(ctx.spec,ctx.kind,ctx.item).find(row=>!row.readOnly&&!row.localKey&&(row.group?path.startsWith(row.path+'['):row.path===path));
 if(!row)throw new Error('Šis laukas šiame MDAS lange neredaguojamas.');
 assertField(ctx,path,value);
 if(row.carrier)return changeMdasCarrierEori(ctx,value);
 const field=paperField(ctx.spec,ctx.tree,path);
 if(field.schema.children.length||typeof value!=='string')throw new Error('Pasirinkite redaguojamą teksto lauką.');
 if(field.value===value)return ctx.tree;
 return field.node?replacePaperNode(ctx.spec,ctx.tree,path,{...field.node,text:value}):setPaperValue(ctx.spec,ctx.tree,path,value);
}
function selectedGoods(ctx){
 if(ctx.spec.id!=='ex-ie515-3.10'||ctx.kind!=='item'||!Number.isSafeInteger(ctx.item)||ctx.item<1)throw new Error('Pasirinkite EX prekės MDAS duomenis.');
 const path=paperPaths(ctx.spec,ctx.item).goods,field=paperField(ctx.spec,ctx.tree,path);
 if(!field.available||field.ambiguous||field.node?.tag!=='GoodsItem')throw new Error('Pasirinktos prekės duomenys nevienareikšmiai arba prekės nėra.');
 return {...field,path};
}
function cultureText(value){
 if(typeof value!=='string'||value.length>5||/[^0-9-]/.test(value)||!/^(-?[0-9]+)?$/.test(value))throw new Error('Kultūros vertybių leidimo eilės numeris: įrašykite sveikąjį skaičių, ne daugiau kaip 5 ženklus.');
 return value;
}
// Native D44LLEIDNR has no verified modern XML mapping. This is a goods-local
// paper value only; never confuse it with CUS, UN or a document reference.
export function changeMdasLocalValue(ctx,key,value){
 const field=selectedGoods(ctx);
 if(ctx.readOnly)throw new Error('Blanką leidžiama tik peržiūrėti.');
 if(key!==MDAS_CULTURE_KEY)throw new Error('Šis blanko rekvizitas šiame MDAS lange neredaguojamas.');
 cultureText(value);
 const old=field.node.paper_data?.values?.[key]??'';
 assertField(ctx,field.path,value,old);
 if(old===value)return ctx.tree;
 return setLocalValue(ctx.spec,ctx.tree,field.path,key,value);
}
const json=value=>JSON.stringify(value);
function checkLocalMetadata(ctx,draft,path){
 const old=paperField(ctx.spec,ctx.tree,path).node?.paper_data,next=paperField(ctx.spec,draft,path).node?.paper_data;
 if(json(old)===json(next))return;
 const value=next?.values?.[MDAS_CULTURE_KEY];
 const expected=changeMdasLocalValue(ctx,MDAS_CULTURE_KEY,value);
 if(json(paperField(ctx.spec,expected,path).node?.paper_data)!==json(next))throw new Error('MDAS langas gali keisti tik pasirinktos prekės kultūros leidimo eilės numerį.');
}
const children=(node,tag)=>(node?.children||[]).filter(child=>child.tag===tag);
function sequence(node){return children(node,'sequenceNumber')[0]?.text||''}
function groupProtected(node,schema){
 const data=Object.fromEntries(Object.entries(node||{}).filter(([key])=>!['tag','text','children'].includes(key)));
 const known=new Set(schema.children.filter(s=>!s.system&&!s.children.length).map(s=>s.tag));
 const protectedChildren=(node?.children||[]).flatMap(child=>{
  if(!known.has(child.tag))return [child];
  const metadata=Object.fromEntries(Object.entries(child).filter(([key])=>!['tag','text','children'].includes(key)));
  return Object.keys(metadata).length||child.children?.length?[{tag:child.tag,...metadata,children:child.children||[]}]:[];
 });
 return {text:node?.text||'',...data,children:protectedChildren};
}
function assertDangerousGroups(ctx,draft,row){
 const {path}=selectedGoods(ctx),field=paperField(ctx.spec,ctx.tree,row.path),schema=field.schema;
 if(!field.available||field.ambiguous||schema?.tag!=='DangerousGoods'||schema.system||!schema.children.length)throw new Error('UN numerių sąrašas šioje schemoje nepasiekiamas.');
 const before=children(paperField(ctx.spec,ctx.tree,path).node,schema.tag),after=children(paperField(ctx.spec,draft,path).node,schema.tag);
 if(json(before)===json(after))return;
 if(after.length>schema.max||after.length>99)throw new Error('Vienai prekei galima ne daugiau kaip 99 UN numerių įrašai.');
 const used=new Set(),matched=new Set();
 for(let index=0;index<after.length;index++){
  const node=after[index],at=row.path+'['+(index+1)+']',id=sequence(node);
  // Match survivors before comparing metadata: deleting row 1 shifts row 2's
  // path, but does not turn its metadata into an unrelated modification.
  let source=before.findIndex((n,i)=>!matched.has(i)&&json(n)===json(node));
  if(source<0&&id){const same=before.map((n,i)=>({n,i})).filter(({n,i})=>!matched.has(i)&&sequence(n)===id);if(same.length===1)source=same[0].i}
  if(source<0)source=before.findIndex((n,i)=>!matched.has(i)&&json(groupProtected(n,schema))===json(groupProtected(node,schema)));
  const original=source<0?null:before[source];if(source>=0)matched.add(source);
  if(json(groupProtected(original,schema))!==json(groupProtected(node,schema)))throw new Error('UN numerių sąrašas negali keisti esamų eilučių metaduomenų ar nežinomų laukų.');
  if(!Array.isArray(node.children)||node.tag!==schema.tag)throw new Error('Netinkama UN numerių sąrašo eilutė.');
  if(!original){assertField(ctx,row.path,'1','');assertField(ctx,at,'1','')}
  for(const childSchema of schema.children){
   const values=children(node,childSchema.tag),oldValues=children(original,childSchema.tag);
   if(values.length>childSchema.max)throw new Error('UN numerių eilutėje kartojasi vienkartinis laukas.');
   if(values.length&&typeof values[0].text!=='string'&&json(values)!==json(oldValues))throw new Error('UN numerių laukų reikšmės turi būti tekstas.');
   const value=values[0]?.text||'',old=oldValues[0]?.text||'';
   if(value===old&&original)continue;
   if(childSchema.system||childSchema.children.length||typeof values[0]?.text!=='string'&&values.length)throw new Error('UN numerių sąraše keičiamas nepalaikomas laukas.');
   if(value&&childSchema.tag==='unNumber'&&value.length!==4)throw new Error('UN numerį sudaro 4 ženklai.');
   if(value&&childSchema.tag==='sequenceNumber'&&(/[^0-9]/.test(value)||!/^[0-9]{1,5}$/.test(value)||BigInt(value)===0n))throw new Error('UN numerių eilės numeris turi būti teigiamas sveikasis skaičius iki 5 skaitmenų.');
   assertField(ctx,row.path,value,old);
   assertField(ctx,at+'/'+childSchema.tag+'[1]',value,old);
   if(original&&source!==index)assertField(ctx,row.path+'['+(source+1)+']/'+childSchema.tag+'[1]',value);
  }
  if(id&&/^[0-9]+$/.test(id)){const key=BigInt(id).toString();if(used.has(key))throw new Error('UN numerių eilės numeriai negali kartotis.');used.add(key)}
 }
}
function nodes(node,path,result={}){if(!node)return result;result[path]=node;const counts={};for(const child of node.children||[]){counts[child.tag]=(counts[child.tag]||0)+1;nodes(child,path+'/'+child.tag+'['+counts[child.tag]+']',result)}return result}
function otherMetadata(node,path,carrierAllowed){
 if(!node)return {};
 const data={...node};delete data.tag;delete data.text;delete data.children;
 if(carrierAllowed&&path===MDAS_CARRIER)delete data.registry_snapshot;
 if(carrierAllowed&&path==='Declaration'&&data.paper_data){const paper={...data.paper_data};delete paper.principal;delete paper.principal_linked;if(paper.version===1)delete paper.version;if(paper.profile==='ex-ie515-3.10')delete paper.profile;if(Object.keys(paper).length)data.paper_data=paper;else delete data.paper_data}
 return data;
}
export function commitMdasDraft(opened,current,draft){
 const problem=mdasContextProblem(opened,current);if(problem)throw new Error(problem);
 if(draft?.tag!==current.tree.tag)throw new Error('MDAS langas negali pakeisti deklaracijos šaknies.');
 const descriptors=supplementRows(current.spec,current.kind,current.item),local=descriptors.find(row=>row.localKey===MDAS_CULTURE_KEY),rows=descriptors.filter(row=>!row.readOnly&&!row.localKey),carrierAllowed=current.spec.id==='ex-ie515-3.10'&&current.kind==='general';
 if(local){selectedGoods(current);checkLocalMetadata(current,draft,local.path)}
 const dangerous=rows.filter(row=>row.dangerous);
 for(const row of dangerous)assertDangerousGroups(current,draft,row);
 const allowed=path=>rows.some(row=>row.group?path.startsWith(row.path+'['):row.path===path);
 const structuralAllowed=path=>allowed(path)||rows.some(row=>row.path.startsWith(path+'/'));
 const before=nodes(current.tree,current.tree.tag),after=nodes(draft,draft.tag);
 for(const path of new Set([...Object.keys(before),...Object.keys(after)])){
  if(dangerous.some(row=>path.startsWith(row.path+'[')))continue;
  if(Boolean(before[path])!==Boolean(after[path])&&!structuralAllowed(path))throw new Error('MDAS langas negali pridėti arba pašalinti kitų duomenų grupių.');
  const beforeMetadata=otherMetadata(before[path],path,carrierAllowed),afterMetadata=otherMetadata(after[path],path,carrierAllowed);
  if(local?.path===path){delete beforeMetadata.paper_data;delete afterMetadata.paper_data}
  if(JSON.stringify(beforeMetadata)!==JSON.stringify(afterMetadata))throw new Error('MDAS langas negali keisti kitų blanko rekvizitų ar metaduomenų.');
  const old=before[path]?.text||'',value=after[path]?.text||'';
  if(old===value)continue;
  if(!allowed(path))throw new Error('Pakeitimas nepatenka į šio MDAS lango duomenų apimtį.');
  assertField(current,path,value);
 }
 if(carrierAllowed){const expected=paperField(current.spec,draft,MDAS_CARRIER_EORI).value,snapshot=draft.paper_data?.principal;
  const identityChanged=expected!==paperField(current.spec,current.tree,MDAS_CARRIER_EORI).value;
  const cardChanged=JSON.stringify(snapshot)!==JSON.stringify(current.tree.paper_data?.principal)||draft.paper_data?.principal_linked!==current.tree.paper_data?.principal_linked;
  if((identityChanged||cardChanged)&&(!snapshot||snapshot.eori!==expected||draft.paper_data?.principal_linked!==true))throw new Error('Vežėjo EORI nesutampa su pasirinktais 50 laukelio rekvizitais.');
  const oldDuplicate=before[MDAS_CARRIER]?.registry_snapshot,newDuplicate=after[MDAS_CARRIER]?.registry_snapshot;
  if(newDuplicate&&(identityChanged||cardChanged||JSON.stringify(oldDuplicate)!==JSON.stringify(newDuplicate)))throw new Error('Vežėjo kortelė turi būti pasirenkama MDAS vežėjo lauke.');
 }
 return commitSupplementDraft(opened.tree,current.tree,draft);
}
