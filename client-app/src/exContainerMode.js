import {paperField,replacePaperNode} from './paperBlankModel.js';
import {exContainerState,applyExContainers} from './exContainers.js';
import {conditionalFieldState} from './bdTypeModel.js';

const PROFILE='ex-ie515-3.10',SHIPMENT='Declaration/GoodsShipment[1]',CONSIGNMENT=SHIPMENT+'/Consignment[1]',INDICATOR=CONSIGNMENT+'/containerIndicator[1]';
const own=(object,key)=>Object.prototype.hasOwnProperty.call(object,key);
const rows=(node,tag)=>(node?.children||[]).filter(child=>child.tag===tag);
const fail=message=>{throw new Error(message)};
function scalar(node,tag){
 const found=rows(node,tag);
 if(found.length>1||found.some(child=>typeof child.text!=='string'||!Array.isArray(child.children)||child.children.length))fail('Konteinerių duomenys nevienareikšmiai: '+tag+'.');
 return found[0]?.text||'';
}
function positive(value){
 if(typeof value!=='string'||!/^[0-9]{1,5}$(?![\s\S])/.test(value)||BigInt(value)===0n)fail('Konteinerių arba prekių nuorodų numeriai netinkami.');
 return BigInt(value).toString();
}
function explicitMode(node){
 const data=node.paper_data;
 if(data===undefined)return null;
 if(!data||typeof data!=='object'||Array.isArray(data)||data.version!==1||data.profile!==PROFILE)fail('Netinkami vietiniai EX blanko duomenys.');
 const value=data.container_display_mode;
 if(!own(data,'container_display_mode')||value===null)return null;
 if(value!=='marks'&&value!=='containers')fail('Nežinomas konteinerių rodymo režimas.');
 return value;
}
function selected(spec,tree,path){
 if(spec?.id!==PROFILE||typeof path!=='string'||!/^Declaration\/GoodsShipment\[1\]\/GoodsItem\[[1-9][0-9]*\]$(?![\s\S])/.test(path))fail('Pasirinkite EX prekės įrašą.');
 const field=paperField(spec,tree,path),shipment=paperField(spec,tree,SHIPMENT),consignment=paperField(spec,tree,CONSIGNMENT);
 if(!field.node||field.ambiguous||!shipment.node||shipment.ambiguous||consignment.ambiguous||!consignment.schema)fail('Prekės arba transporto duomenys nevienareikšmiai.');
 return {node:field.node,shipment:shipment.node,consignment:consignment.node,explicitMode:explicitMode(field.node)};
}
function setLocalMode(spec,tree,path,mode){
 const field=selected(spec,tree,path);
 if(field.explicitMode===mode)return tree;
 const data=field.node.paper_data||{version:1,profile:PROFILE};
 return replacePaperNode(spec,tree,path,{...field.node,paper_data:{...data,container_display_mode:mode}});
}
function association(spec,tree,path,source){
 const equipment=rows(source.consignment,'TransportEquipment');
 const numbers=equipment.map(node=>scalar(node,'containerIdentificationNumber'));
 // A new blank has no goods number yet. Empty/seal-only equipment is not a
 // container list, and must not force numbering or a write during rendering.
 if(!numbers.some(number=>number.trim()!==''))return [];
 if(numbers.some(number=>number.trim()!==''&&/[\u0000-\u001f\u007f]/.test(number)))fail('Konteinerio numeryje yra valdymo ženklų.');
 const known=new Set(rows(source.shipment,'GoodsItem').map(node=>positive(scalar(node,'goodsItemNumber'))));
 for(const node of equipment){
  positive(scalar(node,'sequenceNumber'));
  for(const reference of rows(node,'GoodsReference')){
   positive(scalar(reference,'sequenceNumber'));
   if(!known.has(positive(scalar(reference,'goodsItemNumber'))))fail('Konteinerio nuoroda nurodo neegzistuojančią prekę.');
  }
 }
 const state=exContainerState(spec,tree,path);
 return [...state.rows.filter(row=>row.implicit),...state.rows.filter(row=>!row.implicit)].map(row=>row.number.trim()).filter(Boolean);
}

// Missing/null is compatibility auto, never a stored inference. An explicit
// containers selection with an empty list remains selected and shows two blanks.
export function exContainerModeState(spec,tree,path){
 const source=selected(spec,tree,path),numbers=association(spec,tree,path,source),hasContainers=numbers.length>0;
 const mode=source.explicitMode||(hasContainers?'containers':'marks'),indicator=scalar(source.consignment,'containerIndicator');
 return {mode,explicitMode:source.explicitMode,automatic:source.explicitMode===null,hasContainers,numbers,indicator,indicatorMismatch:hasContainers&&indicator!=='1'};
}
function ensureIndicator(spec,tree,conditions){
 const field=paperField(spec,tree,INDICATOR);
 if(!field.available||field.ambiguous||field.schema.system)fail('19 konteinerių požymis nepasiekiamas.');
 if(field.value==='1')return tree;
 for(let path=INDICATOR;path;path=path.includes('/')?path.slice(0,path.lastIndexOf('/')):''){
  const state=conditionalFieldState(conditions,path,field.value);
  if(state.disabled||state.prohibited)fail(state.reason||'19 konteinerių požymis šiuo metu neaktyvus.');
 }
 return replacePaperNode(spec,tree,INDICATOR,{...(field.node||{tag:'containerIndicator',children:[]}),text:'1'});
}
export function setExContainerMode(spec,tree,path,mode,{readOnly=false,conditions=[]}={}){
 if(readOnly)fail('Blanką leidžiama tik peržiūrėti.');
 if(mode!=='marks'&&mode!=='containers')fail('Pasirinkite konteinerių arba ženklų rodymą.');
 const state=exContainerModeState(spec,tree,path);
 const next=mode==='containers'&&state.hasContainers?ensureIndicator(spec,tree,conditions):tree;
 return setLocalMode(spec,next,path,mode);
}

// Commit the existing current-goods equipment editor and its display choice as
// one immutable operation. Cancel must never call this function.
export function applyExContainerMode(spec,tree,path,editedRows,options={}){
 if(options.readOnly)fail('Blanką leidžiama tik peržiūrėti.');
 exContainerModeState(spec,tree,path);
 // The list editor's legacy default updates19 for any goods' containers. Here
 // only this good's committed list may activate19; ensureIndicator also keeps
 // its leaf metadata and checks ancestor conditions before returning any tree.
 const next=applyExContainers(spec,tree,path,editedRows,{...options,updateIndicator:false});
 const beforeEquipment=rows(paperField(spec,tree,CONSIGNMENT).node,'TransportEquipment');
 const afterEquipment=rows(paperField(spec,next,CONSIGNMENT).node,'TransportEquipment');
 if(JSON.stringify(beforeEquipment)!==JSON.stringify(afterEquipment)){
  for(let ancestor=CONSIGNMENT;ancestor;ancestor=ancestor.includes('/')?ancestor.slice(0,ancestor.lastIndexOf('/')):''){
   const condition=conditionalFieldState(options.conditions||[],ancestor,'');
   if(condition.disabled||condition.prohibited)fail(condition.reason||'Konteinerių duomenys šiuo metu neaktyvūs.');
  }
 }
 const state=exContainerModeState(spec,next,path);
 return setExContainerMode(spec,next,path,state.hasContainers?'containers':'marks',options);
}

// Run only at an explicit tree commit boundary, never on load/render. This is
// the native D19->SAR=false display cascade; it does not erase equipment/marks.
export function reconcileExContainerModes(spec,before,next,{readOnly=false}={}){
 if(spec?.id!==PROFILE||before===next)return next;
 const oldField=paperField(spec,before,INDICATOR),newField=paperField(spec,next,INDICATOR);
 if(oldField.ambiguous||newField.ambiguous)fail('19 konteinerių požymis nevienareikšmis.');
 if(oldField.value==='0'||newField.value!=='0')return next;
 if(readOnly)fail('Blanką leidžiama tik peržiūrėti.');
 const shipment=paperField(spec,next,SHIPMENT);
 if(!shipment.node||shipment.ambiguous)fail('Prekių duomenys nevienareikšmiai.');
 let result=next;
 for(const [index] of rows(shipment.node,'GoodsItem').entries())result=setLocalMode(spec,result,SHIPMENT+`/GoodsItem[${index+1}]`,'marks');
 return result;
}

// Caller must use this only for explicit new declarations, never opened/copy
// data. Ambiguous shapes are left untouched for the normal repair workflow.
export function initializeNewExGoodsNumber(spec,tree){
 if(spec?.id!==PROFILE)return tree;
 const shipment=paperField(spec,tree,SHIPMENT);
 if(!shipment.node||shipment.ambiguous)return tree;
 const goods=rows(shipment.node,'GoodsItem');
 if(goods.length!==1)return tree;
 const number=rows(goods[0],'goodsItemNumber'),path=SHIPMENT+'/GoodsItem[1]/goodsItemNumber[1]',field=paperField(spec,tree,path);
 if(number.length!==1||typeof number[0].text!=='string'||number[0].text!==''||!Array.isArray(number[0].children)||number[0].children.length||!field.available||field.ambiguous||field.schema.system||field.schema.children.length)return tree;
 return replacePaperNode(spec,tree,path,{...number[0],text:'1'});
}
