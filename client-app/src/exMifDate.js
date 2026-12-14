import {parseExDate} from './exDates.js';
import {blankMifDate,checkedMifDateSelection} from './exMifDateSelection.js';
export {blankMifDate} from './exMifDateSelection.js';
import {applyMifRates,calculateMif} from './exMif.js';
import {paperField} from './paperBlankModel.js';

const S='Declaration/GoodsShipment[1]';
const normalize=path=>path.replace(/\[1\](?=\/|$)/g,'');
const related=(a,b)=>a===b||a.startsWith(b+'/')||b.startsWith(a+'/');
function strictDate(value){if(typeof value!=='string'||value.length!==10||!parseExDate(value))throw new Error('Įrašykite pilną kurso datą YYYY-MM-DD.');return value}
function outputPaths(ctx){
 const count=(paperField(ctx.spec,ctx.tree,S).node?.children||[]).filter(n=>n.tag==='GoodsItem').length;
 const paths=['Declaration/invoiceCurrency[1]','Declaration/totalAmountInvoiced[1]'];
 for(let i=1;i<=count;i++){
  const path=S+`/GoodsItem[${i}]`;paths.push(path+'/statisticalValue[1]');
  if(ctx.path===path||count===1)paths.push(path+'/grossMass[1]',path+'/netMass[1]');
 }
 return paths;
}
function conditionSignature(ctx){
 const paths=outputPaths(ctx).map(normalize);
 return JSON.stringify([...new Set((ctx.conditions||[]).filter(c=>paths.some(p=>related(p,normalize(c.path)))).map(c=>normalize(c.path)+'|'+c.status))].sort());
}
export function captureMifContext(ctx,path=ctx.path??null){const current={...ctx,path};return {...current,conditionSignature:conditionSignature(current)}}
export function mifContextProblem(opened,current,{view=false}={}){
 if(current.spec?.id!=='ex-ie515-3.10'||current.tree?.tag!=='Declaration')return 'MĮF skirta EX blankui.';
 if(current.readOnly&&(!view||!opened?.readOnly))return 'Blanką leidžiama tik peržiūrėti.';
 if(!opened||opened.spec!==current.spec||opened.tree!==current.tree||['recordId','clientId','userId','readOnly','editorMetadata'].some(k=>opened[k]!==current[k])||(opened.path??null)!==(current.path??null))return 'Pasikeitė deklaracija, prekė arba naudotojo aplinka. Atverkite MĮF iš naujo.';
 if(opened.conditionSignature!==conditionSignature(current))return 'Pasikeitė MĮF laukų pildymo sąlygos. Atverkite MĮF iš naujo.';
 if(current.path&&(!/^Declaration\/GoodsShipment\[1\]\/GoodsItem\[[1-9]\d*\]$/.test(current.path)||!paperField(current.spec,current.tree,current.path).node))return 'Ši prekė nebeprieinama.';
 return '';
}
function assertContext(opened,current,options){const problem=mifContextProblem(opened,current,options);if(problem)throw new Error(problem)}
export function beginMifRateRequest(opened,current,draft,{revision=0,useBlankDate=false,now=new Date()}={}){
 assertContext(opened,current);
 if(current.path&&useBlankDate)throw new Error('Blanko datą taikykite bendroje MĮF dalyje.');
 if(current.path&&draft.distribute)throw new Error('Bendrus kursus taikykite bendroje MĮF dalyje.');
 if(useBlankDate&&current.pendingBlankDate)throw new Error('Užbaikite 50 arba 54 laukelio datos įvedimą arba jį atšaukite.');
 const selection=useBlankDate?blankMifDate(current.tree,now):null;
 const next=structuredClone(draft);if(selection)next.valuation_date=selection.date;
 strictDate(next.valuation_date);
 return {opened,revision,draft:next,selection,useBlankDate};
}
export function finishMifRateRequest(request,current,revision,catalog){
 assertContext(request.opened,current);
 if(request.revision!==revision)throw new Error('Duomenys pasikeitė siunčiant užklausą. Pritaikykite kursus dar kartą.');
 if(request.useBlankDate&&current.pendingBlankDate)throw new Error('Užbaikite blanko datos įvedimą ir pakartokite užklausą.');
 const next=applyMifRates(request.draft,catalog);
 // Independent goods keep their own currencies. Check availability before
 // replacing the dialog draft, without requiring finished masses/amounts yet.
 if(!next.distribute){
  const items=(paperField(current.spec,current.tree,S).node?.children||[]).filter(n=>n.tag==='GoodsItem');
  items.forEach((item,i)=>{
   const rows=current.path===S+`/GoodsItem[${i+1}]`?next.rows:item.paper_data?.mif?.rows||[];
   applyMifRates({...next,rows},catalog);
  });
 }
 const selection=request.selection?{source:request.selection.source,date:request.selection.date}:checkedMifDateSelection(request.draft.valuation_date_selection,next.valuation_date)||{source:'manual',date:next.valuation_date};
 return {...next,valuation_date_selection:selection};
}
function prohibited(ctx,path){
 const target=normalize(path);return (ctx.conditions||[]).find(c=>c.status==='prohibited'&&(target===normalize(c.path)||target.startsWith(normalize(c.path)+'/')));
}
function assertOutputs(ctx,next){
 for(const path of outputPaths(ctx)){
  const before=paperField(ctx.spec,ctx.tree,path),after=paperField(ctx.spec,next,path);
  if(before.value===after.value)continue;
  if(!after.available||after.ambiguous||after.schema?.system)throw new Error('MĮF lauko dabar keisti negalima: '+path);
  const condition=prohibited(ctx,path);if(condition&&after.value)throw new Error(condition.reason||'MĮF rezultato laukas šiai deklaracijai netaikomas: '+path);
 }
 // Local MĮF rows and invoice amounts also belong to the protected parent.
 for(const path of ['Declaration',...(paperField(ctx.spec,ctx.tree,S).node?.children||[]).filter(n=>n.tag==='GoodsItem').map((_,i)=>S+`/GoodsItem[${i+1}]`)]){
  const before=paperField(ctx.spec,ctx.tree,path).node?.paper_data,after=paperField(ctx.spec,next,path).node?.paper_data;
  if(JSON.stringify(before)!==JSON.stringify(after)&&prohibited(ctx,path))throw new Error('Šios deklaracijos arba prekės MĮF keisti negalima.');
 }
}
export function previewMifCalculation(opened,current,draft){
 assertContext(opened,current,{view:true});
 if(draft.valuation_date!=='')strictDate(draft.valuation_date);
 const result=calculateMif(opened.spec,opened.tree,draft,opened.path,opened.editorMetadata);assertOutputs(current,result.tree);return result;
}
export function commitMifCalculation(opened,current,draft){assertContext(opened,current);return previewMifCalculation(opened,current,draft).tree}
