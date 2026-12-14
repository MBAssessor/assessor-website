import {parseExDate,localDateToday} from './exDates.js';

const labels={signature_date:'54 laukelis',principal_date:'50 laukelis',today:'Šiandienos data',manual:'Atskira kurso data'};
function date(value){if(typeof value!=='string'||value.length!==10||!parseExDate(value))throw new Error('Įrašykite pilną kurso datą YYYY-MM-DD.');return value}
export function blankMifDate(tree,now=new Date()){
 const values=tree.paper_data?.values||{};
 for(const [source,label] of [['signature_date','54 laukelio data'],['principal_date','50 laukelio data']]){
  const value=values[source];if(value!==undefined&&value!==null&&value!=='')return {date:date(value),source,label};
 }
 return {date:localDateToday(now),source:'today',label:'Šiandienos data (50 ir 54 laukeliai tušti)'};
}
// A selection records an explicit action, not a promise to follow future dates.
// Legacy records without it stay unknown; equal dates do not prove a source.
export function checkedMifDateSelection(selection,valuationDate){
 if(selection===undefined||selection===null)return undefined;
 if(typeof selection!=='object'||Array.isArray(selection)||typeof selection.source!=='string'||Object.keys(selection).some(k=>!['source','date'].includes(k))||!Object.hasOwn(labels,selection.source)||date(selection.date)!==valuationDate)throw new Error('Kurso datos pasirinkimas neatitinka išsaugotos kurso datos. Pasirinkite datą ir kursus iš naujo.');
 return {source:selection.source,date:selection.date};
}
export function editMifValuationDate(draft,value){
 const {valuation_date_selection,...next}=draft;
 // Even typing the same day is an explicit independent choice. A partial
 // value clears the prior origin but remains an unsaved dialog draft.
 let selection;try{selection={source:'manual',date:date(value)}}catch{}
 return {...next,valuation_date:value,...(selection?{valuation_date_selection:selection}:{})};
}
export function mifDateSelectionStatus(tree,mif=tree.paper_data?.mif,now=new Date()){
 if(!mif||!mif.valuation_date)return {kind:'none',notice:false,origin:''};
 let selected;
 try{selected=checkedMifDateSelection(mif.valuation_date_selection,mif.valuation_date)}catch(e){return {kind:'invalid-selection',notice:true,origin:'',message:e.message}}
 if(!selected)return {kind:'unknown',notice:false,origin:`Kurso data ${mif.valuation_date}; ankstesnis pasirinkimo šaltinis nežinomas.`};
 const origin=`${labels[selected.source]}: ${selected.date}.`;
 if(selected.source==='manual')return {kind:'manual',notice:false,origin,selected};
 let current;
 try{current=blankMifDate(tree,now)}catch(e){return {kind:'invalid-blank',notice:true,origin,selected,message:`Blanko data netaisyklinga. ${e.message} Kurso data ir apskaičiuotos sumos nepakeistos.`}}
 if(current.date!==selected.date)return {kind:'date-changed',notice:true,origin,selected,current,message:`Blankui dabar taikoma ${current.label.toLowerCase()}: ${current.date}. Kurso data liko ${selected.date}; peržiūrėkite kursus ir prekių vertes MĮF lange.`};
 if(current.source!==selected.source)return {kind:'source-changed',notice:true,origin,selected,current,message:`Datos šaltinis pasikeitė: ${labels[selected.source]} → ${labels[current.source]}. Data liko ${selected.date}; kursas ir sumos nepakeisti.`};
 return {kind:'same',notice:false,origin,selected,current};
}
