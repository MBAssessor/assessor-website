import {assertMifRowsReviewed,mifRowReviewed} from './exMifReview.js';
import {mifInputTree} from './exMifBridge.js';
import {checkedMifDateSelection} from './exMifDateSelection.js';
import {taxValueChanged} from './exTaxes.js';
import {paperField,replacePaperNode,setPaperValue} from './paperBlankModel.js';
import {EX_PROFILE,paperValue,withPaperValue} from './exPaperData.js';
import {exPaperTotals} from './exPaperTotals.js';

// Verified against installed Avilda MIFCalculator/MIFRowsList and classif.db:mif.
// EX uses 01EK (gross mass, addition) and 02EK (value, deduction), not IM codes.
export const MIF_CODES=[{code:'01EK',name:'Vidinis frachtas',description:'Transporto ir draudimo išlaidos iki eksporto valstybės narės (LR) sienos, jeigu neįtrauktos į prekių vertę',basis:'gross',sign:1n},
 {code:'02EK',name:'',description:'Atimamos išlaidos',basis:'invoice',sign:-1n}];
const S='Declaration/GoodsShipment[1]',SCALE=10n**12n;
function decimal(raw,label,places=12){
 const v=String(raw??'').trim().replace(',','.');
 if(!new RegExp(`^\\d{1,16}(?:\\.\\d{1,${places}})?$`).test(v))throw new Error(`${label}: įrašykite neneigiamą skaičių (iki ${places} skaitmenų po kablelio).`);
 const [w,f='']=v.split('.');return BigInt(w)*SCALE+BigInt(f.padEnd(12,'0'));
}
function quotient(n,d){if(d<=0n)throw new Error('Dalinimo kriterijus turi būti didesnis už nulį.');const sign=n<0n?-1n:1n,a=n<0n?-n:n;return sign*(a/d+(a%d*2n>=d?1n:0n))}
function round(n,places){const unit=10n**BigInt(12-places);return quotient(n,unit)*unit}
function format(n,places=2){const negative=n<0n;n=negative?-n:n;return (negative?'-':'')+String(n/SCALE)+(places?'.'+String(n%SCALE).padStart(12,'0').slice(0,places):'')}
function scalar(node,tag){return node?.children?.find(n=>n.tag===tag)?.text||''}
function goods(spec,tree){return (paperField(spec,tree,S).node?.children||[]).filter(n=>n.tag==='GoodsItem')}
function meta(node){return node?.paper_data?.mif}
function requireEx(spec){if(spec.id!==EX_PROFILE)throw new Error('MĮF skirta EX blankui.')}
// Recalculation changes scalar text, not the provenance or other metadata of
// an existing field. Reuse an unchanged leaf instead of replacing it.
function setMifValue(spec,tree,path,text){
 const field=paperField(spec,tree,path);
 if(!field.available||field.ambiguous||field.schema.children.length)throw new Error('Not an editable scalar');
 if(field.value===text)return tree;
 return field.node?replacePaperNode(spec,tree,path,{...field.node,text}):setPaperValue(spec,tree,path,text);
}
function rowsOf(node){const saved=meta(node)?.rows||[];return MIF_CODES.map(({code})=>({...{code,amount:'',currency:'EUR',rate:'1'},...saved.find(r=>r.code===code)}))}
function moneyText(n){return format(round(n,2))}
function positiveRate(currency,rate){
 if(!/^[A-Z]{3}$/.test(currency))throw new Error('Pasirinkite valiutą (3 raidės).');
 const n=decimal(rate,'Valiutos kursas');
 if(n===0n||currency==='EUR'&&n!==SCALE)throw new Error('EUR kursas turi būti 1; kitos valiutos kursas turi būti didesnis už nulį.');
 return n;
}
function amountMain(amount,currency,rate){return quotient(decimal(amount,'Suma',2)*SCALE,positiveRate(currency,rate)*10n**10n)*10n**10n}
export function mifRowEuro(row){return moneyText(rowAmount(row))}
function rowAmount(row){return row.allocated_eur!==undefined?decimal(row.allocated_eur,'Paskirstyta EUR suma',2):amountMain(row.amount,row.currency,row.rate)}
function validQuote(currency,rate,date,quote){
 positiveRate(currency,rate);if(currency==='EUR')return;
 if(!/^\d{4}-\d{2}-\d{2}$/.test(date)||!Number.isFinite(new Date(date+'T00:00:00Z').getTime())||new Date(date+'T00:00:00Z').toISOString().slice(0,10)!==date)throw new Error('Pasirinkite MĮF valiutos kurso datą.');
 if(!quote||quote.source!=='92LT'||quote.currency!==currency||quote.date!==date||quote.valid_from>date||quote.valid_to<date||!quote.valid_from||!quote.valid_to||decimal(quote.rate,'92LT kursas')!==decimal(rate,'Kursas'))throw new Error('Pasirinktai valiutai ir datai pritaikykite 92LT kursus.');
}
function validatedRows(rows){
 if(!Array.isArray(rows)||rows.length!==2||new Set(rows.map(r=>r.code)).size!==2||rows.some(r=>!MIF_CODES.some(c=>c.code===r.code)))throw new Error('EX MIF turi tureti po viena 01EK ir 02EK eilute.');
 return MIF_CODES.map(({code})=>{const row=rows.find(r=>r.code===code);rowAmount(row);return {...row,code,amount:moneyText(decimal(row.amount,'Išlaidų suma',2)),rate:format(positiveRate(row.currency,row.rate),12).replace(/\.?0+$/,'')}});
}
export function applyMifRates(draft,catalog){
 if(catalog.date!==draft.valuation_date)throw new Error('Kursų data pasikeitė. Pasirinkite kursus iš naujo.');
 const quote=currency=>{const q=catalog.items.find(r=>r.currency===currency);if(!q)throw new Error(currency+': šiai datai 92LT kurso nėra.');return q};
 const invoice=quote(draft.currency);
 return {...draft,rate_catalog:catalog,rate:invoice.rate,invoice_quote:invoice,rows:draft.rows.map(r=>{const q=quote(r.currency);return {...r,rate:q.rate,quote:q}})};
}
function withMif(node,mif){return {...node,paper_data:{...(node.paper_data||{version:1,profile:EX_PROFILE}),mif}}}
export function mifDraft(spec,tree,path=null,editorMetadata=null){
 let inputError='';try{tree=mifInputTree(spec,tree,editorMetadata,path)}catch(e){inputError=e.message}
 requireEx(spec);const node=path?paperField(spec,tree,path).node:tree;
 if(!node||path&&node.tag!=='GoodsItem')throw new Error('Pasirinkite prekės įrašą.');
 const totals=exPaperTotals(spec,tree),saved=meta(node);
 const result={gross:path?scalar(node,'grossMass'):saved?.gross??totals.gross.value??'',net:path?scalar(node,'netMass'):saved?.net??totals.net.value??'',
  invoice:path?paperValue(node,'invoice_amount'):paperField(spec,tree,'Declaration/totalAmountInvoiced[1]').value,
  currency:paperField(spec,tree,'Declaration/invoiceCurrency[1]').value,
  rate:meta(tree)?.invoice_quote?.rate||(paperField(spec,tree,'Declaration/invoiceCurrency[1]').value==='EUR'?'1':''),
  valuation_date:meta(tree)?.valuation_date||'',invoice_quote:meta(tree)?.invoice_quote,
  ...(meta(tree)?.valuation_date_selection?{valuation_date_selection:structuredClone(meta(tree).valuation_date_selection)}:{}),
  distribute:meta(tree)?.distribute??true,rows:rowsOf(node)};
 if(!path&&(!result.distribute||!saved&&goods(spec,tree).some(g=>meta(g))))result.rows=sumGoodsMif(spec,tree);
 return inputError?{...result,input_error:inputError}:result;
}
export function sumGoodsMif(spec,tree){
 return MIF_CODES.map(({code})=>{
  const rows=goods(spec,tree).map(g=>rowsOf(g).find(r=>r.code===code));
  if(!rows.length||rows.some(r=>!mifRowReviewed(r)))return {code,amount:'',currency:'EUR',rate:'1'};
  const amount=moneyText(rows.reduce((n,r)=>n+rowAmount(r),0n));
  return {code,amount,currency:'EUR',rate:'1',review_state:Number(amount)===0?'confirmed_zero':'known',review_basis:'Patvirtintų prekių išlaidų suma'};
 });
}
export function mifSummary(draft){
 const rows=validatedRows(assertMifRowsReviewed(draft.rows));
 const invoice=decimal(draft.invoice,'Fakturine verte',2),invoiceEur=amountMain(draft.invoice,draft.currency,draft.rate),expenses=rows.reduce((n,r)=>n+rowAmount(r)*MIF_CODES.find(c=>c.code===r.code).sign,0n);
 const statistical=invoiceEur+expenses;if(statistical<0n)throw new Error('Atimamos išlaidos viršija faktūrinę vertę ir pridedamas išlaidas.');
 return {invoice:format(invoice),invoice_eur:moneyText(invoiceEur),expenses:moneyText(expenses),statistical:format(round(statistical,2))};
}
// Ratio is rounded to 10 decimal places first, amount to 2 (AwayFromZero).
// Avilda StoreReminder assigns the remainder only for value-based rows.
export function distributeMifAmount(amount,weights,total,basis){
 const a=decimal(amount,'Išlaidų suma',2),den=decimal(total,'Dalinimo kriterijus');
 const ws=weights.map((w,i)=>decimal(w,`Prekė ${i+1} · dalinimo kriterijus`));
 if(!ws.length)throw new Error('Deklaracijoje nėra prekių.');
 if(!['gross','invoice'].includes(basis))throw new Error('Netinkamas dalinimo kriterijus.');
 if(a===0n)return ws.map(()=>'0.00');
 if(den===0n)throw new Error('Dalinimo kriterijus turi būti didesnis už nulį.');
 const out=ws.map(w=>quotient(quotient(w*10n**10n,den)*a,10n**10n*10n**10n)*10n**10n);
 if(basis==='invoice')out[out.length-1]+=a-out.reduce((n,v)=>n+v,0n);
 if(out.some(v=>v<0n))throw new Error('Dalinimo kriterijai nesuderinti: paskutinei prekei tektų neigiama išlaidų suma. Patikslinkite sumas.');
 return out.map(v=>format(v));
}
// Avilda distributes in EUR (2 places), converts each allocation to the row
// currency (CoreModule sets Money precision to 2 places), then puts the value-row remainder in that currency.
function allocationPairs(row,weights,total,basis){
 const a=rowAmount(row),den=decimal(total,'Dalinimo kriterijus');
 const ws=weights.map(w=>decimal(w,'Prekės dalinimo kriterijus'));
 if(!ws.length||a&&den===0n)throw new Error('Dalinimo kriterijus turi buti didesnis uz nuli.');
 const rate=positiveRate(row.currency,row.rate),unit=10n**10n;
 const eur=ws.map(w=>a===0n?0n:quotient(quotient(w*10n**10n,den)*a,10n**10n*unit)*unit);
 const out=eur.map(v=>quotient(v*rate,SCALE*10n**10n)*10n**10n);
 const remainder=decimal(row.amount,'Išlaidos',2)-out.reduce((n,v)=>n+v,0n);
 if(basis==='invoice'&&remainder!==0n){out[out.length-1]+=remainder;if(out[out.length-1]>=0n)eur[eur.length-1]=amountMain(format(out[out.length-1]),row.currency,row.rate)}
 if(out.some(v=>v<0n))throw new Error('Dalinimo kriterijai nesuderinti: paskutinei prekei tektų neigiama suma.');
 return out.map((v,i)=>({amount:format(v),allocated_eur:format(eur[i])}));
}
export function distributeMifRow(row,weights,total,basis){return allocationPairs(row,weights,total,basis).map(r=>r.amount)}
function calculateIndividualMif(spec,original,draft,path,editorMetadata){
 requireEx(spec);checkedMifDateSelection(draft.valuation_date_selection,draft.valuation_date);
 if(meta(original)?.distribute!==false)throw Error('Paskirstymo režimą pasirinkite bendroje MĮF dalyje.');
 const tree=mifInputTree(spec,original,editorMetadata,path),items=goods(spec,tree),index=items.findIndex((g,i)=>path===`${S}/GoodsItem[${i+1}]`);
 if(index<0)throw Error('Prekė neberasta.');
 const head=mifDraft(spec,tree);
 if(draft.currency!==head.currency||draft.rate!==head.rate||draft.valuation_date!==head.valuation_date)throw Error('Valiutą ir kurso datą keiskite bendroje MĮF dalyje.');
 validQuote(draft.currency,draft.rate,draft.valuation_date,draft.invoice_quote);
 const rows=validatedRows(assertMifRowsReviewed(draft.rows)).map(({allocated_eur,...r})=>r);
 rows.forEach(r=>validQuote(r.currency,r.rate,draft.valuation_date,r.quote));
 const gross=decimal(draft.gross,'Bruto masė',6),net=decimal(draft.net,'Neto masė',6);
 if(gross>0n&&net>gross)throw Error('Neto masė negali viršyti bruto masės.');
 const value=mifSummary({...draft,rows});let next=original;
 next=setMifValue(spec,next,path+'/grossMass[1]',format(gross,6));next=setMifValue(spec,next,path+'/netMass[1]',format(net,6));
 let node=withPaperValue(paperField(spec,next,path).node,'invoice_amount',value.invoice);
 const data={...(node.paper_data||{})};
 if(node.children.some(c=>c.tag==='DutiesAndTaxes')&&!data.tax_review)data.tax_review={statistical_value:scalar(node,'statisticalValue')};
 if(data.statistical_value_source?.state==='active')data.statistical_value_source={...data.statistical_value_source,state:'superseded_by_mif'};
 node=withMif({...node,paper_data:data},{rows,calculated_from:{gross:format(gross,6),invoice:value.invoice,currency:draft.currency,rate:draft.rate,valuation_date:draft.valuation_date||''}});
 next=replacePaperNode(spec,next,path,node);next=setMifValue(spec,next,path+'/statisticalValue[1]',value.statistical);
 const results=items.map((g,i)=>i===index?{index:i,number:scalar(g,'goodsItemNumber')||String(i+1),gross:format(gross,6),invoice:value.invoice,...value,rows,changed:true}:{index:i,number:scalar(g,'goodsItemNumber')||String(i+1),statistical:scalar(g,'statisticalValue'),rows:rowsOf(g),changed:false});
 const warnings=node.children.some(c=>c.tag==='DutiesAndTaxes')&&taxValueChanged(scalar(items[index],'statisticalValue'),value.statistical)?['Pasikeitė šios prekės 46 vertė; peržiūrėkite jos 47 laukelio mokesčių pagrindus ir sumas.']:[];
 return {tree:next,results,summary:results[index],warnings,scope:'selected_goods'};
}
export function calculateMif(spec,tree,draft,path=null,editorMetadata=null){
 if(path&&!draft.distribute)return calculateIndividualMif(spec,tree,draft,path,editorMetadata);
 const original=tree;
 if(path){
  const node=paperField(spec,tree,path).node;
  if(!node||!meta(tree))throw Error('Pirmiausia išsaugokite bendrą MĮF paskirstymą.');
  const invoice=editorMetadata?mifInputTree(spec,tree,editorMetadata,path):tree;
  if(decimal(draft.gross,'Bruto masė',6)!==decimal(scalar(node,'grossMass'),'Bruto masė',6)||decimal(draft.invoice,'42 suma',2)!==decimal(paperValue(paperField(spec,invoice,path).node,'invoice_amount'),'42 suma',2))throw Error('Pakeista suma arba bruto masė paveiktų bendrą išlaidų paskirstymą. Keiskite ir perskaičiuokite bendroje MĮF dalyje; kitos prekės nepakeistos.');
 }
 tree=mifInputTree(spec,tree,editorMetadata);
 if(!path&&editorMetadata?.goods_identity_v1&&draft.invoice===scalar(tree,'totalAmountInvoiced')){
  const sum=goods(spec,tree).reduce((n,g)=>n+decimal(paperValue(g,'invoice_amount'),'42 laukelio vertė',2),0n);
  if(sum!==decimal(draft.invoice,'22 laukelio vertė',2))throw Error('42 laukelių suma nesutampa su 22 laukeliu. Sutikrinkite INV ir pasirinkite sumavimą iš prekių; esamos sumos neperrašytos.');
 }
 const selection=checkedMifDateSelection(draft.valuation_date_selection,draft.valuation_date);
 requireEx(spec);const items=goods(spec,tree);if(!items.length)throw new Error('Deklaracijoje nėra prekių.');
 validQuote(draft.currency,draft.rate,draft.valuation_date,draft.invoice_quote);
 const rows=validatedRows(assertMifRowsReviewed(draft.rows)),gross=decimal(draft.gross,'Bruto masė',6),net=decimal(draft.net,'Neto masė',6);
 // R907LT compares masses only when gross is positive; shared packaging may
 // carry its entire gross mass on another goods item (R908LT).
 if(gross>0n&&net>gross)throw new Error('Neto masė negali viršyti bruto masės.');
 rows.forEach(r=>validQuote(r.currency,r.rate,draft.valuation_date,r.quote));
 const summary=mifSummary({...draft,rows:path&&draft.distribute?rows.map(({allocated_eur,...r})=>({...r,amount:'0.00',review_state:'confirmed_zero'})):rows});
 const currentIndex=path?items.findIndex((g,i)=>path===`${S}/GoodsItem[${i+1}]`):-1;
 if(path&&currentIndex<0)throw new Error('Prekė neberasta. Atverkite MĮF iš naujo.');
 if(path&&draft.distribute!==(meta(tree)?.distribute??true))throw new Error('Prekės MĮF negalima pakeisti bendro paskirstymo režimo.');
 if(path){const head=mifDraft(spec,tree);if(draft.currency!==head.currency||draft.rate!==head.rate||draft.valuation_date!==head.valuation_date)throw new Error('Valiutą ir kurso datą keiskite bendroje MĮF dalyje.')}
 let next=tree;
 if(path){
  next=setMifValue(spec,next,path+'/grossMass[1]',format(gross,6));next=setMifValue(spec,next,path+'/netMass[1]',format(net,6));
  next=replacePaperNode(spec,next,path,withPaperValue(paperField(spec,next,path).node,'invoice_amount',summary.invoice));
 }else{
  next=setMifValue(spec,next,'Declaration/totalAmountInvoiced[1]',summary.invoice);
  next=setMifValue(spec,next,'Declaration/invoiceCurrency[1]',draft.currency);
  // R726LT: XML exchangeRate is a contract-fixed rate, not MIF daily conversion. Preserve it.
  next=withMif(next,{distribute:draft.distribute,gross:format(gross,6),net:format(net,6),rows,valuation_date:draft.valuation_date||'',...(draft.invoice_quote?{invoice_quote:draft.invoice_quote}:{}),...(selection?{valuation_date_selection:selection}:{})});
  if(items.length===1){
   const p=`${S}/GoodsItem[1]`;
   next=setMifValue(spec,next,p+'/grossMass[1]',format(gross,6));next=setMifValue(spec,next,p+'/netMass[1]',format(net,6));
   next=replacePaperNode(spec,next,p,withPaperValue(paperField(spec,next,p).node,'invoice_amount',summary.invoice));
  }
 }
 const updated=goods(spec,next),header=path?mifDraft(spec,next):draft;
 if(path&&draft.distribute&&!meta(next)){
  // A first calculation from a goods window still uses common allocation
  // settings. Persist those exact settings so reopening and server validation
  // do not mistake the allocated goods rows for manually entered expenses.
  next=withMif(next,{distribute:true,gross:format(decimal(header.gross,'Bruto masė',6),6),
   net:format(decimal(header.net,'Neto masė',6),6),rows:validatedRows(header.rows),
   valuation_date:header.valuation_date||'',...(header.invoice_quote?{invoice_quote:header.invoice_quote}:{}),...(header.valuation_date_selection?{valuation_date_selection:checkedMifDateSelection(header.valuation_date_selection,header.valuation_date)}:{})});
 }
 let calculated;
 if(draft.distribute){
  const source=path?validatedRows(header.rows):rows;
  const allocations=source.map(r=>{const def=MIF_CODES.find(c=>c.code===r.code);validQuote(r.currency,r.rate,draft.valuation_date,r.quote);return allocationPairs(r,updated.map(g=>def.basis==='gross'?scalar(g,'grossMass'):moneyText(amountMain(paperValue(g,'invoice_amount'),draft.currency,draft.rate))),def.basis==='gross'?header.gross:moneyText(amountMain(header.invoice,draft.currency,draft.rate)),def.basis)});
  calculated=updated.map((g,i)=>source.map((r,j)=>({...r,...allocations[j][i],review_state:Number(allocations[j][i].amount)===0?'confirmed_zero':'known'})));
 }else calculated=updated.map((g,i)=>{const current=(path&&i===currentIndex?rows:validatedRows(rowsOf(g))).map(({allocated_eur,...r})=>r);return draft.rate_catalog?applyMifRates({...draft,rows:current},draft.rate_catalog).rows:current});
 const results=updated.map((g,i)=>{
  const r=calculated[i],invoice=paperValue(g,'invoice_amount');
  assertMifRowsReviewed(r);r.forEach(row=>validQuote(row.currency,row.rate,draft.valuation_date,row.quote));
  const value=mifSummary({...draft,invoice,rows:r});
  const itemPath=`${S}/GoodsItem[${i+1}]`;
  if(g.children.some(n=>n.tag==='DutiesAndTaxes')&&!g.paper_data?.tax_review){
   const current=paperField(spec,next,itemPath).node;
   next=replacePaperNode(spec,next,itemPath,{...current,paper_data:{...(current.paper_data||{version:1,profile:EX_PROFILE}),tax_review:{statistical_value:scalar(g,'statisticalValue')}}});
  }
  const imported=paperField(spec,next,itemPath).node.paper_data?.statistical_value_source;
  if(imported?.state==='active'){
   const current=paperField(spec,next,itemPath).node;
   next=replacePaperNode(spec,next,itemPath,{...current,paper_data:{...current.paper_data,statistical_value_source:{...imported,state:'superseded_by_mif'}}});
  }
  next=setMifValue(spec,next,itemPath+'/statisticalValue[1]',value.statistical);
  next=replacePaperNode(spec,next,itemPath,withMif(paperField(spec,next,itemPath).node,{rows:r,calculated_from:{gross:scalar(g,'grossMass'),invoice,currency:draft.currency,rate:draft.rate,valuation_date:draft.valuation_date||''}}));
  return {index:i,number:scalar(g,'goodsItemNumber')||String(i+1),gross:scalar(g,'grossMass'),invoice,...value,rows:r};
 });
 if(!draft.distribute)next=withMif(next,{...(meta(next)||{}),distribute:false,gross:path?meta(next)?.gross||'':format(gross,6),net:path?meta(next)?.net||'':format(net,6),rows:sumGoodsMif(spec,next)});
 const warnings=[];
 results.forEach((r,i)=>{if(items[i].children.some(n=>n.tag==='DutiesAndTaxes')&&taxValueChanged(scalar(items[i],'statisticalValue'),r.statistical))warnings.push(`Prekė ${r.number}: 46 laukelio vertė pasikeitė. Peržiūrėkite 47 laukelio mokesčių pagrindus ir sumas.`)});
 if(draft.distribute){
  const headerRows=path?validatedRows(header.rows):rows;
  headerRows.forEach(r=>{const sum=results.reduce((s,g)=>s+rowAmount(g.rows.find(x=>x.code===r.code)),0n),difference=rowAmount(r)-sum;
   const foreignDifference=decimal(r.amount,'Išlaidos',2)-results.reduce((s,g)=>s+decimal(g.rows.find(x=>x.code===r.code).amount,'Išlaidos',2),0n);
   if(difference!==0n||foreignDifference!==0n)warnings.push(`${r.code}: tarp bendros sumos ir prekėms priskirtos sumos lieka ${moneyText(difference)} EUR (${moneyText(foreignDifference)} ${r.currency}). ${r.code==='01EK'?'Avilda bruto mase dalijamo likučio paskutinei prekei neprideda.':'Valiutos apvalinimo skirtumas; 02EK likutis priskirtas išlaidų valiuta.'}`);
  });
 }
 if(path){
  for(let i=0;i<items.length;i++)if(i!==currentIndex){next=replacePaperNode(spec,next,`${S}/GoodsItem[${i+1}]`,goods(spec,original)[i]);results[i]={...results[i],statistical:scalar(goods(spec,original)[i],'statisticalValue'),rows:rowsOf(goods(spec,original)[i]),changed:false}}
  next={...next,...(original.paper_data?{paper_data:original.paper_data}:{})};
  results[currentIndex].changed=true;
 }
 return {tree:next,results,warnings:path?warnings.filter(w=>w.startsWith(`Prekė ${results[currentIndex].number}:`)):warnings,summary:path?results[currentIndex]:draft.distribute?summary:mifSummary({...draft,rows:sumGoodsMif(spec,next)}),scope:path?'selected_goods':'all_goods'};
}
