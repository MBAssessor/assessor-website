import {blankNode,paperField,paperPaths,replacePaperNode,setPaperValue} from './paperBlankModel.js';
import {EX_PROFILE} from './exPaperData.js';

const authorizationAlternatives=['unLocode','CustomsOffice','GNSS','EconomicOperator','Address','PostcodeAddress'];
const officeAlternatives=['unLocode','authorisationNumber','additionalIdentifier','GNSS','EconomicOperator','Address','PostcodeAddress','ContactPerson'];
const scalar=(node,tag)=>node?.children.find(n=>n.tag===tag)?.text||'';

// Do not repair ambiguous imported structures by picking their first child.
function inspectNode(schema,node){
 if(!node)return;
 if(node.tag!==schema.tag||typeof node.text!=='string'||!Array.isArray(node.children))throw new Error('Netinkama 30 laukelio duomenų struktūra.');
 const counts=new Map();
 for(const child of node.children){
  const field=schema.children.find(s=>s.tag===child.tag);
  if(!field)throw new Error('30 laukelyje yra neatpažintas duomenų elementas: '+child.tag+'.');
  const count=(counts.get(child.tag)||0)+1;counts.set(child.tag,count);
  if(count>field.max)throw new Error('30 laukelyje kartojasi vienareikšmis duomenų elementas: '+child.tag+'.');
  inspectNode(field,child);
 }
}
function fieldAt(spec,tree,path){
 const field=paperField(spec,tree,path);
 if(!field.available||field.ambiguous)throw new Error('Nepavyko vienareikšmiškai nustatyti 30 laukelio arba pateikimo muitinės įstaigos.');
 return field;
}
function meaningfulChanges(schema,node,path){
 if(!node)return [];
 if(!schema.children.length)return node.text.trim()?[{path,label:schema.label||schema.tag,before:node.text,after:'',kind:'remove'}]:[];
 const counts=new Map();
 return node.children.flatMap(child=>{
  const index=(counts.get(child.tag)||0)+1;counts.set(child.tag,index);
  return meaningfulChanges(schema.children.find(s=>s.tag===child.tag),child,path+'/'+child.tag+'['+index+']');
 });
}

export function goodsLocationState(spec,tree){
 if(spec.id!==EX_PROFILE)throw new Error('Ši 30 laukelio sąsaja skirta EX / IE515 blankui.');
 const path=paperPaths(spec).consignment+'/LocationOfGoods[1]',field=fieldAt(spec,tree,path);
 inspectNode(field.schema,field.node);
 const officePath='Declaration/CustomsOfficeOfPresentation[1]/referenceNumber[1]',office=fieldAt(spec,tree,officePath);
 const type=scalar(field.node,'typeOfLocation'),qualifier=scalar(field.node,'qualifierOfIdentification');
 const mode=type==='C'&&qualifier==='Y'?'authorization':type==='A'&&qualifier==='V'?'office':type||qualifier?'alternative':'empty';
 return {...field,path,type,qualifier,mode,authorization:scalar(field.node,'authorisationNumber'),presentationOffice:office.value,officePath};
}

// Installed HxByExportFiller.PrepareLocationOfGoods: a D30 authorisation maps to
// C/Y; empty D30 maps to A/V and CustomsOfficeOfPresentation. R654LT forbids
// mixing alternative location branches. D004 is not consulted by this mapping.
// Planning never changes the declaration and exposes every nonempty field that
// the switch would discard, so the UI can obtain an explicit choice first.
export function planGoodsLocationAuthorization(spec,tree,value){
 if(typeof value!=='string')throw new Error('Prekių vietos leidimo numeris turi būti tekstas.');
 const state=goodsLocationState(spec,tree),authorization=value.trim(),isAuthorization=Boolean(authorization);
 const authSchema=state.schema.children.find(s=>s.tag==='authorisationNumber');
 const max=Number(authSchema?.facets?.maxLength||35);
 if(authorization.length>max)throw new Error('Prekių vietos leidimo numeris negali viršyti '+max+' ženklų.');
 const targetType=isAuthorization?'C':'A',targetQualifier=isAuthorization?'Y':'V',conflicts=[];
 if(state.mode==='alternative')for(const [tag,before,after] of [['typeOfLocation',state.type,targetType],['qualifierOfIdentification',state.qualifier,targetQualifier]]){
  if(before.trim()&&before!==after)conflicts.push({path:state.path+'/'+tag+'[1]',label:state.schema.children.find(s=>s.tag===tag).label,before,after,kind:'replace'});
 }
 const removedTags=isAuthorization?authorizationAlternatives:officeAlternatives;
 for(const tag of removedTags){
  // Clearing the authorisation is the direct user edit, not an incidental loss.
  if(tag==='authorisationNumber')continue;
  const field=state.schema.children.find(s=>s.tag===tag);
  state.node?.children.filter(n=>n.tag===tag).forEach((node,index)=>conflicts.push(...meaningfulChanges(field,node,state.path+'/'+tag+'['+(index+1)+']')));
 }
 if(!isAuthorization){
  const current=fieldAt(spec,tree,state.path+'/CustomsOffice[1]/referenceNumber[1]');
  if(current.value.trim()&&current.value!==state.presentationOffice.trim())conflicts.push({path:state.path+'/CustomsOffice[1]/referenceNumber[1]',label:current.schema.label,before:current.value,after:state.presentationOffice.trim(),kind:'replace'});
 }
 const node=state.node||blankNode(state.schema);
 let next=replacePaperNode(spec,tree,state.path,{...node,children:node.children.filter(n=>!removedTags.includes(n.tag))});
 for(const [tag,text] of [['typeOfLocation',targetType],['qualifierOfIdentification',targetQualifier]])next=setPaperValue(spec,next,state.path+'/'+tag+'[1]',text);
 if(!isAuthorization){
  const office=fieldAt(spec,next,state.path+'/CustomsOffice[1]');
  if(!office.node)next=replacePaperNode(spec,next,state.path+'/CustomsOffice[1]',blankNode(office.schema));
 }
 next=setPaperValue(spec,next,state.path+(isAuthorization?'/authorisationNumber[1]':'/CustomsOffice[1]/referenceNumber[1]'),isAuthorization?authorization:state.presentationOffice.trim());
 if(JSON.stringify(tree)===JSON.stringify(next))next=tree;
 return {next,conflicts,requiresConfirmation:conflicts.length>0,mode:isAuthorization?'authorization':'office',authorization,presentationOffice:state.presentationOffice,incomplete:!isAuthorization&&!state.presentationOffice.trim()};
}

export function applyGoodsLocationAuthorization(spec,tree,value,{confirmSwitch=false}={}){
 const plan=planGoodsLocationAuthorization(spec,tree,value);
 if(plan.requiresConfirmation&&confirmSwitch!==true){
  const error=new Error('30 laukelyje yra kitokios vietos duomenų. Peržiūrėkite pakeitimus ir aiškiai patvirtinkite vietos nustatymo būdo keitimą.');
  error.code='LOCATION_SWITCH_CONFIRMATION_REQUIRED';error.conflicts=plan.conflicts;throw error;
 }
 return plan.next;
}
