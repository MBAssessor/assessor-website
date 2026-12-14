import {test} from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {importHeaderLayout,replaceHeaderParent} from '../src/importHeaderLayout.js';
const spec=JSON.parse(fs.readFileSync(new URL('../../backend/app/customs/forms/im-ie415-3.10.json',import.meta.url),'utf8'));
const node=s=>({tag:s.tag,text:'',children:s.children.flatMap(c=>c.system?[]:Array.from({length:c.children.length?c.min:1},()=>node(c)))});
test('header and remainder partition the schema without duplicate fields',()=>{
 const tree=node(spec.tree),before=JSON.stringify(tree),blocks=importHeaderLayout(spec,tree);
 const paths=blocks.flatMap(b=>b.tags.map(t=>b.path+'/'+t));
 assert.equal(new Set(paths).size,paths.length);
 assert(paths.includes('Declaration/GoodsShipment[1]/Exporter'));
 for(const b of blocks){
  assert(b.tags.every(t=>b.schema.children.some(s=>s.tag===t)));
  const remaining=b.schema.children.filter(s=>!b.tags.includes(s.tag));
  assert.equal(remaining.length+b.tags.length,b.schema.children.length);
 }
 assert.equal(JSON.stringify(tree),before);
});
test('header editing and JSON save/resume retain other fields and repeated goods',()=>{
 const tree=node(spec.tree),blocks=importHeaderLayout(spec,tree),b=blocks.find(b=>b.area==='exporter');
 const goods=b.node.children.find(n=>n.tag==='GoodsItem');
 goods.children.push({tag:'testRetained',text:'retain',children:[]});
 b.node.children.push(structuredClone(goods));
 const original=JSON.stringify(tree);
 const edited={...b.node,children:[...b.node.children,{tag:'Exporter',text:'',children:[{tag:'name',text:'Test exporter',children:[]}]}]};
 const result=JSON.parse(JSON.stringify(replaceHeaderParent(tree,b,edited)));
 assert.equal(JSON.stringify(tree),original);
 assert.deepEqual(result.children.filter((_,i)=>i!==b.index),tree.children.filter((_,i)=>i!==b.index));
 assert.deepEqual(result.children[b.index].children.filter(n=>n.tag==='GoodsItem'),b.node.children.filter(n=>n.tag==='GoodsItem'));
 const resumed=importHeaderLayout(spec,result).find(b=>b.area==='exporter');
 assert.equal(resumed.node.children.find(n=>n.tag==='Exporter').children[0].text,'Test exporter');
});
test('other profiles and missing shipment use existing editor without inference',()=>{
 assert.deepEqual(importHeaderLayout({...spec,id:'ex-ie515-3.10'},node(spec.tree)),[]);
 assert.deepEqual(importHeaderLayout({...spec,mode:'message'},node(spec.tree)),[]);
 assert(!importHeaderLayout(spec,{...node(spec.tree),children:[]}).some(b=>b.area==='exporter'));
});
