import {paperField,replacePaperNode} from './paperBlankModel.js';
import {conditionalFieldState} from './bdTypeModel.js';

export const RETURN_CODE_COLUMNS=Object.freeze([
 Object.freeze({key:'code',label:'Pavad.',width:100}),
 Object.freeze({key:'value',label:'Kiekis',width:120}),
]);
export const RETURN_CODE_GEOMETRY=Object.freeze({width:375,height:500});
const PROFILE='ex-ie515-3.10';
const own=(row,key)=>Object.prototype.hasOwnProperty.call(row,key);

export function normalizeReturnValue(value){
 if(typeof value!=='string')throw new Error('Kiekį įveskite tekstu.');
 const text=value.trim().replace(',','.');
 if(!text)return '';
 if(!/^-?[0-9]+(?:\.[0-9]{1,5})?$/.test(text))throw new Error('Kiekis: skaičius su iki 5 skaitmenų po kablelio; neigiamos reikšmės leidžiamos.');
 if(text.length>15)throw new Error('Kiekis: iki 15 ženklų, įskaitant minusą ir dešimtainį skyriklį.');
 return text;
}

export function normalizeReturnCode(value){
 if(typeof value!=='string')throw new Error('Kodą įveskite tekstu.');
 const code=value.trim().toUpperCase();
 if(code&&!/^[A-Z0-9]{6}$/.test(code))throw new Error('BŽŪP kodą sudaro 6 ženklai.');
 return code;
}

export function returnCodeChoices(catalog,query=''){
 if(catalog?.format!=='assessor-ex-return-code-catalog-v1'||!Array.isArray(catalog.codes))throw new Error('Netinkamas mdokum žinyno formatas.');
 const needle=String(query).trim().toLocaleLowerCase('lt');
 return catalog.codes.filter(row=>!needle||row.code.toLocaleLowerCase('lt').includes(needle)||row.label.toLocaleLowerCase('lt').includes(needle));
}

function goodsField(spec,tree,path){
 const field=paperField(spec,tree,path);
 if(spec.id!==PROFILE||field.node?.tag!=='GoodsItem'||field.ambiguous)throw new Error('Pasirinkite vienareikšmį EX prekės įrašą.');
 return field;
}

export function returnCodeState(spec,tree,path){
 const field=goodsField(spec,tree,path),stored=field.node.paper_data?.additional_return_codes||[];
 if(!Array.isArray(stored)||stored.length>1000)throw new Error('Netinkamas papildomų kodų sąrašas.');
 const rows=stored.map((row,sourceIndex)=>{
  if(!row||typeof row!=='object'||Array.isArray(row))throw new Error('Netinkama papildomo kodo eilutė.');
  const native=own(row,'code')&&own(row,'value');
  if(own(row,'code')!==own(row,'value'))throw new Error('Eilutėje trūksta suporuoto kodo arba kiekio.');
  return {sourceIndex,mode:native?'native':'legacy',code:native?row.code:'',value:native?row.value:'',hasLegacy:own(row,'title')||own(row,'quantity'),
   legacyTitle:row.title||'',legacyQuantity:row.quantity||''};
 });
 return {field,stored,rows};
}

export function returnCodeAvailability(spec,tree,path,{readOnly=false,conditions=[]}={}){
 try{
  const {field,stored}=returnCodeState(spec,tree,path);
  const goods=conditionalFieldState(conditions,path,JSON.stringify(field.node));
  const local=conditionalFieldState(conditions,path+'/paper_data/additional_return_codes',stored.length?'stored':'');
  return {editable:!readOnly&&!goods.disabled&&!goods.prohibited&&!local.disabled&&!local.prohibited,
   reason:readOnly?'Blanką leidžiama tik peržiūrėti.':[goods.reason,local.reason].filter(Boolean).join(' ')};
 }catch(error){return {editable:false,reason:error.message}}
}

export function assignLegacyReturnCode(row,code,value,catalog){
 if(row.mode!=='legacy'||row.sourceIndex==null)throw new Error('Pasirinkite ankstesnę laisvo įrašo eilutę.');
 const normalized=normalizeReturnCode(code);
 if(!normalized||!returnCodeChoices(catalog).some(item=>item.code===normalized))throw new Error('Aiškiai parinkite kodą iš mdokum žinyno.');
 return {...row,mode:'native',code:normalized,value:normalizeReturnValue(value)};
}

export function applyReturnCodeRows(spec,tree,path,rows,catalog,options={}){
 const state=returnCodeState(spec,tree,path);
 if(options.readOnly)throw new Error('Blanką leidžiama tik peržiūrėti.');
 if(!Array.isArray(rows)||rows.length>1000)throw new Error('Galima iki 1000 papildomų kodų eilučių.');
 const seen=new Set(),codes=new Set(returnCodeChoices(catalog).map(row=>row.code));
 const next=rows.map(row=>{
  if(!row||typeof row!=='object'||Array.isArray(row))throw new Error('Netinkama papildomo kodo eilutė.');
  const index=row.sourceIndex;
  if(index!=null){
   if(!Number.isInteger(index)||index<0||index>=state.stored.length||seen.has(index))throw new Error('Eilutė neatitinka pradinio sąrašo.');
   seen.add(index);
  }
  const before=index==null?null:state.stored[index],original=index==null?null:state.rows[index];
  if(row.mode==='legacy'){
   if(!original||original.mode!=='legacy')throw new Error('Naujas kodas negali būti laisvas aprašymas.');
   if(row.code!==''||row.value!==''||row.legacyTitle!==original.legacyTitle||row.legacyQuantity!==original.legacyQuantity)throw new Error('Ankstesnį įrašą galima keisti tik aiškiai priskyrus žinyno kodą.');
   return structuredClone(before);
  }
  if(row.mode!=='native')throw new Error('Nežinomas kodo eilutės tipas.');
  const code=normalizeReturnCode(row.code),value=normalizeReturnValue(row.value);
  if(code&&(!original||original.mode!=='native'||code!==original.code)&&!codes.has(code))throw new Error('Naują kodą parinkite iš mdokum žinyno.');
  if(original?.mode==='legacy'&&!code)throw new Error('Ankstesnei eilutei būtinas aiškiai parinktas kodas.');
  // Original free title/quantity remain exactly as entered; assigning a code
  // adds explicit native fields and never guesses that the title was a code.
  return {...(before?structuredClone(before):{}),code,value};
 });
 if(JSON.stringify(next)===JSON.stringify(state.stored))return tree;
 const allowed=returnCodeAvailability(spec,tree,path,options);
 if(!allowed.editable)throw new Error(allowed.reason||'Papildomų kodų laukas neaktyvus.');
 const data=state.field.node.paper_data||{version:1,profile:PROFILE};
 return replacePaperNode(spec,tree,path,{...state.field.node,paper_data:{...data,additional_return_codes:next}});
}
