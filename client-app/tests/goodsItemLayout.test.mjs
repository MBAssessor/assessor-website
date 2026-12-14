import {test} from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {goodsItemLayout} from '../src/goodsItemLayout.js';
const spec=JSON.parse(fs.readFileSync(new URL('../../backend/app/customs/forms/im-ie415-3.10.json',import.meta.url),'utf8'));
const goods=spec.tree.children.find(c=>c.tag==='GoodsShipment').children.find(c=>c.tag==='GoodsItem');
test('IM goods blocks partition fields exactly once without changing schema or rules',()=>{
 const before=JSON.stringify(goods),blocks=goodsItemLayout(spec,goods),tags=blocks.flatMap(b=>b.tags);
 assert.equal(new Set(tags).size,tags.length);
 const rest=goods.children.filter(c=>!tags.includes(c.tag)).map(c=>c.tag);
 assert.deepEqual([...tags,...rest].sort(),goods.children.map(c=>c.tag).sort());
 assert.equal(JSON.stringify(goods),before);
 assert(blocks.find(b=>b.area==='origin').tags.includes('Procedure'));
 assert(blocks.find(b=>b.area==='documents').tags.includes('SupportingDocument'));
});
test('unverified profiles and other levels retain the normal renderer',()=>{
 assert.deepEqual(goodsItemLayout({...spec,id:'ex-ie515-unknown'},goods),[]);
 assert.deepEqual(goodsItemLayout({...spec,mode:'message'},goods),[]);
 assert.deepEqual(goodsItemLayout(spec,spec.tree),[]);
});

const ex=JSON.parse(fs.readFileSync(new URL('../../backend/app/customs/forms/ex-ie515-3.10.json',import.meta.url),'utf8'));
const exGoods=ex.tree.children.find(c=>c.tag==='GoodsShipment').children.find(c=>c.tag==='GoodsItem');
test('EX layout preserves every schema field once and introduces no IM-only values',()=>{
 const before=JSON.stringify(exGoods),blocks=goodsItemLayout(ex,exGoods),tags=blocks.flatMap(b=>b.tags);
 assert.equal(blocks.length,7);
 assert.equal(new Set(tags).size,tags.length);
 const rest=exGoods.children.filter(c=>!tags.includes(c.tag)).map(c=>c.tag);
 assert.deepEqual([...tags,...rest].sort(),exGoods.children.map(c=>c.tag).sort());
 assert.deepEqual(blocks.find(b=>b.area==='value').tags,['statisticalValue']);
 assert(blocks.find(b=>b.area==='origin').tags.includes('AdditionalProcedure'));
 assert.equal(JSON.stringify(exGoods),before);
});
