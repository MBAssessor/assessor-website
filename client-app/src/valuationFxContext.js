import {invoiceCurrency,validFxDate} from './exchangeRateApplication.js';

export const FX_CONTEXT_KEY='valuation_fx_context_v1';
const fields=['state','lookup_date','date_basis','currency'];
const object=value=>value!==null&&typeof value==='object'&&!Array.isArray(value);
export function fxSelection(value,currency){
 if(!object(value)||fields.some(k=>!Object.hasOwn(value,k))||Object.keys(value).some(k=>![...fields,'quote'].includes(k)))throw Error('Netinkamas preliminarus kurso kontekstas.');
 if(value.state!=='provisional'||!['expected_goods_presentation','preparation_day'].includes(value.date_basis)||!validFxDate(value.lookup_date))throw Error('Nurodykite preliminarios datos paskirtį ir tikrą datą.');
 if(!currency||value.currency!==currency)throw Error('Pasikeitė sąskaitos valiuta. Pasirinkite kurso kontekstą iš naujo.');
 if(Object.hasOwn(value,'quote')&&!object(value.quote))throw Error('Nežinomas kursas turi būti praleistas, ne null.');
 return Object.fromEntries(fields.map(k=>[k,value[k]]));
}
function quoteSnapshot(value,currency,on){
 if(!object(value)||value.on!==on||!validFxDate(value.valid_from)||!validFxDate(value.valid_to)||value.valid_from>on||value.valid_to<on||value.quote_direction!=='FOREIGN_CURRENCY_UNITS_PER_EUR')throw Error('Kurso data arba kryptis nepatvirtinta.');
 const rate=value.rate;
 if(typeof rate!=='string'||!/^(?:0|[1-9]\d*)(?:\.\d+)?$/.test(rate)||!/[1-9]/.test(rate))throw Error('Netinkama tiksli kurso reikšmė.');
 const source=value.source;
 const identity=currency==='EUR'&&rate==='1'&&source?.rule==='EUR=1 identity'&&source.url===null&&source.sha256===null;
 const official=/^https:\/\/(?:www\.)?lrmuitine\.lt\//.test(source?.url||'')&&/^[a-f0-9]{64}$/.test(source?.sha256||'');
 if(!(identity||official)||typeof value.version!=='string'||!value.version||typeof value.checked_at!=='string'||!Number.isFinite(Date.parse(value.checked_at)))throw Error('Kurso šaltinis nepatvirtintas.');
 return Object.fromEntries(['rate','quote_direction','valid_from','valid_to','version','source','checked_at','on'].map(k=>[k,structuredClone(value[k])]));
}
export function validateFxContext(tree,value){
 const selection=fxSelection(value,invoiceCurrency(tree));
 return {...selection,...(Object.hasOwn(value,'quote')?{quote:quoteSnapshot(value.quote,selection.currency,selection.lookup_date)}:{})};
}
export function retainFxContext(tree,value,{copy=false}={}){
 if(value===undefined)return {};
 const currency=invoiceCurrency(tree);
 if(!currency)return {};
 const selection=fxSelection(value,value?.currency);
 const retained=copy||currency!==selection.currency?{...selection,currency}:validateFxContext(tree,value);
 return {[FX_CONTEXT_KEY]:retained};
}
export function previewFxContext(tree,selection,response){
 const value=fxSelection(selection,invoiceCurrency(tree));
 if(response?.available===true){
  if(response.currency!==value.currency)throw Error('Pasikeitė kurso valiuta.');
  value.quote=quoteSnapshot(response,value.currency,value.lookup_date);
 }
 return value;
}
export function setValuationFxContext(metadata,tree,value){
 const context=validateFxContext(tree,value);
 if(JSON.stringify(metadata?.[FX_CONTEXT_KEY])===JSON.stringify(context))return {metadata,changed:false};
 return {metadata:{...metadata,[FX_CONTEXT_KEY]:context},changed:true};
}
