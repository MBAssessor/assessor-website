import test from 'node:test';
import assert from 'node:assert/strict';
import {initializeExMetadata,reconcileExMetadata,rebaseExInvoiceInputs,mifValue,setMifInvoice,exGoods} from '../src/exEditorMetadata.js';
const path=n=>`Declaration/GoodsShipment[1]/GoodsItem[${n}]`;
const row=value=>({tag:'GoodsItem',children:[{tag:'descriptionOfGoods',text:value,children:[]}]});
const tree=rows=>({tag:'Declaration',children:[{tag:'GoodsShipment',children:rows}]});
function fixture(){const old=row('Existing'),before=tree([old]);let metadata=initializeExMetadata(before);metadata=setMifInvoice(metadata,path(1),'00100.2300').metadata;return {old,before,metadata};}

test('explicit imported invoice gets the new goods identity; prior exact value is preserved',()=>{
 const {old,before,metadata}=fixture(),added=row('Imported'),after=tree([old,added]),snapshot=JSON.stringify({before,metadata});
 const next=reconcileExMetadata(before,after,metadata,{invoiceInputs:new WeakMap([[added,'123.45']])});
 assert.equal(mifValue(next,path(2)).text,'123.45');assert.equal(mifValue(next,path(1)).text,'00100.2300');
 assert.equal(next.goods_identity_v1[0].goods_id,metadata.goods_identity_v1[0].goods_id);
 assert.notEqual(next.goods_identity_v1[1].goods_id,metadata.goods_identity_v1[0].goods_id);
 assert.equal(JSON.stringify({before,metadata}),snapshot);
});

test('zero is explicit; absent import amount does not use transient paper value or invent zero',()=>{
 const {old,before,metadata}=fixture(),zero=row('Zero'),missing={...row('Missing'),paper_data:{values:{invoice_amount:'999'}}};
 const next=reconcileExMetadata(before,tree([old,zero,missing]),metadata,{invoiceInputs:new WeakMap([[zero,'0']])});
 assert.equal(mifValue(next,path(2)).status,'known');assert.equal(mifValue(next,path(2)).text,'0');
 assert.equal(mifValue(next,path(3)).status,'unavailable');
});

test('imports cannot replace an existing source or accept null/invalid amount',()=>{
 const {old,before,metadata}=fixture(),added=row('Imported'),after=tree([old,added]),snapshot=JSON.stringify(metadata);
 assert.throws(()=>reconcileExMetadata(before,after,metadata,{invoiceInputs:new WeakMap([[old,'2']])}),/perrašyti/);
 for(const value of [null,'-1','1,23','not a number'])assert.throws(()=>reconcileExMetadata(before,after,metadata,{invoiceInputs:new WeakMap([[added,value]])}));
 assert.throws(()=>reconcileExMetadata(before,after,metadata,{invoiceInputs:{}}));assert.equal(JSON.stringify(metadata),snapshot);
});

test('explicit placeholder replacement gets a fresh identity instead of inheriting prior invoice',()=>{
 const before=tree([row('')]),metadata=initializeExMetadata(before),added=row('Imported'),after=tree([added]);
 const next=reconcileExMetadata(before,after,metadata,{invoiceInputs:new WeakMap([[added,'7.80']])});
 assert.notEqual(next.goods_identity_v1[0].goods_id,metadata.goods_identity_v1[0].goods_id);assert.equal(mifValue(next,path(1)).text,'7.80');
});

test('contract/container node transforms rebase explicit import inputs before reconciliation',()=>{
 const {old,before,metadata}=fixture(),added=row('Imported'),imported=tree([old,added]);
 const transformed=tree([old,{...added,children:[...added.children,{tag:'SupportingDocument',children:[]}]}]);
 const inputs=new WeakMap([[added,'8.90']]),rebased=rebaseExInvoiceInputs(imported,transformed,inputs);
 assert.equal(rebased.has(added),false);assert.equal(rebased.get(exGoods(transformed)[1].node),'8.90');
 const next=reconcileExMetadata(before,transformed,metadata,{invoiceInputs:rebased});assert.equal(mifValue(next,path(2)).text,'8.90');
 assert.throws(()=>rebaseExInvoiceInputs(imported,tree([old]),inputs));
});

test('later edits/reordering keep the imported source without the ephemeral input map',()=>{
 const {old,before,metadata}=fixture(),added=row('Imported'),after=tree([old,added]);
 const saved=reconcileExMetadata(before,after,metadata,{invoiceInputs:new WeakMap([[added,'9.10']])});
 const reordered=tree([added,old]),next=reconcileExMetadata(after,reordered,saved);
 assert.equal(mifValue(next,path(1)).text,'9.10');assert.equal(mifValue(next,path(2)).text,'00100.2300');
 assert(!JSON.stringify(next).includes('invoiceInputs'));
});
