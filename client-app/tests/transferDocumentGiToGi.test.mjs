import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {transferDocument,transferTargets,undoDocumentTransfer,treeAt} from '../src/transferDocument.js';

const schema=JSON.parse(readFileSync(new URL('../../backend/app/customs/forms/ex-ie515-3.10.json',import.meta.url),'utf8')).tree;
const leaf=(tag,text)=>({tag,text,children:[]});
const group=(tag,...children)=>({tag,text:'',children});
const gs='Declaration/GoodsShipment[1]',source=gs+'/GoodsItem[1]',target=gs+'/GoodsItem[2]',other=gs+'/GoodsItem[3]';
const rows=(tree,path,tag='SupportingDocument')=>treeAt(tree,path).children.filter(c=>c.tag===tag);
const values=row=>Object.fromEntries(row.children.map(c=>[c.tag,c.text]));
const document=(reference,sequence='2')=>group('SupportingDocument',leaf('sequenceNumber',sequence),leaf('referenceNumber',reference),leaf('type','N380'),leaf('issuingAuthorityName',''),leaf('measurementUnitAndQualifier','KGM'),leaf('quantity','002.500000'),leaf('dateOfValidity','2026-10-16'),leaf('currency','EUR'),leaf('amount','0010.20'),leaf('documentLineItemNumber','003'));
const select=(overrides={})=>({sourcePath:source,tag:'SupportingDocument',sourceIndex:1,destinationPath:target,destinationIndex:0,...overrides});
function fixture(){
 return group('Declaration',leaf('LRN','SYNTHETIC-GI-MOVE'),group('GoodsShipment',document('SHIPMENT'),group('Consignment',group('TransportDocument',leaf('referenceNumber','TRANSPORT'))),group('GoodsItem',leaf('goodsItemNumber','11'),document('SOURCE-FIRST','1'),leaf('descriptionOfGoods','KEEP SOURCE'),document('MOVE','2'),group('AdditionalReference',leaf('referenceNumber','AFTER SOURCE')),document('SOURCE-LAST','3')),group('GoodsItem',leaf('goodsItemNumber','22'),group('PreviousDocument',leaf('referenceNumber','TARGET PREVIOUS')),document('TARGET-FIRST','9'),leaf('descriptionOfGoods','KEEP TARGET'),document('TARGET-LAST','8')),group('GoodsItem',leaf('goodsItemNumber','33'),document('OTHER ITEM')),leaf('countryOfDestination','LT')),group('GoodsShipment',group('GoodsItem',leaf('goodsItemNumber','1'),document('OTHER SHIPMENT'))));
}
function blocked(tree,profile,options,flags){
 const before=JSON.stringify(tree),result=transferDocument(tree,profile,options,flags);
 assert.equal(result.ok,false);assert.strictEqual(result.tree,tree);assert.equal(JSON.stringify(tree),before);
 return result;
}

test('GI SupportingDocument targets include shipment and other existing items, with explicit item labels',()=>{
 const tree=fixture(),targets=transferTargets(tree,source,'SupportingDocument');
 assert.deepEqual(targets.map(t=>t.path),[gs,target,other]);
 assert.match(targets[1].label,/Prekė 2.*22/);
 assert.deepEqual(transferTargets(tree,other,'SupportingDocument').map(t=>t.path),[gs,source,target]);
 assert.deepEqual(transferTargets(tree,source,'PreviousDocument').map(t=>t.path),[gs]);
 for(const tag of ['PreviousDocument','TransportDocument','AdditionalReference','AdditionalInformation'])assert(!transferTargets(tree,source,tag).some(t=>t.path===target));
 for(const path of [gs+'/GoodsItem[4]',gs+'/GoodsItem[0]',gs+'/GoodsItem[01]','Declaration/GoodsShipment[2]/GoodsItem[1]'])assert.deepEqual(transferTargets(tree,path,'SupportingDocument'),[]);
});

test('real EX move inserts sequence2 first without renumbering, merging, deduplicating or changing other trees',()=>{
 const tree=fixture(),before=JSON.stringify(tree),original=rows(tree,source)[1];
 // Identical target values remain a separate existing row after this single move.
 rows(tree,target)[0].children.find(c=>c.tag==='referenceNumber').text='MOVE';
 const originalTarget=rows(tree,target),originalSource=rows(tree,source);
 const input=JSON.stringify(tree),result=transferDocument(tree,schema,select());
 assert.equal(result.ok,true,result.error);assert.equal(JSON.stringify(tree),input);assert.notEqual(input,before);
 assert.deepEqual(rows(result.tree,source).map(values).map(v=>v.referenceNumber),['SOURCE-FIRST','SOURCE-LAST']);
 assert.deepEqual(rows(result.tree,target).map(values).map(v=>v.referenceNumber),['MOVE','MOVE','TARGET-LAST']);
 assert.deepEqual(rows(result.tree,target).map(values).map(v=>v.sequenceNumber),['2','9','8']);
 assert.deepEqual(values(rows(result.tree,target)[0]),values(original));
 for(const child of original.children)assert.strictEqual(rows(result.tree,target)[0].children.find(c=>c.tag===child.tag),child);
 assert.strictEqual(rows(result.tree,source)[0],originalSource[0]);assert.strictEqual(rows(result.tree,source)[1],originalSource[2]);
 assert.strictEqual(rows(result.tree,target)[1],originalTarget[0]);assert.strictEqual(rows(result.tree,target)[2],originalTarget[1]);
 for(const path of [other,gs+'/Consignment[1]','Declaration/GoodsShipment[2]'])assert.strictEqual(treeAt(result.tree,path),treeAt(tree,path));
 assert.strictEqual(rows(result.tree,gs)[0],rows(tree,gs)[0]);
 for(const path of [source,target])assert.deepEqual(treeAt(result.tree,path).children.filter(c=>c.tag!=='SupportingDocument'),treeAt(tree,path).children.filter(c=>c.tag!=='SupportingDocument'));
 // GI-only leaves must prevent the old shipment direction from dropping data.
 blocked(tree,schema,select({destinationPath:gs}));
});

test('explicit middle and final insertion ordinals retain both collections in selected order',()=>{
 for(const destinationIndex of [1,2]){
  const tree=fixture(),result=transferDocument(tree,schema,select({destinationIndex}));assert.equal(result.ok,true,result.error);
  const expected=['TARGET-FIRST','TARGET-LAST'];expected.splice(destinationIndex,0,'MOVE');
  assert.deepEqual(rows(result.tree,target).map(values).map(v=>v.referenceNumber),expected);
  assert.deepEqual(rows(result.tree,source).map(values).map(v=>v.referenceNumber),['SOURCE-FIRST','SOURCE-LAST']);
 }
});

test('a sole source row moves to an empty item list and undo retains later unrelated edits',()=>{
 const tree=group('Declaration',group('GoodsShipment',group('GoodsItem',leaf('goodsItemNumber','1'),document('ONLY'),leaf('descriptionOfGoods','SOURCE')),group('GoodsItem',leaf('goodsItemNumber','2'),group('AdditionalReference',leaf('referenceNumber','KEEP')))));
 const result=transferDocument(tree,schema,select({sourceIndex:0}));assert.equal(result.ok,true,result.error);
 assert.equal(rows(result.tree,source).length,0);assert.deepEqual(rows(result.tree,target).map(values).map(v=>v.referenceNumber),['ONLY']);
 const edited=structuredClone(result.tree);treeAt(edited,source).children.find(c=>c.tag==='descriptionOfGoods').text='LATER';
 const undone=undoDocumentTransfer(edited,schema,result.undo);assert.equal(undone.ok,true,undone.error);
 const expected=structuredClone(tree);treeAt(expected,source).children.find(c=>c.tag==='descriptionOfGoods').text='LATER';
 assert.deepEqual(undone.tree,expected);
});

test('same item, missing item, another shipment, unsupported groups, bad indices and readOnly fail atomically',()=>{
 const tree=fixture();
 for(const options of [
  select({destinationPath:source}),select({destinationPath:gs+'/GoodsItem[4]'}),select({destinationPath:'Declaration/GoodsShipment[2]/GoodsItem[1]'}),
  select({sourcePath:gs+'/GoodsItem[01]'}),select({sourcePath:gs+'/GoodsItem[4]'}),select({destinationPath:gs+'/GoodsItem[02]'}),
  ...['PreviousDocument','TransportDocument','AdditionalReference','AdditionalInformation'].map(tag=>select({tag})),
  ...[-1,0.5,3,undefined].map(sourceIndex=>select({sourceIndex})),
  ...[-1,0.5,3,undefined].map(destinationIndex=>select({destinationIndex})),
 ])blocked(tree,schema,options);
 blocked(tree,schema,select(),{readOnly:true});
});

test('capacity, source minimum and incompatible scalar content reject before mutation',()=>{
 const docSchema=profile=>profile.children.find(c=>c.tag==='GoodsShipment').children.find(c=>c.tag==='GoodsItem').children.find(c=>c.tag==='SupportingDocument');
 for(const arrange of [
  (tree,profile)=>{docSchema(profile).max=2;},
  (tree,profile)=>{docSchema(profile).min=3;},
  tree=>rows(tree,source)[1].children.push(leaf('unknownEmpty','')),
  tree=>rows(tree,source)[1].children.push(leaf('type','N380')),
  tree=>{rows(tree,source)[1].children.find(c=>c.tag==='type').children.push(leaf('nested','KEEP'));},
  tree=>{rows(tree,source)[1].children=rows(tree,source)[1].children.filter(c=>c.tag!=='referenceNumber');},
  (tree,profile)=>{docSchema(profile).children.find(c=>c.tag==='quantity').max=0;},
 ]){const tree=fixture(),profile=structuredClone(schema);arrange(tree,profile);blocked(tree,profile,select());}
});

test('undo without later edits restores the exact tree including all interleaved source siblings',()=>{
 const tree=fixture(),before=JSON.stringify(tree),result=transferDocument(tree,schema,select());assert.equal(result.ok,true,result.error);
 const undo=undoDocumentTransfer(result.tree,schema,result.undo);assert.equal(undo.ok,true,undo.error);assert.equal(JSON.stringify(undo.tree),before);
});

test('undo after unrelated field edits restores exact interleaved source placement and retains edits and identities',()=>{
 const tree=fixture(),result=transferDocument(tree,schema,select());assert.equal(result.ok,true,result.error);
 const edited=structuredClone(result.tree);
 treeAt(edited,other).children.find(c=>c.tag==='goodsItemNumber').text='LATER OTHER';
 treeAt(edited,source).children.find(c=>c.tag==='descriptionOfGoods').text='LATER SOURCE';
 treeAt(edited,target).children.find(c=>c.tag==='descriptionOfGoods').text='LATER TARGET';
 const unrelated=treeAt(edited,other),sourceFirst=rows(edited,source)[0],targetFirst=rows(edited,target)[1];
 const undone=undoDocumentTransfer(edited,schema,result.undo);assert.equal(undone.ok,true,undone.error);
 const expected=structuredClone(tree);
 treeAt(expected,other).children.find(c=>c.tag==='goodsItemNumber').text='LATER OTHER';
 treeAt(expected,source).children.find(c=>c.tag==='descriptionOfGoods').text='LATER SOURCE';
 treeAt(expected,target).children.find(c=>c.tag==='descriptionOfGoods').text='LATER TARGET';
 assert.deepEqual(undone.tree,expected);
 assert.strictEqual(treeAt(undone.tree,other),unrelated);assert.strictEqual(rows(undone.tree,source)[0],sourceFirst);assert.strictEqual(rows(undone.tree,target)[0],targetFirst);
});

test('undo preserves unrelated insertions/removals around the original source slot and rejects ambiguous placement',()=>{
 const result=transferDocument(fixture(),schema,select());assert.equal(result.ok,true,result.error);
 const inserted=structuredClone(result.tree);treeAt(inserted,source).children.unshift(leaf('countryOfOrigin','LT'));
 const insertedUndo=undoDocumentTransfer(inserted,schema,result.undo);assert.equal(insertedUndo.ok,true,insertedUndo.error);
 assert.deepEqual(treeAt(insertedUndo.tree,source).children.map(c=>c.tag),['countryOfOrigin','goodsItemNumber','SupportingDocument','descriptionOfGoods','SupportingDocument','AdditionalReference','SupportingDocument']);
 const removed=structuredClone(result.tree);treeAt(removed,source).children=treeAt(removed,source).children.filter(c=>c.tag!=='descriptionOfGoods');
 const removedUndo=undoDocumentTransfer(removed,schema,result.undo);assert.equal(removedUndo.ok,true,removedUndo.error);
 assert.deepEqual(rows(removedUndo.tree,source).map(values).map(v=>v.referenceNumber),['SOURCE-FIRST','MOVE','SOURCE-LAST']);
 const ambiguous=structuredClone(removed);treeAt(ambiguous,source).children=treeAt(ambiguous,source).children.filter(c=>c.tag!=='AdditionalReference');
 const rejected=undoDocumentTransfer(ambiguous,schema,result.undo);assert.equal(rejected.ok,false);assert.strictEqual(rejected.tree,ambiguous);
});

test('undo rejects changed source or destination SupportingDocument collections without partial mutation',()=>{
 const result=transferDocument(fixture(),schema,select());assert.equal(result.ok,true,result.error);
 for(const path of [source,target])for(const action of ['add','remove','edit','reorder']){
  const edited=structuredClone(result.tree),parent=treeAt(edited,path),documents=rows(edited,path);
  if(action==='add')parent.children.push(document('LATER'));
  if(action==='remove')parent.children=parent.children.filter(c=>c!==documents[0]);
  if(action==='edit')documents[0].children.find(c=>c.tag==='referenceNumber').text='LATER';
  if(action==='reorder'){const first=parent.children.indexOf(documents[0]),last=parent.children.indexOf(documents.at(-1));[parent.children[first],parent.children[last]]=[parent.children[last],parent.children[first]];}
  const before=JSON.stringify(edited),undo=undoDocumentTransfer(edited,schema,result.undo);assert.equal(undo.ok,false);assert.strictEqual(undo.tree,edited);assert.equal(JSON.stringify(edited),before);
 }
});
