import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {transferDocument,transferTargets,undoDocumentTransfer,treeAt} from '../src/transferDocument.js';

const schema=JSON.parse(readFileSync(new URL('../../backend/app/customs/forms/ex-ie515-3.10.json',import.meta.url),'utf8')).tree;
const leaf=(tag,text)=>({tag,text,children:[]});
const group=(tag,...children)=>({tag,text:'',children});
const gs='Declaration/GoodsShipment[1]',gi1=gs+'/GoodsItem[1]',gi2=gs+'/GoodsItem[2]';
const info=(code,sequence='2',text='SYNTHETIC TEXT')=>group('AdditionalInformation',leaf('sequenceNumber',sequence),leaf('code',code),leaf('text',text));
const rows=(tree,path)=>treeAt(tree,path).children.filter(c=>c.tag==='AdditionalInformation');
const values=row=>Object.fromEntries(row.children.map(c=>[c.tag,c.text]));
const select=(sourcePath,destinationPath,sourceIndex=0,destinationIndex=0)=>({sourcePath,tag:'AdditionalInformation',sourceIndex,destinationPath,destinationIndex});

function fixture(){
 return group('Declaration',leaf('LRN','SYNTHETIC-44'),group('GoodsShipment',
  info('SHIP1','1','SHIPMENT'),leaf('countryOfDestination','LT'),
  group('GoodsItem',leaf('goodsItemNumber','1'),info('MOV01','2','MOVE FROM ITEM'),leaf('descriptionOfGoods','KEEP ITEM ONE'),info('ITEM2','1','KEEP ITEM TWO')),
  group('GoodsItem',leaf('goodsItemNumber','2'),info('TARG1','1','KEEP ITEM TARGET'),leaf('descriptionOfGoods','KEEP ITEM TWO')),
  leaf('countryOfOrigin','LT')));
}

function blocked(tree,profile,options,flags){
 const before=JSON.stringify(tree),result=transferDocument(tree,profile,options,flags);
 assert.equal(result.ok,false);assert.strictEqual(result.tree,tree);assert.equal(JSON.stringify(tree),before);
 return result;
}

test('real EX profile exposes only GI→own GS and GS→explicit existing GI targets',()=>{
 const tree=fixture();
 assert.deepEqual(transferTargets(tree,gi1,'AdditionalInformation').map(x=>x.path),[gs]);
 assert.deepEqual(transferTargets(tree,gs,'AdditionalInformation').map(x=>x.path),[gi1,gi2]);
 assert.match(transferTargets(tree,gs,'AdditionalInformation')[1].label,/Prekė 2.*numeris 2/);
 for(const path of [gi1+'/AdditionalInformation[1]',gs+'/GoodsItem[0]',gs+'/GoodsItem[01]',gs+'/GoodsItem[3]','Declaration/GoodsShipment[2]','Declaration/GoodsShipment[2]/GoodsItem[1]'])assert.deepEqual(transferTargets(tree,path,'AdditionalInformation'),[]);
 assert.deepEqual(transferTargets(tree,gi1,'AdditionalReference'),[]);
});

test('one GI→GS row moves to selected middle slot preserving exact values, sequence and other fields',()=>{
 const tree=fixture(),second=info('SHIP2','3','KEEP SHIPMENT SECOND');treeAt(tree,gs).children.splice(2,0,second);
 const original=rows(tree,gi1)[0],before=JSON.stringify(tree),moved=transferDocument(tree,schema,select(gi1,gs,0,1));
 assert.equal(moved.ok,true,moved.error);assert.equal(JSON.stringify(tree),before);
 assert.deepEqual(rows(moved.tree,gs).map(values).map(x=>x.code),['SHIP1','MOV01','SHIP2']);
 assert.deepEqual(values(rows(moved.tree,gs)[1]),values(original));
 assert.deepEqual(rows(moved.tree,gs).map(values).map(x=>x.sequenceNumber),['1','2','3']);
 assert.deepEqual(rows(moved.tree,gi1).map(values).map(x=>x.code),['ITEM2']);
 assert.strictEqual(treeAt(moved.tree,gi2),treeAt(tree,gi2));
 assert.deepEqual(treeAt(moved.tree,gi1).children.filter(c=>c.tag!=='AdditionalInformation'),treeAt(tree,gi1).children.filter(c=>c.tag!=='AdditionalInformation'));
 assert.deepEqual(treeAt(moved.tree,gs).children.filter(c=>!['AdditionalInformation','GoodsItem'].includes(c.tag)),treeAt(tree,gs).children.filter(c=>!['AdditionalInformation','GoodsItem'].includes(c.tag)));
 const undone=undoDocumentTransfer(moved.tree,schema,moved.undo);assert.equal(undone.ok,true,undone.error);assert.equal(JSON.stringify(undone.tree),before);
});

test('GS→chosen GI row is inserted at the requested ordinal once, not cloned into all items',()=>{
 const tree=fixture(),before=JSON.stringify(tree),original=rows(tree,gs)[0];
 const moved=transferDocument(tree,schema,select(gs,gi2,0,1));assert.equal(moved.ok,true,moved.error);
 assert.deepEqual(rows(moved.tree,gi2).map(values).map(x=>x.code),['TARG1','SHIP1']);
 assert.deepEqual(values(rows(moved.tree,gi2)[1]),values(original));
 assert.deepEqual(rows(moved.tree,gi1).map(values).map(x=>x.code),['MOV01','ITEM2']);
 assert.equal(rows(moved.tree,gs).length,0);
 assert.equal(JSON.stringify(undoDocumentTransfer(moved.tree,schema,moved.undo).tree),before);
});

test('GS→GI undo after unrelated edits removes moved row before restoring ancestor and never duplicates it',()=>{
 const tree=fixture(),move=transferDocument(tree,schema,select(gs,gi2));assert.equal(move.ok,true,move.error);
 const edited=structuredClone(move.tree);
 treeAt(edited,gi2).children.find(c=>c.tag==='descriptionOfGoods').text='LATER TARGET EDIT';
 treeAt(edited,gi1).children.find(c=>c.tag==='descriptionOfGoods').text='LATER OTHER EDIT';
 const result=undoDocumentTransfer(edited,schema,move.undo);assert.equal(result.ok,true,result.error);
 const expected=structuredClone(tree);
 treeAt(expected,gi2).children.find(c=>c.tag==='descriptionOfGoods').text='LATER TARGET EDIT';
 treeAt(expected,gi1).children.find(c=>c.tag==='descriptionOfGoods').text='LATER OTHER EDIT';
 assert.deepEqual(result.tree,expected);
 assert.equal(rows(result.tree,gs).filter(r=>values(r).code==='SHIP1').length,1);
 assert.equal(rows(result.tree,gi2).filter(r=>values(r).code==='SHIP1').length,0);
});

test('GI→GS undo after unrelated edits restores interleaved source slot without losing later fields',()=>{
 const tree=fixture(),move=transferDocument(tree,schema,select(gi1,gs));assert.equal(move.ok,true,move.error);
 const edited=structuredClone(move.tree);
 treeAt(edited,gi1).children.find(c=>c.tag==='descriptionOfGoods').text='LATER SOURCE EDIT';
 treeAt(edited,gi2).children.find(c=>c.tag==='descriptionOfGoods').text='LATER OTHER EDIT';
 const result=undoDocumentTransfer(edited,schema,move.undo);assert.equal(result.ok,true,result.error);
 const expected=structuredClone(tree);
 treeAt(expected,gi1).children.find(c=>c.tag==='descriptionOfGoods').text='LATER SOURCE EDIT';
 treeAt(expected,gi2).children.find(c=>c.tag==='descriptionOfGoods').text='LATER OTHER EDIT';
 assert.deepEqual(result.tree,expected);
});

test('empty source and destination lists are valid, source can lose its only optional row',()=>{
 const tree=group('Declaration',group('GoodsShipment',group('GoodsItem',leaf('goodsItemNumber','1'),info('ONLY1','1')),group('GoodsItem',leaf('goodsItemNumber','2'))));
 const move=transferDocument(tree,schema,select(gi1,gs));assert.equal(move.ok,true,move.error);
 assert.equal(rows(move.tree,gi1).length,0);assert.deepEqual(rows(move.tree,gs).map(values).map(x=>x.code),['ONLY1']);
 const back=transferDocument(move.tree,schema,select(gs,gi2));assert.equal(back.ok,true,back.error);
 assert.equal(rows(back.tree,gs).length,0);assert.deepEqual(rows(back.tree,gi2).map(values).map(x=>x.code),['ONLY1']);
});

test('invalid direction, source/target ordinals and readOnly reject atomically',()=>{
 const tree=fixture();
 for(const options of [select(gi1,gi2),select(gs,gs),select(gs,gs+'/GoodsItem[3]'),select(gs,'Declaration/GoodsShipment[2]/GoodsItem[1]'),select(gs,gs+'/GoodsItem[01]'),select(gi1,gs,2),select(gi1,gs,-1),select(gi1,gs,0,-1),select(gi1,gs,0,2),select(gi1,gs,0,0.5),{...select(gi1,gs),destinationIndex:undefined}])blocked(tree,schema,options);
 blocked(tree,schema,select(gs,gi1),{readOnly:true});
});

test('destination limit 99 and source minimum block without changing either list',()=>{
 const destinationFull=fixture();treeAt(destinationFull,gs).children.push(...Array.from({length:98},(_,i)=>info('FULL1',String(i+2),'SYNTHETIC')));
 assert.equal(rows(destinationFull,gs).length,99);assert.match(blocked(destinationFull,schema,select(gi1,gs)).error,/talpa/);
 const sourceRequired=fixture(),profile=structuredClone(schema),giSchema=profile.children.find(c=>c.tag==='GoodsShipment').children.find(c=>c.tag==='GoodsItem').children.find(c=>c.tag==='AdditionalInformation');
 giSchema.min=2;assert.match(blocked(sourceRequired,profile,select(gi1,gs)).error,/privaloma/);
 const sourceOverfull=fixture();treeAt(sourceOverfull,gi1).children.push(...Array.from({length:98},(_,i)=>info('MORE1',String(i+3),'SYNTHETIC')));
 assert.equal(rows(sourceOverfull,gi1).length,100);assert.match(blocked(sourceOverfull,schema,select(gi1,gs)).error,/talpa/);
});

test('missing required, unsupported even empty, duplicate and nested source fields are never dropped',()=>{
 for(const mutate of [
  row=>{row.children=row.children.filter(c=>c.tag!=='code')},
  row=>{row.children=row.children.filter(c=>c.tag!=='sequenceNumber')},
  row=>{row.children.push(leaf('unsupported',''))},
  row=>{row.children.push(leaf('code','DUP01'))},
  row=>{row.children.find(c=>c.tag==='text').children.push(leaf('nested','KEEP'))},
 ]){const tree=fixture();mutate(rows(tree,gi1)[0]);blocked(tree,schema,select(gi1,gs));}
});

test('Undo refuses later edits, insertion, removal or reorder of either affected information list',()=>{
 for(const selection of [select(gi1,gs),select(gs,gi2)]){
  const move=transferDocument(fixture(),schema,selection);assert.equal(move.ok,true,move.error);
  for(const path of [selection.sourcePath,selection.destinationPath])for(const action of ['edit','insert','remove','reorder']){
   const edited=structuredClone(move.tree),parent=treeAt(edited,path),current=rows(edited,path);
   if(action==='edit'&&current[0])current[0].children.find(c=>c.tag==='code').text='EDIT1';
   if(action==='insert')parent.children.push(info('NEW01','9'));
   if(action==='remove'&&current[0])parent.children=parent.children.filter(c=>c!==current[0]);
   if(action==='reorder'&&current.length>1){const first=parent.children.indexOf(current[0]),last=parent.children.indexOf(current.at(-1));[parent.children[first],parent.children[last]]=[parent.children[last],parent.children[first]];}
   if(JSON.stringify(edited)===JSON.stringify(move.tree))continue;
   const before=JSON.stringify(edited),result=undoDocumentTransfer(edited,schema,move.undo);
   assert.equal(result.ok,false,`${path} ${action}`);assert.strictEqual(result.tree,edited);assert.equal(JSON.stringify(edited),before);
  }
 }
});
