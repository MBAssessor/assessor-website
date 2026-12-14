import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {changeDocumentCategory,treeAt,undoDocumentTransfer,transferTargets} from '../src/transferDocument.js';

const leaf=(tag,text)=>({tag,text,children:[]});
const group=(tag,...children)=>({tag,text:'',children});
const scalar=(tag,min=0,max=1)=>({tag,min,max,children:[]});
const documentSchema=(tag,fields,max=99,min=0)=>({tag,min,max,children:fields.map(field=>scalar(field))});
const sourceFields=['sequenceNumber','referenceNumber','type','dateOfValidity','documentLineItemNumber'];
const targetFields=['sequenceNumber','referenceNumber','type'];
const schema={tag:'Declaration',children:[{tag:'GoodsShipment',children:[{tag:'GoodsItem',children:[scalar('goodsItemNumber'),scalar('countryOfOrigin'),documentSchema('SupportingDocument',sourceFields),documentSchema('AdditionalReference',targetFields),scalar('descriptionOfGoods')]}]}]};
const path='Declaration/GoodsShipment[1]/GoodsItem[1]';
const otherPath='Declaration/GoodsShipment[1]/GoodsItem[2]';
const document=(tag,reference,sequence='7',extras=[])=>group(tag,leaf('type','N380'),...extras,leaf('referenceNumber',reference),leaf('sequenceNumber',sequence));
const refs=(tree,itemPath,tag)=>treeAt(tree,itemPath).children.filter(c=>c.tag===tag).map(c=>c.children.find(field=>field.tag==='referenceNumber')?.text);
function fixture(){return group('Declaration',group('GoodsShipment',group('GoodsItem',leaf('goodsItemNumber','1'),document('AdditionalReference','EARLY','2'),document('SupportingDocument','FIRST','5'),leaf('descriptionOfGoods','KEEP'),document('SupportingDocument','MOVE','007'),document('AdditionalReference','LATE','9')),group('GoodsItem',leaf('goodsItemNumber','2'),document('SupportingDocument','OTHER','3'))));}
const select=(sourceIndex=1,destinationIndex=1)=>({sourcePath:path,tag:'SupportingDocument',sourceIndex,destinationIndex});

test('same-item category change inserts at explicit ordinal, keeps leaf text and leaves input untouched',()=>{
 const tree=fixture(),before=JSON.stringify(tree);
 const result=changeDocumentCategory(tree,schema,select());
 assert.equal(result.ok,true,result.error);
 assert.equal(JSON.stringify(tree),before);
 assert.deepEqual(refs(result.tree,path,'SupportingDocument'),['FIRST']);
 assert.deepEqual(refs(result.tree,path,'AdditionalReference'),['EARLY','MOVE','LATE']);
 assert.deepEqual(refs(result.tree,otherPath,'SupportingDocument'),['OTHER']);
 const moved=treeAt(result.tree,path).children.filter(c=>c.tag==='AdditionalReference')[1];
 assert.deepEqual(moved.children.map(c=>[c.tag,c.text]),[['sequenceNumber','007'],['referenceNumber','MOVE'],['type','N380']]);
 assert.deepEqual(transferTargets(result.tree,path,'AdditionalReference'),[]);
 const undone=undoDocumentTransfer(result.tree,schema,result.undo);
 assert.equal(undone.ok,true);
 assert.equal(JSON.stringify(undone.tree),before);
});

test('undo restores exact source placement while preserving later unrelated edits',()=>{
 const tree=fixture(),result=changeDocumentCategory(tree,schema,select());assert.equal(result.ok,true,result.error);
 const edited=structuredClone(result.tree);
 treeAt(edited,path).children.find(c=>c.tag==='descriptionOfGoods').text='LATER EDIT';
 treeAt(edited,otherPath).children.push(leaf('descriptionOfGoods','SECOND EDIT'));
 const undone=undoDocumentTransfer(edited,schema,result.undo);
 assert.equal(undone.ok,true,undone.error);
 assert.deepEqual(treeAt(undone.tree,path).children.map(c=>c.tag),treeAt(tree,path).children.map(c=>c.tag));
 assert.deepEqual(refs(undone.tree,path,'SupportingDocument'),['FIRST','MOVE']);
 assert.deepEqual(refs(undone.tree,path,'AdditionalReference'),['EARLY','LATE']);
 assert.equal(treeAt(undone.tree,path).children.find(c=>c.tag==='descriptionOfGoods').text,'LATER EDIT');
 assert.equal(treeAt(undone.tree,otherPath).children.at(-1).text,'SECOND EDIT');
});

test('undo keeps an unrelated insertion before the former slot and survives removal of its preceding sibling',()=>{
 const result=changeDocumentCategory(fixture(),schema,select());assert.equal(result.ok,true,result.error);
 const inserted=structuredClone(result.tree);
 treeAt(inserted,path).children.unshift(leaf('countryOfOrigin','LT'));
 const insertedUndo=undoDocumentTransfer(inserted,schema,result.undo);
 assert.equal(insertedUndo.ok,true,insertedUndo.error);
 assert.deepEqual(treeAt(insertedUndo.tree,path).children.map(c=>c.tag),['countryOfOrigin','goodsItemNumber','AdditionalReference','SupportingDocument','descriptionOfGoods','SupportingDocument','AdditionalReference']);
 const removed=structuredClone(result.tree);
 treeAt(removed,path).children=treeAt(removed,path).children.filter(c=>c.tag!=='descriptionOfGoods');
 const removedUndo=undoDocumentTransfer(removed,schema,result.undo);
 assert.equal(removedUndo.ok,true,removedUndo.error);
 assert.deepEqual(treeAt(removedUndo.tree,path).children.map(c=>c.tag),['goodsItemNumber','AdditionalReference','SupportingDocument','SupportingDocument','AdditionalReference']);
});

test('undo refuses ambiguous placement after both former neighbors disappear',()=>{
 const tree=group('Declaration',group('GoodsShipment',group('GoodsItem',leaf('goodsItemNumber','1'),leaf('descriptionOfGoods','OLD'),document('SupportingDocument','MOVE'),leaf('countryOfOrigin','LT'))));
 const result=changeDocumentCategory(tree,schema,select(0,0));assert.equal(result.ok,true,result.error);
 const edited=structuredClone(result.tree);
 treeAt(edited,path).children=treeAt(edited,path).children.filter(c=>!['descriptionOfGoods','countryOfOrigin'].includes(c.tag));
 const undo=undoDocumentTransfer(edited,schema,result.undo);
 assert.equal(undo.ok,false);
 assert.strictEqual(undo.tree,edited);
});

test('undo refuses edits to either involved collection atomically',()=>{
 const result=changeDocumentCategory(fixture(),schema,select());assert.equal(result.ok,true,result.error);
 for(const tag of ['SupportingDocument','AdditionalReference']){
  const edited=structuredClone(result.tree);treeAt(edited,path).children.push(document(tag,'LATER'));
  const undo=undoDocumentTransfer(edited,schema,result.undo);
  assert.equal(undo.ok,false);
  assert.strictEqual(undo.tree,edited);
 }
});

test('unsupported source children, even empty ones, and nested values block without data loss',()=>{
 for(const child of [leaf('dateOfValidity',''),leaf('documentLineItemNumber',''),leaf('unknown',''),group('type',leaf('nested','x'))]){
  const tree=fixture();treeAt(tree,path).children.filter(c=>c.tag==='SupportingDocument')[1].children.push(child);
  const before=JSON.stringify(tree),result=changeDocumentCategory(tree,schema,select());
  assert.equal(result.ok,false);
  assert.strictEqual(result.tree,tree);
  assert.equal(JSON.stringify(tree),before);
 }
});

test('cardinality, capacity and source minimum fail before mutation',()=>{
 const cases=[
  (tree,profile)=>{treeAt(tree,path).children.filter(c=>c.tag==='SupportingDocument')[1].children.push(leaf('type','duplicate'));},
  (tree,profile)=>{profile.children[0].children[0].children.find(c=>c.tag==='AdditionalReference').max=2;},
  (tree,profile)=>{profile.children[0].children[0].children.find(c=>c.tag==='SupportingDocument').min=2;},
  (tree,profile)=>{profile.children[0].children[0].children.find(c=>c.tag==='SupportingDocument').max=1;},
  (tree,profile)=>{profile.children[0].children[0].children.find(c=>c.tag==='AdditionalReference').children.find(c=>c.tag==='type').min=2;},
 ];
 for(const arrange of cases){const tree=fixture(),profile=structuredClone(schema);arrange(tree,profile);const before=JSON.stringify(tree);const result=changeDocumentCategory(tree,profile,select());assert.equal(result.ok,false);assert.strictEqual(result.tree,tree);assert.equal(JSON.stringify(tree),before);}
});

test('only the approved direction, exact item path, explicit ordinals and editable mode are accepted',()=>{
 const tree=fixture();
 for(const [options,flags] of [
  [{...select(),tag:'AdditionalReference'},{}],
  [{...select(),sourcePath:'Declaration/GoodsShipment[1]'},{}],
  [{...select(),sourcePath:otherPath},{}],
  [{...select(),sourcePath:'Declaration/GoodsShipment[1]/GoodsItem[01]'},{}],
  [{...select(),sourceIndex:-1},{}],
  [{...select(),sourceIndex:0.5},{}],
  [{...select(),destinationIndex:-1},{}],
  [{...select(),destinationIndex:3},{}],
  [select(),{readOnly:true}],
 ]){const result=changeDocumentCategory(tree,schema,options,flags);assert.equal(result.ok,false);assert.strictEqual(result.tree,tree);}
});

test('the current EX IE515 profile accepts the shared leaves and rejects its additional source fields',()=>{
 const profile=JSON.parse(readFileSync(new URL('../../backend/app/customs/forms/ex-ie515-3.10.json',import.meta.url),'utf8')).tree;
 const tree=group('Declaration',group('GoodsShipment',group('GoodsItem',leaf('goodsItemNumber','1'),document('SupportingDocument','EX-REF'))));
 const success=changeDocumentCategory(tree,profile,select(0,0));
 assert.equal(success.ok,true,success.error);
 assert.deepEqual(refs(success.tree,path,'AdditionalReference'),['EX-REF']);
 const extra=structuredClone(tree);
 treeAt(extra,path).children.find(c=>c.tag==='SupportingDocument').children.push(leaf('issuingAuthorityName',''));
 const rejected=changeDocumentCategory(extra,profile,select(0,0));
 assert.equal(rejected.ok,false);
 assert.strictEqual(rejected.tree,extra);
});
