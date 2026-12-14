import {paperField} from './paperBlankModel.js';

const PROFILE='ex-ie515-3.10',SHIPMENT='Declaration/GoodsShipment[1]';
const object=value=>value!==null&&typeof value==='object'&&!Array.isArray(value);

// Match MIF's lexical input grammar, then compare normalized decimal strings.
// No Number/float conversion, rounding or classifier/date inference is involved.
function normalizedRate(value){
 if(typeof value!=='string')return null;
 const text=value.trim().replace(',','.');
 if(!/^\d{1,16}(?:\.\d{1,12})?$/.test(text))return null;
 const [whole,fraction='']=text.split('.');
 const integer=whole.replace(/^0+(?=\d)/,''),decimal=fraction.replace(/0+$/,'');
 const normalized=integer+(decimal?'.'+decimal:'');
 return normalized==='0'?null:normalized;
}
function validCurrency(value){return typeof value==='string'&&/^[A-Z]{3}$/.test(value)}
function pair(currency,rate,{eurDefault=false}={}){
 const problems=[];
 if(!validCurrency(currency))problems.push(currency===''||currency===undefined||currency===null?'missing-currency':'invalid-currency');
 // This is the existing mifDraft/validate_mif EUR-empty convention, not a
 // fallback for a missing foreign rate or a malformed rate such as whitespace.
 const defaulted=eurDefault&&currency==='EUR'&&(rate===''||rate===undefined);
 const normalized=normalizedRate(defaulted?'1':rate);
 if(!normalized)problems.push(rate===''||rate===undefined||rate===null?'missing-rate':'invalid-rate');
 else if(currency==='EUR'&&normalized!=='1')problems.push('invalid-rate');
 return {currency:typeof currency==='string'?currency:'',rate:typeof rate==='string'?rate:'',
  normalizedRate:normalized,rateOrigin:defaulted?'eur-default':'field',problems};
}
function scalar(node,tag){
 const matches=(Array.isArray(node?.children)?node.children:[]).filter(n=>n?.tag===tag);
 return matches.length===1&&typeof matches[0].text==='string'?matches[0].text:'';
}
function provenance(item){
 const paper=item.paper_data;
 if(paper===undefined||paper===null)return {reason:'missing-source'};
 if(!object(paper)||(paper.profile!==undefined&&paper.profile!==PROFILE)||(paper.version!==undefined&&paper.version!==1))return {reason:'invalid-source'};
 const mif=paper.mif;
 if(mif===undefined||mif===null)return {reason:'missing-source'};
 if(!object(mif))return {reason:'invalid-source'};
 const source=mif.calculated_from;
 if(source===undefined||source===null)return {reason:'missing-source'};
 if(!object(source))return {reason:'invalid-source'};
 const previous=pair(source.currency,source.rate);
 if(previous.problems.length)return {reason:'invalid-source'};
 return {previous:{currency:previous.currency,rate:previous.rate,normalizedRate:previous.normalizedRate}};
}

/**
 * Read-only provenance comparison for invoice currency and local MIF conversion quote (not XML contract exchangeRate).
 * It does not assess quotes, dates, expenses, masses, the numerical result, or
 * customs validity. `same` means only these two inputs agree for every goods
 * item; unknown sources produce `partial`/`untracked` instead. Consumers should
 * display `affected` exactly, never infer a single old rate for mixed sources.
 * `index` is zero-based; `path` addresses the canonical one-based goods node.
 */
export function mifCalculationStatus(spec,tree){
 const unavailable={kind:'unavailable',notice:false,complete:false,current:null,trackedCount:0,affected:[],unknown:[]};
 if(spec?.id!==PROFILE||tree?.tag!=='Declaration'||!Array.isArray(tree.children))return unavailable;
 let currency,rate,shipment;
 try{
  currency=paperField(spec,tree,'Declaration/invoiceCurrency[1]');
  rate={available:true,ambiguous:false,node:{children:[],text:tree.paper_data?.mif?.invoice_quote?.rate||(currency.node?.text==='EUR'?'1':'')}};
  shipment=paperField(spec,tree,SHIPMENT);
 }catch{return unavailable}
 if([currency,rate,shipment].some(field=>!field.available||field.ambiguous)||!shipment.node||!Array.isArray(shipment.node.children))return unavailable;
 const items=shipment.node.children.filter(node=>node?.tag==='GoodsItem');
 const current=pair(currency.node?.text,rate.node?.text,{eurDefault:true});
 // A malformed existing scalar must not become an implicit empty EUR rate.
 if([currency,rate].some(field=>field.node&&(typeof field.node.text!=='string'||!Array.isArray(field.node.children)||field.node.children.length))){
  current.problems.push('invalid-structure');
 }
 const tracked=[],unknown=[];
 items.forEach((item,index)=>{
  const identity={index,number:scalar(item,'goodsItemNumber')||String(index+1),path:SHIPMENT+`/GoodsItem[${index+1}]`};
  const source=provenance(item);
  if(source.previous)tracked.push({...identity,previous:source.previous});
  else unknown.push({...identity,reason:source.reason});
 });
 const status={current,trackedCount:tracked.length,affected:[],unknown,complete:false};
 if(!tracked.length)return {...status,kind:'untracked',notice:false};
 if(current.problems.length)return {...status,kind:'incomplete',notice:true};
 const affected=tracked.flatMap(item=>{
  const changes=[];
  if(item.previous.currency!==current.currency)changes.push('currency');
  if(item.previous.normalizedRate!==current.normalizedRate)changes.push('rate');
  return changes.length?[{...item,changes}]:[];
 });
 return {...status,affected,complete:unknown.length===0,
  kind:affected.length?'changed':unknown.length?'partial':'same',notice:affected.length>0};
}
