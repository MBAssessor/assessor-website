import test from 'node:test';import assert from 'node:assert/strict';
import {copyExDraft,exGoods,initializeExMetadata,mifValue,reconcileExMetadata,setMifInvoice,validateInvoiceText} from '../src/exEditorMetadata.js';
import {copyGoodsItem} from '../src/copyGoodsItem.js';
const leaf=(tag,text='')=>({tag,text,children:[]}),item=name=>({tag:'GoodsItem',text:'',children:[leaf('descriptionOfGoods',name),leaf('goodsItemNumber','1'),leaf('statisticalValue','90.12')]}),make=()=>({tag:'Declaration',text:'',children:[leaf('invoiceCurrency','SGD'),leaf('exchangeRate','1.4587'),{tag:'GoodsShipment',text:'',children:[item('A'),item('B')]}]});
const path=n=>`Declaration/GoodsShipment[1]/GoodsItem[${n}]`;let serial=0;const uuid=()=>`00000000-0000-4000-8000-${String(++serial).padStart(12,'0')}`;
function known(tree){let metadata=initializeExMetadata(tree,{},uuid);metadata=setMifInvoice(metadata,path(1),'00100.2300').metadata;return setMifInvoice(metadata,path(2),null).metadata}
test('known empty, exact zero and missing source remain distinct, no rounding',()=>{
 const tree=make(),metadata=initializeExMetadata(tree,{},uuid);assert.equal(mifValue(metadata,path(1)).status,'unavailable');
 const empty=setMifInvoice(metadata,path(1),null).metadata;assert.equal(mifValue(empty,path(1)).status,'known-empty');assert.equal(mifValue(empty,path(1)).display,'0');assert.equal(empty.mif_item_invoice_v1[0].invoice_amount_text,null);
 const zero=setMifInvoice(empty,path(1),'0').metadata;assert.equal(mifValue(zero,path(1)).status,'known');assert.equal(mifValue(zero,path(1)).text,'0');assert.equal(setMifInvoice(zero,path(1),'0').changed,false);
 const exact=setMifInvoice(zero,path(1),'001.2300000000000000000000000001').metadata;assert.equal(mifValue(exact,path(1)).text,'001.2300000000000000000000000001');assert.deepEqual(tree,make());
});
test('invalid invoice input and duplicate/foreign identity bindings reject before mutation',()=>{
 for(const value of ['','-1','1,2','1e2',' 1','1 ','1\n','1'.repeat(201),undefined,0])assert.throws(()=>validateInvoiceText(value));
 assert.equal(validateInvoiceText('1'.repeat(200)),'1'.repeat(200));const tree=make(),m=known(tree),before=structuredClone(m);
 assert.throws(()=>initializeExMetadata(tree,{...m,goods_identity_v1:[m.goods_identity_v1[0],m.goods_identity_v1[0]]},uuid));assert.throws(()=>initializeExMetadata(tree,{...m,mif_item_invoice_v1:[{goods_id:uuid(),invoice_amount_text:'1'}]},uuid));assert.deepEqual(m,before);
});
test('normal goods edits preserve correct UUID and invoice, not another item',()=>{
 const before=make(),m=known(before),rows=exGoods(before),changed={...rows[0].node,children:rows[0].node.children.map(n=>n.tag==='descriptionOfGoods'?{...n,text:'Edited A'}:n)},after={...before,children:before.children.map(n=>n.tag==='GoodsShipment'?{...n,children:[changed,rows[1].node]}:n)};
 const result=reconcileExMetadata(before,after,m,{uuid});assert.deepEqual(result.goods_identity_v1,m.goods_identity_v1);assert.equal(mifValue(result,path(1)).text,'00100.2300');assert.equal(mifValue(result,path(2)).status,'known-empty');assert.equal(rows[0].node.children[0].text,'A');
});
test('copy selected goods inherits only that known source with a new UUID',()=>{
 const before=make(),m=known(before),rows=exGoods(before),schema={children:[{tag:'descriptionOfGoods'},{tag:'goodsItemNumber'},{tag:'statisticalValue'}]},copy=copyGoodsItem(rows[0].node,rows.map(g=>g.node),schema),copies=new WeakMap([[copy,rows[0].node]]),after={...before,children:before.children.map(n=>n.tag==='GoodsShipment'?{...n,children:[...n.children,copy]}:n)};
 const result=reconcileExMetadata(before,after,m,{copies,uuid});assert.equal(mifValue(result,path(3)).text,'00100.2300');assert.notEqual(result.goods_identity_v1[2].goods_id,m.goods_identity_v1[0].goods_id);assert.deepEqual(result.goods_identity_v1.slice(0,2),m.goods_identity_v1);assert.equal(exGoods(before).length,2);
});
test('a new empty goods row has no invented invoice source',()=>{
 const before=make(),m=known(before),after={...before,children:before.children.map(n=>n.tag==='GoodsShipment'?{...n,children:[...n.children,item('New')]}:n)},result=reconcileExMetadata(before,after,m,{uuid});assert.equal(mifValue(result,path(3)).status,'unavailable');assert.equal(result.mif_item_invoice_v1.length,2);
});
test('deletion moves surviving UUID to new path and removes deleted invoice',()=>{
 const before=make(),m=known(before),survivor=exGoods(before)[1].node,after={...before,children:before.children.map(n=>n.tag==='GoodsShipment'?{...n,children:[survivor]}:n)},result=reconcileExMetadata(before,after,m,{uuid});assert.equal(result.goods_identity_v1[0].goods_id,m.goods_identity_v1[1].goods_id);assert.equal(mifValue(result,path(1)).status,'known-empty');assert.equal(result.mif_item_invoice_v1.length,1);
});
test('reorder keeps value and UUID linked to actual immutable goods nodes',()=>{
 const before=make(),m=known(before),after={...before,children:before.children.map(n=>n.tag==='GoodsShipment'?{...n,children:[...n.children].reverse()}:n)},result=reconcileExMetadata(before,after,m,{uuid});assert.equal(result.goods_identity_v1[0].goods_id,m.goods_identity_v1[1].goods_id);assert.equal(mifValue(result,path(2)).text,'00100.2300');
});
test('new document copy strips system fields, regenerates all UUIDs and is independent',()=>{
 const tree=make();tree.children.unshift(leaf('lrn','ORIGINAL'),leaf('mrn','MRN'));const m=known(tree),snapshot=structuredClone({tree,m}),copy=copyExDraft(tree,m,uuid);assert(!copy.tree.children.some(n=>['lrn','mrn'].includes(n.tag)));assert(copy.metadata.goods_identity_v1.every(i=>!m.goods_identity_v1.some(o=>o.goods_id===i.goods_id)));assert.equal(mifValue(copy.metadata,path(1)).text,'00100.2300');assert.equal(mifValue(copy.metadata,path(2)).status,'known-empty');copy.tree.children[0].text='EUR';assert.deepEqual({tree,m},snapshot);assert(!JSON.stringify(copy.tree).includes('mif_item_invoice'));
});
