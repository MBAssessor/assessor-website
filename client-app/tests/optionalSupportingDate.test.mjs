import {test} from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {editOptionalSupportingDate} from '../src/optionalSupportingDate.js';
const spec=JSON.parse(fs.readFileSync(new URL('../../backend/app/customs/forms/ex-ie515-3.10.json',import.meta.url),'utf8'));
const gs=spec.tree.children.find(n=>n.tag==='GoodsShipment');
const gi=gs.children.find(n=>n.tag==='GoodsItem');
const leaf=(tag,text)=>({tag,text,children:[]});
for(const [level,parent,path] of [
 ['GS',gs,'Declaration/GoodsShipment[1]/SupportingDocument[2]'],
 ['GI',gi,'Declaration/GoodsShipment[1]/GoodsItem[2]/SupportingDocument[2]']
]){
 const schema=parent.children.find(n=>n.tag==='SupportingDocument');
 const date=schema.children.find(n=>n.tag==='dateOfValidity');
 const values={sequenceNumber:'2',referenceNumber:'SYN-DATE-TWO',type:'N325',issuingAuthorityName:'SYNTHETIC AUTHORITY',documentLineItemNumber:'7',dateOfValidity:'2026-09-30'};
 const node={tag:'SupportingDocument',text:'',children:schema.children.filter(s=>s.tag in values).map(s=>leaf(s.tag,values[s.tag]))};
 test(level+' present→absent→restored removes only date, preserves all siblings and schema order',()=>{
  assert.equal(date.min,0);const before=structuredClone(node);
  const cleared=editOptionalSupportingDate(spec,schema,node,path,'');
  assert.deepEqual(cleared.children,node.children.filter(n=>n.tag!=='dateOfValidity'));
  assert(!cleared.children.some(n=>n.tag==='dateOfValidity'));
  assert.deepEqual(editOptionalSupportingDate(spec,schema,cleared,path,'2026-09-30'),before);
  assert.deepEqual(node,before);
 });
 test(level+' absent→entered→absent is exact even with following populated fields',()=>{
  const before={...node,children:node.children.filter(n=>n.tag!=='dateOfValidity')};
  const entered=editOptionalSupportingDate(spec,schema,before,path,'2026-10-01');
  assert.deepEqual(entered.children.map(n=>n.tag),node.children.map(n=>n.tag));
  assert.deepEqual(editOptionalSupportingDate(spec,schema,entered,path,''),before);
  assert.equal(editOptionalSupportingDate(spec,schema,before,path,''),before);
 });
 test(level+' existing date replacement is immutable and leaves other values untouched',()=>{
  const changed=editOptionalSupportingDate(spec,schema,node,path,'2026-10-02');
  assert.deepEqual(changed.children,node.children.map(n=>n.tag==='dateOfValidity'?{...n,text:'2026-10-02'}:n));
  assert.equal(node.children.find(n=>n.tag==='dateOfValidity').text,'2026-09-30');
 });
 test(level+' required date, non-date and non-export/message fields are outside this policy',()=>{
  for(const modified of [{...spec,id:'im-ie415-3.10'},{...spec,mode:'message'}])assert.equal(editOptionalSupportingDate(modified,schema,node,path,''),null);
  for(const modified of [{...schema,children:schema.children.map(s=>s.tag==='dateOfValidity'?{...s,min:1}:s)},
   {...schema,children:schema.children.map(s=>s.tag==='dateOfValidity'?{...s,facets:{base:'string'}}:s)},
   {...schema,tag:'PreviousDocument'},
   {...schema,children:schema.children.filter(s=>s.tag!=='dateOfValidity')}])assert.equal(editOptionalSupportingDate(spec,modified,node,path,''),null);
  assert.equal(editOptionalSupportingDate(spec,schema,node,'Declaration/OtherDocument[1]',''),null);
  assert.equal(editOptionalSupportingDate(spec,schema,node,path.replace('SupportingDocument','TransportDocument'),''),null);
 });
}
test('other optional and mandatory scalar parent schemas remain outside date policy',()=>{
 assert.equal(editOptionalSupportingDate(spec,spec.tree,{tag:'Declaration',text:'',children:[leaf('invoiceCurrency','EUR')]},'Declaration',''),null);
 assert.equal(editOptionalSupportingDate(spec,gi,{tag:'GoodsItem',text:'',children:[leaf('netMass','1.000')]},'Declaration/GoodsShipment[1]/GoodsItem[1]',''),null);
});
