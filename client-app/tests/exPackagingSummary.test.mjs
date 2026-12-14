import test from 'node:test';import assert from 'node:assert/strict';import fs from 'node:fs';
import {exPackagingSummary} from '../src/exPackaging.js';
import {ex44DocumentDate,applyEx44SourceDates} from '../src/ex44Documents.js';
const spec=JSON.parse(fs.readFileSync(new URL('../../backend/app/customs/forms/ex-ie515-3.10.json',import.meta.url)));
const leaf=(tag,text)=>({tag,text,children:[]});
const path='Declaration/GoodsShipment[1]/GoodsItem[1]';
const packages=counts=>({tag:'Declaration',text:'',children:[{tag:'GoodsShipment',text:'',children:[{tag:'GoodsItem',text:'',children:counts.map((count,i)=>({tag:'Packaging',text:'',children:[leaf('sequenceNumber',String(i+1)),leaf('typeOfPackages','PX'),leaf('numberOfPackages',count),leaf('shippingMarks',String(8010047+i))]}))}]}]});
test('32 distinct pallet marks remain unchanged while summary sums actual counts',()=>{
 const tree=packages(Array(32).fill('1')),before=structuredClone(tree),value=exPackagingSummary(spec,tree,path);
 assert.equal(value.count,'32');assert.equal(value.type,'PX');assert.equal(value.multiple,true);assert.deepEqual(tree,before);
 assert.equal(new Set(tree.children[0].children[0].children.map(n=>n.children[3].text)).size,32);
});
test('count sums values rather than row count and never invents incomplete counts',()=>{
 assert.equal(exPackagingSummary(spec,packages(['5','7']),path).count,'12');
 assert.equal(exPackagingSummary(spec,packages(['1','']),path).count,null);
 assert.equal(exPackagingSummary(spec,packages(['1']),path).multiple,false);
});
const receipt={value:'2026-10-29',role:'issue',reference_number:'INV1',type:'N380',source:{document_id:6,page:2}};
const document=()=>({tag:'SupportingDocument',text:'',children:[leaf('sequenceNumber','1'),leaf('type','N380'),leaf('referenceNumber','INV1'),leaf('dateOfValidity','')]});
test('source date display is distinct from canonical validity date and rejects changed identity',()=>{
 const node=document();node.paper_data={document_reference_date:receipt};assert.equal(ex44DocumentDate(node).label,'Išdavimo');
 node.children[2].text='OTHER';assert.equal(ex44DocumentDate(node),null);
 node.children[2].text='INV1';node.paper_data.document_reference_date={...receipt,value:'2026-02-30'};assert.equal(ex44DocumentDate(node),null);
});
test('date projection preserves existing XML and conflicts rather than overwrites',()=>{
 const tree=packages(['1']);tree.children[0].children.push(document());const old=structuredClone(tree);
 const item={path:'Declaration/GoodsShipment[1]/SupportingDocument[1]',value:receipt};
 const next=applyEx44SourceDates(spec,tree,[item]);assert.deepEqual(tree,old);
 assert.deepEqual(next.children[0].children[1].children,tree.children[0].children[1].children);
 assert.equal(ex44DocumentDate(next.children[0].children[1]).value,'2026-10-29');
 assert.throws(()=>applyEx44SourceDates(spec,next,[{...item,value:{...receipt,value:'2026-10-28'}}]));
 assert.throws(()=>applyEx44SourceDates(spec,tree,[{...item,value:{...receipt,reference_number:'OTHER'}}]));
});
