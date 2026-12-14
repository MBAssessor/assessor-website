import {blankNode,paperField,replacePaperNode} from './paperBlankModel.js';
import {conditionalFieldState} from './bdTypeModel.js';
import {declaredPackageTotal} from './exPaperTotals.js';

const PROFILE='ex-ie515-3.10';
const tags=['typeOfPackages','numberOfPackages','shippingMarks'];
function values(node,tag){return (node?.children||[]).filter(n=>n.tag===tag)}
function text(node,tag){const rows=values(node,tag);if(rows.length>1)throw new Error('Pakuotėje kartojasi '+tag+'. Patikslinkite visus duomenis.');return rows[0]?.text||''}
function goodsState(spec,tree,path){
 if(spec.id!==PROFILE||!/^Declaration\/GoodsShipment\[1\]\/GoodsItem\[[1-9]\d*\]$/.test(path))throw new Error('Pasirinkite EX prekės įrašą.');
 const goods=paperField(spec,tree,path);
 if(!goods.node||goods.ambiguous||goods.node.tag!=='GoodsItem')throw new Error('Prekės duomenys nevienareikšmiai.');
 return goods;
}
export function packageCount(value){
 if(typeof value!=='string'||!/^[0-9]{0,8}$/.test(value))throw new Error('Pakuočių skaičius: iki 8 skaitmenų, be trupmenų ar minuso.');
 return value;
}
export function packageType(value,{draft=false}={}){
 if(typeof value!=='string'||!/^[A-Za-z0-9]*$/.test(value))throw new Error('Pakuotės rūšis turi būti tekstinis ASCII kodas.');
 const normalized=value.toUpperCase();
 if(!(draft?/^[A-Z0-9]{0,2}$/:/^(?:[A-Z0-9]{2})?$/).test(normalized))throw new Error('Pakuotės rūšis: dviejų ženklų kodas.');
 return normalized;
}
export function packageMarks(value){if(typeof value!=='string'||value.length>512)throw new Error('Pakuotės ženklai ir numeriai: iki 512 ženklų.');return value}
export function nativeInnerPackaging(spec,tree,path){
 const goods=goodsState(spec,tree,path),saved=goods.node.paper_data?.values||{};
 // Never infer local inner packaging from an existing canonical second row.
 return {count:saved.inner_package_count||'',type:saved.inner_package_type||''};
}
export function setNativeInnerPackaging(spec,tree,path,patch,{readOnly=false,conditions=[]}={}){
 if(readOnly)throw new Error('Blanką leidžiama tik peržiūrėti.');
 if(!patch||typeof patch!=='object'||Object.keys(patch).some(k=>!['count','type'].includes(k)))throw new Error('Netinkami vidinės pakuotės duomenys.');
 const goods=goodsState(spec,tree,path),before=nativeInnerPackaging(spec,tree,path),next={...before,...patch};
 next.count=packageCount(next.count);next.type=packageType(next.type,{draft:true});
 if(next.count===before.count&&next.type===before.type)return tree;
 const state=conditionalFieldState(conditions,path,JSON.stringify(goods.node));
 const packages=conditionalFieldState(conditions,path+'/Packaging',before.count||before.type);
 if(state.disabled||state.prohibited||packages.disabled||(packages.prohibited&&(next.count||next.type)))throw new Error(state.reason||packages.reason||'Pakuotės šiuo metu neaktyvios.');
 const data=goods.node.paper_data||{version:1,profile:PROFILE};
 const local={...(data.values||{})};
 if(next.count!==before.count)local.inner_package_count=next.count;
 if(next.type!==before.type)local.inner_package_type=next.type;
 return replacePaperNode(spec,tree,path,{...goods.node,paper_data:{...data,values:local}});
}
export function exPackagingState(spec,tree,path){
 const goods=goodsState(spec,tree,path),schema=goods.schema.children.find(s=>s.tag==='Packaging');
 if(!schema)throw new Error('Pakuotės šioje schemoje nepasiekiamos.');
 const nodes=values(goods.node,'Packaging'),sequences=new Set();
 const rows=nodes.map((node,sourceIndex)=>{
  const sequence=text(node,'sequenceNumber');
  if(sequence){if(!/^[0-9]{1,5}$/.test(sequence)||BigInt(sequence)===0n||sequences.has(BigInt(sequence).toString()))throw new Error('Pakuočių eilių numeriai netinkami arba kartojasi. Patikslinkite juos MDAS lange.');sequences.add(BigInt(sequence).toString())}
  return {sourceIndex,sequence,type:text(node,'typeOfPackages'),count:text(node,'numberOfPackages'),marks:text(node,'shippingMarks')};
 });
 return {goods:goods.node,goodsSchema:goods.schema,schema,rows,nodes,min:schema.min,max:schema.max,path};
}
export function exPackagingCount(spec,tree,path){return values(goodsState(spec,tree,path).node,'Packaging').length}
export function exPackagingSummary(spec,tree,path){
 try{
 const state=exPackagingState(spec,tree,path),total=declaredPackageTotal([state.goods]);
 const types=[...new Set(state.rows.map(row=>row.type))];
 return {multiple:state.rows.length>1,count:total.value,issues:total.issues,type:types.length===1?types[0]:'',
  title:total.issues.length?total.issues.join(' '):`${state.rows.length} pakuočių įrašai; bendras kiekis ${total.value}. Atskiri ženklai ir numeriai – pakuočių sąraše.`};
 }catch(error){return {multiple:true,count:null,type:'',issues:[error.message],title:error.message};}
}
export function packagingFieldState(conditions,path,row=null,tag=''){
 const value=row?(tag==='typeOfPackages'?row.type:tag==='numberOfPackages'?row.count:tag==='shippingMarks'?row.marks:row.type||row.count||row.marks):'';
 const group=conditionalFieldState(conditions,path+'/Packaging',value);
 const specific=conditionalFieldState(conditions,path+`/Packaging[${row?.sourceIndex==null?1:row.sourceIndex+1}]`+(tag?'/'+tag+'[1]':''),value);
 const goods=conditionalFieldState(conditions,path,value);
 return {disabled:group.disabled||specific.disabled||goods.disabled,prohibited:group.prohibited||specific.prohibited||goods.prohibited,reason:[group.reason,specific.reason,goods.reason].filter(Boolean).join(' ')};
}
function scalar(node,schema,tag,value){
 const before=text(node,tag);if(before===value)return node;
 const existing=values(node,tag)[0];
 if(existing)return {...node,children:node.children.map(n=>n===existing?{...n,text:value}:n)};
 if(value==='')return node;
 const children=[...node.children],index=schema.children.findIndex(s=>s.tag===tag),at=children.findIndex(n=>schema.children.findIndex(s=>s.tag===n.tag)>index);
 children.splice(at<0?children.length:at,0,{tag,text:value,children:[]});return {...node,children};
}
export function applyExPackaging(spec,tree,path,rows,{readOnly=false,conditions=[]}={}){
 if(readOnly)throw new Error('Blanką leidžiama tik peržiūrėti.');
 const state=exPackagingState(spec,tree,path);
 if(!Array.isArray(rows)||rows.length<state.min||rows.length>state.max)throw new Error(`Prekei reikia nuo ${state.min} iki ${state.max} pakuočių eilučių.`);
 const seen=new Set(),used=new Set(state.rows.filter(r=>r.sequence).map(r=>BigInt(r.sequence).toString()));
 const normalized=rows.map(row=>{
  if(!row||typeof row!=='object')throw new Error('Netinkama pakuotės eilutė.');
  const sourceIndex=row.sourceIndex;
  if(sourceIndex!=null){if(!Number.isInteger(sourceIndex)||sourceIndex<0||sourceIndex>=state.rows.length||seen.has(sourceIndex))throw new Error('Pakuotės eilutė neatitinka pradinio sąrašo.');seen.add(sourceIndex)}
  const before=sourceIndex==null?null:state.rows[sourceIndex],result={sourceIndex:sourceIndex??null,type:before&&row.type===before.type?row.type:packageType(row.type),count:before&&row.count===before.count?row.count:packageCount(row.count),marks:before&&row.marks===before.marks?row.marks:packageMarks(row.marks)};
  if(!before){const allowed=packagingFieldState(conditions,path);if(allowed.disabled||allowed.prohibited)throw new Error(allowed.reason||'Pakuočių pridėti negalima.')}
  for(const [key,tag] of [['type','typeOfPackages'],['count','numberOfPackages'],['marks','shippingMarks']])if(!before||result[key]!==before[key]){
   const allowed=packagingFieldState(conditions,path,before,tag);
   if(allowed.disabled||(allowed.prohibited&&result[key]))throw new Error(allowed.reason||'Pakuotės laukas šiuo metu neaktyvus.');
  }
  return result;
 });
 for(const before of state.rows)if(!seen.has(before.sourceIndex)){
  const allowed=packagingFieldState(conditions,path,before);
  if(allowed.disabled)throw new Error(allowed.reason||'Pakuotės pašalinti negalima.');
 }
 if(normalized.length===state.rows.length&&normalized.every((r,i)=>r.sourceIndex===i&&['type','count','marks'].every(k=>r[k]===state.rows[i][k])))return tree;
 const nextSequence=()=>{let n=1;while(used.has(String(n)))n++;if(n>99999)throw new Error('Nėra laisvo pakuotės eilės numerio.');used.add(String(n));return String(n)};
 const packages=normalized.map(row=>{
  let node=row.sourceIndex==null?blankNode(state.schema):state.nodes[row.sourceIndex];
  if(!text(node,'sequenceNumber'))node=scalar(node,state.schema,'sequenceNumber',nextSequence());
  for(const [key,tag] of [['type','typeOfPackages'],['count','numberOfPackages'],['marks','shippingMarks']])node=scalar(node,state.schema,tag,row[key]);
  return node;
 });
 const children=state.goods.children.filter(n=>n.tag!=='Packaging'),order=state.goodsSchema.children.findIndex(s=>s.tag==='Packaging'),at=children.findIndex(n=>state.goodsSchema.children.findIndex(s=>s.tag===n.tag)>order);
 children.splice(at<0?children.length:at,0,...packages);
 return replacePaperNode(spec,tree,path,{...state.goods,children});
}
