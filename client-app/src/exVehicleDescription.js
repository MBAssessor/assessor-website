// Installed Car.CopyDataToName / PushTemplateToTextOutput and L1..L10 actions.
// Every result is dialog-local text. This module never reads or writes a tree,
// settings, clipboard or network and is not a vehicle/VIN validation service.
export const DEFAULT_VEHICLE_TEMPLATE='[L01] [L02], [L03], PGM/MT [L04], K/NR [L05], VR/NR [L06], [L07] CMQ, [L08] KW, [L09], [L10]';
export const VEHICLE_DESCRIPTION_LIMIT=512;
export const VEHICLE_TEMPLATE_LIMIT=4096;
export const VEHICLE_DESCRIPTION_TOKENS=Object.freeze([
 {token:'L01',field:'brand',listId:'3LT'},
 {token:'L02',field:'model'},
 {token:'L03',field:'colour'},
 {token:'L04',field:'yearOfProduction',digits:4},
 {token:'L05',field:'vinNumber'},
 {token:'L06',field:'engineNumber'},
 {token:'L07',field:'capacityOfEngine',digits:5},
 {token:'L08',field:'powerOfEngine',digits:4},
 {token:'L09',field:'typeOfFuel',listId:'11LT'},
 {token:'L10',field:'description'}
].map(Object.freeze));
const object=value=>value!==null&&typeof value==='object'&&!Array.isArray(value);
const tokens=new Set(VEHICLE_DESCRIPTION_TOKENS.map(row=>row.token));
const length=text=>Array.from(text).length;
function string(value,label){if(typeof value!=='string')throw new Error(label+': reikia teksto.');return value}
function templateText(value){
 string(value,'Aprašo šablonas');
 if(length(value)>VEHICLE_TEMPLATE_LIMIT)throw new Error('Aprašo šablonas per ilgas (daugiausia '+VEHICLE_TEMPLATE_LIMIT+' ženklų).');
 return value;
}
function integerValue(value,digits){
 // Native Int32 wrappers display zero for an empty field. This changes only a
 // token in the proposed caption, never an absent canonical numeric field.
 if(value==='')return {text:'0',positive:false};
 if(!/^[+-]?\d+(?![\s\S])/.test(value))return null;
 const significant=value.replace(/^[+-]?0*/,'');
 if(significant.length>digits||value.length>32)return null;
 const n=BigInt(value);return {text:n.toString(),positive:n>0n};
}

/** labels: {brand:{code,label}, typeOfFuel:{code,label}}. A label is usable only
 * for exactly the current field code. The caller must bind its asynchronous
 * lookup to the current card/context and reject ambiguous catalogue results.
 */
export function vehicleDescriptionValues(fields={},labels={}){
 if(!object(fields)||!object(labels))throw new Error('Netinkami automobilio aprašo duomenys.');
 const values={},unresolved=[],problems=[];let empty=true;
 for(const definition of VEHICLE_DESCRIPTION_TOKENS){
  const {token,field,listId,digits}=definition,value=fields[field]??'';
  if(typeof value!=='string'){
   values[token]=null;empty=false;problems.push({token,field,reason:'not-text'});continue;
  }
  if(digits){
   const number=integerValue(value,digits);
   if(!number){values[token]=null;empty=false;problems.push({token,field,reason:'invalid-integer'});continue}
   values[token]=number.text;if(number.positive)empty=false;continue;
  }
  if(value!=='')empty=false;
  if(!listId){values[token]=value;continue}
  if(value===''){values[token]='';continue}
  const found=labels[field];
  if(!object(found)||found.code!==value||typeof found.label!=='string'||!found.label.trim()){
   values[token]=null;
   unresolved.push({token,field,code:value,listId,reason:object(found)&&found.code!==value?'different-code':'missing-label'});
  }else values[token]=found.label;
 }
 return {values,empty,unresolved,problems};
}
function result(text,output,extra={}){
 return {text,changed:text!==output,blocked:false,reason:'generated',empty:false,
  unresolved:[],problems:[],length:length(text),overLimit:length(text)>VEHICLE_DESCRIPTION_LIMIT,...extra};
}
function dependencies(data,needed){
 const unresolved=data.unresolved.filter(item=>needed.has(item.token));
 const problems=data.problems.filter(item=>needed.has(item.token));
 return {unresolved,problems};
}
// One pass over the TEMPLATE, not over inserted field text. Unknown/lowercase
// [Ldd] template markers are removed as native cleanup does. User field values
// containing '$&', '[L02]' etc. remain literal instead of being reinterpreted.
function substitute(template,values,selected=null){
 return template.replace(/\[([Ll]\d{2})\]/g,(_,token)=>
  tokens.has(token)&&(!selected||token===selected)?values[token]??'':'');
}

export function generateVehicleDescription({fields={},labels={},template=DEFAULT_VEHICLE_TEMPLATE,output=''}={}){
 templateText(template);string(output,'Esamas aprašymo buferis');
 const data=vehicleDescriptionValues(fields,labels);
 if(data.empty)return result(output,output,{reason:'empty-card',empty:true});
 const needed=new Set([...template.matchAll(/\[(L\d{2})\]/g)].map(match=>match[1]).filter(token=>tokens.has(token)));
 const missing=dependencies(data,needed);
 if(missing.unresolved.length||missing.problems.length)return result(output,output,{...missing,blocked:true,reason:'unresolved-values'});
 return result(substitute(template,data.values),output);
}

export function appendVehicleDescriptionRow({token,fields={},labels={},template=DEFAULT_VEHICLE_TEMPLATE,output='',automatic=false}={}){
 if(!tokens.has(token))throw new Error('Pasirinkite aprašo lauką L01–L10.');
 templateText(template);string(output,'Esamas aprašymo buferis');
 if(typeof automatic!=='boolean')throw new Error('Netinkamas automatinio aprašo režimas.');
 if(automatic)return result(output,output,{blocked:true,reason:'automatic-mode'});
 const segment=template.split(',').find(text=>text.includes('['+token+']'));
 if(segment===undefined)return result(output,output,{reason:'token-not-in-template'});
 const data=vehicleDescriptionValues(fields,labels),missing=dependencies(data,new Set([token]));
 if(missing.unresolved.length||missing.problems.length)return result(output,output,{...missing,blocked:true,reason:'unresolved-values'});
 const addition=substitute(segment,data.values,token);
 return result(output+(output!==''?', ':'')+addition,output,{reason:'row-appended',segment});
}

export function clearVehicleDescription(output=''){
 string(output,'Esamas aprašymo buferis');
 return result('',output,{reason:'cleared'});
}
// Native RestoreTemplate does not itself regenerate or clear the output.
export function restoreVehicleDescriptionTemplate(){return DEFAULT_VEHICLE_TEMPLATE}
