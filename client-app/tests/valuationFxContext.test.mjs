import test from 'node:test';import assert from 'node:assert/strict';
import {fxSelection,previewFxContext,setValuationFxContext} from '../src/valuationFxContext.js';
import {initializeExMetadata,reconcileExMetadata,copyExDraft,setMifInvoice} from '../src/exEditorMetadata.js';
const leaf=(tag,text='')=>({tag,text,children:[]});
const make=()=>({tag:'Declaration',children:[leaf('invoiceCurrency','AFN'),leaf('exchangeRate','1.23456'),{tag:'GoodsShipment',children:[{tag:'GoodsItem',children:[leaf('statisticalValue','68.55')]}]}]});
let serial=0;const uuid=()=>`00000000-0000-4000-8000-${String(++serial).padStart(12,'0')}`;
const selection=(day='2026-10-01')=>({state:'provisional',lookup_date:day,date_basis:'expected_goods_presentation',currency:'AFN'});
const response=(on='2026-10-01')=>({available:true,currency:'AFN',on,rate:'75.5051912',quote_direction:'FOREIGN_CURRENCY_UNITS_PER_EUR',valid_from:'2026-10-01',valid_to:'2026-10-31',version:'synthetic-source-v1',source:{url:'https://lrmuitine.lt/synthetic-test',sha256:'a'.repeat(64)},checked_at:'2026-10-16T10:00:00Z'});
test('1: absent legacy/import context does not invent a date or zero',()=>{const tree=make();tree.children.push(leaf('dateOfAcceptance','2026-10-01'));assert(!Object.hasOwn(initializeExMetadata(tree,{},uuid),'valuation_fx_context_v1'))});
test('2: null, invalid date, accepted state and mismatched currency reject',()=>{
 for(const value of [null,{...selection(),quote:null},{...selection(),lookup_date:'2026-02-30'},{...selection(),state:'accepted'},{...selection(),currency:'EUR'}])assert.throws(()=>fxSelection(value,'AFN'));
});
test('3: changing date rejects an old interval; restore original exact context',()=>{
 const tree=make(),value=previewFxContext(tree,selection(),response());
 assert.throws(()=>previewFxContext(tree,selection('2026-09-30'),response()));
 const restored=previewFxContext(tree,selection(),response());assert.deepEqual(restored,value);
});
test('4/6: preparation day and unavailable quote remain provisional date only',()=>{
 const tree=make(),value=previewFxContext(tree,{...selection(),date_basis:'preparation_day'},{available:false,rate:'999'});
 assert.equal(value.state,'provisional');assert.equal(value.date_basis,'preparation_day');assert(!Object.hasOwn(value,'quote'));
});
test('5/9: exact preview, no XML facet rounding, no DE1409/statistical/raw mutation',()=>{
 const tree=make(),before=structuredClone(tree);let metadata=initializeExMetadata(tree,{},uuid);
 metadata=setMifInvoice(metadata,'Declaration/GoodsShipment[1]/GoodsItem[1]','00100.2300').metadata;
 const old=structuredClone(metadata),quote=response();quote.rate='1234567890123.1234567';
 const value=previewFxContext(tree,selection(),quote),result=setValuationFxContext(metadata,tree,value);
 assert.equal(result.metadata.valuation_fx_context_v1.quote.rate,quote.rate);
 assert.deepEqual(result.metadata.mif_item_invoice_v1,old.mif_item_invoice_v1);assert.deepEqual(metadata,old);assert.deepEqual(tree,before);
});
test('7: currency change drops quote, keeps date/raw; missing currency drops active context',()=>{
 const tree=make(),metadata=initializeExMetadata(tree,{valuation_fx_context_v1:previewFxContext(tree,selection(),response())},uuid);
 const changed={...tree,children:tree.children.map(n=>n.tag==='invoiceCurrency'?{...n,text:'EUR'}:n)};
 const after=reconcileExMetadata(tree,changed,metadata,{uuid});assert.equal(after.valuation_fx_context_v1.currency,'EUR');assert(!Object.hasOwn(after.valuation_fx_context_v1,'quote'));
 const missing={...changed,children:changed.children.filter(n=>n.tag!=='invoiceCurrency')};assert(!Object.hasOwn(reconcileExMetadata(changed,missing,after,{uuid}),'valuation_fx_context_v1'));
 assert.deepEqual(initializeExMetadata(tree,metadata,uuid).valuation_fx_context_v1,metadata.valuation_fx_context_v1);
});
test('8: copy drops inherited quote, preserves provisional selection; original/reopen exact',()=>{
 const tree=make(),metadata=initializeExMetadata(tree,{valuation_fx_context_v1:previewFxContext(tree,selection(),response())},uuid),before=structuredClone(metadata);
 const copied=copyExDraft(tree,metadata,uuid);assert.deepEqual(copied.metadata.valuation_fx_context_v1,selection());
 assert.deepEqual(metadata,before);assert.deepEqual(initializeExMetadata(tree,metadata,uuid).valuation_fx_context_v1,before.valuation_fx_context_v1);
});
test('9: malformed provenance/zero/negative/ambiguous invoice fail before metadata write',()=>{
 const tree=make(),metadata=initializeExMetadata(tree,{},uuid);
 for(const quote of [{...response(),rate:'0'},{...response(),rate:'-1'},{...response(),source:{url:'https://evil.invalid',sha256:'a'.repeat(64)}},{...response(),on:'2026-09-30'}])assert.throws(()=>previewFxContext(tree,selection(),quote));
 const ambiguous={...tree,children:[...tree.children,leaf('invoiceCurrency','EUR')]};assert.throws(()=>previewFxContext(ambiguous,selection(),response()));
 assert(!Object.hasOwn(metadata,'valuation_fx_context_v1'));
});
