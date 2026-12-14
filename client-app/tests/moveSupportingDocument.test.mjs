import {test} from 'node:test';
import assert from 'node:assert/strict';
import {moveSupportingDocument} from '../src/moveSupportingDocument.js';
import {documentColumns,documentSummary} from '../src/documentSummary.js';

const leaf=(tag,text)=>({tag,text,children:[]});
const document=(number,reference)=>({tag:'SupportingDocument',text:'',children:[
 leaf('sequenceNumber',number),leaf('type','N380'),leaf('referenceNumber',reference),
 leaf('dateOfValidity','2026-09-30'),leaf('amount','0'),
 {tag:'UnrelatedNestedValue',text:'',children:[leaf('exactText','a\r\nb & Ž')]}]});
const parent=()=>({tag:'GoodsItem',text:'',children:[leaf('goodsItemNumber','1'),
 document('1','Z'),{tag:'PreviousDocument',text:'',children:[leaf('referenceNumber','PREV')]},
 document('2','A'),leaf('descriptionOfGoods','KEEP'),document('3','M'),
 {tag:'TransportDocument',text:'',children:[leaf('referenceNumber','TRANSPORT')]},leaf('netMass','0')]});
const docs=node=>node.children.filter(c=>c.tag==='SupportingDocument');

test('whole rows move including original sequence and nested values, without mutating the source',()=>{
 const initial=parent(),frozen=JSON.stringify(initial),original=docs(initial);
 let moved=moveSupportingDocument(initial,2,-1);moved=moveSupportingDocument(moved,1,-1);
 assert.deepEqual(docs(moved),[original[2],original[0],original[1]]);
 assert.deepEqual(docs(moved).map(d=>d.children[0].text),['3','1','2']);
 assert.strictEqual(docs(moved)[0],original[2]);
 for(const [index,child] of initial.children.entries())if(child.tag!=='SupportingDocument')assert.strictEqual(moved.children[index],child);
 assert.equal(JSON.stringify(initial),frozen);
 assert.notStrictEqual(moved,initial);assert.notStrictEqual(moved.children,initial.children);
});

test('downward restore is exact and never renumbers or drops repeated/unrecognized row children',()=>{
 const initial=parent();docs(initial)[2].children.push(leaf('referenceNumber','SECOND-LEAF'));
 const moved=moveSupportingDocument(moveSupportingDocument(initial,2,-1),1,-1);
 const restored=moveSupportingDocument(moveSupportingDocument(moved,0,1),1,1);
 assert.deepEqual(restored,initial);assert.equal(JSON.stringify(restored),JSON.stringify(initial));
 assert.equal(docs(restored)[2].children.filter(c=>c.tag==='referenceNumber').length,2);
});

test('read-only, both edges, invalid ordinal and invalid direction are unchanged',()=>{
 const source=parent();
 for(const [index,direction,options] of [[1,-1,{readOnly:true}],[0,-1,{}],[2,1,{}],[-1,1,{}],[3,-1,{}],[0.5,1,{}],['2',-1,{}],[1,0,{}],[0,2,{}],[1,NaN,{}]]){
  assert.strictEqual(moveSupportingDocument(source,index,direction,options),source);
 }
 const empty={tag:'GoodsItem',text:'',children:[leaf('descriptionOfGoods','ONLY')]};
 assert.strictEqual(moveSupportingDocument(empty,0,1),empty);
 const single={tag:'GoodsItem',text:'',children:[document('9','ONE')]};
 assert.strictEqual(moveSupportingDocument(single,0,1),single);assert.strictEqual(moveSupportingDocument(single,0,-1),single);
});

test('only one supplied parent collection moves; GS, another item and other document types remain intact',()=>{
 const first=parent(),second=parent(),gs={tag:'GoodsShipment',text:'',children:[document('1','GS'),first,second]};
 const before=JSON.stringify(gs),moved=moveSupportingDocument(first,2,-1);
 assert.equal(JSON.stringify(gs),before);assert.deepEqual(second,parent());
 assert.strictEqual(moved.children[2],first.children[2]);assert.strictEqual(moved.children[6],first.children[6]);
 assert.strictEqual(moveSupportingDocument(gs,0,1),gs);
});

test('filtered summary original index chooses M rather than the first visible row; adjacent hidden A stays whole',()=>{
 const initial=parent(),columns=documentColumns({children:[{tag:'referenceNumber',children:[]}]});
 const summary=documentSummary(docs(initial).map(n=>({n})),columns,'M');
 assert.deepEqual(summary,[{index:2,values:['M']}]);
 const moved=moveSupportingDocument(initial,summary[0].index,-1);
 assert.deepEqual(docs(moved).map(d=>d.children.find(c=>c.tag==='referenceNumber').text),['Z','M','A']);
 assert.deepEqual(documentSummary(docs(moved).map(n=>({n})),columns,'M'),[{index:1,values:['M']}]);
 assert.deepEqual(docs(moved)[2],docs(initial)[1]);
});
