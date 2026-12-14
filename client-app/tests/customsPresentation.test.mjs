import {test} from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {presentationSpec,displayFields,goodsTags,traditionalBox,fieldNavigation} from '../src/customsPresentation.js';
const folder=new URL('../../backend/app/customs/forms/',import.meta.url);
test('every catalog field survives presentation exactly once; rules and schema order stay intact',()=>{
 for(const file of fs.readdirSync(folder).filter(f=>f.endsWith('.json')&&f!=='index.json')){
  const original=JSON.parse(fs.readFileSync(new URL(file,folder),'utf8'));
  const before=JSON.stringify(original),view=presentationSpec(original);
  function check(a,b){
   assert.deepEqual({...a,label:null,children:null},{...b,label:null,children:null});
   assert.deepEqual(a.children.map(c=>c.tag),b.children.map(c=>c.tag));
   const displayed=displayFields(b,view);
   assert.deepEqual(displayed.map(c=>c.tag).sort(),b.children.map(c=>c.tag).sort());
   a.children.forEach((c,i)=>check(c,b.children[i]));
  }
  check(original.tree,view.tree);assert.equal(JSON.stringify(original),before);
 }
});
test('IM valuation, TR guarantees and LS deadlines have their own visible groups',()=>{
 for(const [file,tag,title] of [['im-ie415-3.10','Guarantee','Procedūros, leidimai ir garantijos'],['tr-cc015c-4.00','Guarantee','Procedūros, leidimai ir garantijos'],['lsd-iets15-3.10','temporaryStorageTimeLimit','Datos ir terminai']]){
  const spec=presentationSpec(JSON.parse(fs.readFileSync(new URL(file+'.json',folder),'utf8')));
  let section;for(const f of displayFields(spec.tree,spec)){section=f.sectionTitle||section;if(f.tag===tag)assert.equal(section,title);}
 }
 assert.deepEqual(goodsTags,['GoodsItem','ConsignmentItem','HouseConsignmentItem']);
});

test('BD references stay inside known profiles and correct structural levels',()=>{
 const ex={id:'ex-ie515-3.10',mode:'new_declaration',record_type:'EX'};
 assert.equal(traditionalBox(ex,{tag:'CommodityCode'},'Declaration/GoodsShipment[1]/GoodsItem[2]'),'33');
 assert.equal(traditionalBox(ex,{tag:'CommodityCode'},'Declaration'),null);
 assert.equal(traditionalBox(ex,{tag:'preference'},'Declaration/GoodsShipment[1]/GoodsItem[1]'),null);
 assert.equal(traditionalBox({...ex,id:'im-ie415-3.10',record_type:'IM'},{tag:'preference'},'Declaration/GoodsShipment[1]/GoodsItem[1]'),'36');
 assert.equal(traditionalBox({...ex,id:'unknown'},{tag:'Declarant'},'Declaration'),null);
 assert.equal(traditionalBox({...ex,mode:'message'},{tag:'Declarant'},'Declaration'),null);
 assert.equal(traditionalBox({...ex,id:'tr-cc015c-4.00',record_type:'TR'},{tag:'Guarantee'},'Declaration'),'52');
 assert.equal(traditionalBox({...ex,id:'lsd-iets15-3.10',record_type:'LSD'},{tag:'Declarant'},'Declaration'),null);
});

test('field search targets repeated items precisely without changing data',()=>{
 const leaf={tag:'descriptionOfGoods',label:'Aprašymas',de:'18 05',children:[]};
 const group={tag:'GoodsItem',label:'Prekė',max:999,children:[leaf]};
 const spec={id:'ex-ie515-3.10',mode:'new_declaration',tree:{children:[group,{tag:'lrn',system:true,children:[]}]}};
 const tree={children:[{tag:'GoodsItem',children:[]},{tag:'GoodsItem',children:[]}]};
 const before=JSON.stringify(tree),entries=fieldNavigation(spec,tree);
 assert.deepEqual(entries.map(e=>e.path),['Declaration/GoodsItem','Declaration/GoodsItem[1]/descriptionOfGoods[1]','Declaration/GoodsItem[2]/descriptionOfGoods[1]']);
 assert.equal(entries[2].context,'Prekė #2');
 assert.equal(entries[2].box,'31');
 assert.equal(fieldNavigation(spec,{children:[]}).length,1);
 assert.equal(fieldNavigation(spec,tree,true).at(-1).path,'Declaration/lrn[1]');
 assert.equal(JSON.stringify(tree),before);
});
