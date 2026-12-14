import {test} from 'node:test';
import assert from 'node:assert/strict';
import {transferDocument,undoDocumentTransfer,transferTargets,treeAt} from '../src/transferDocument.js';
const leaf=(tag,text)=>({tag,text,children:[]}),group=(tag,...children)=>({tag,text:'',children});
const scalar=tag=>({tag,min:0,max:1,children:[]});
const docSchema=(tag,gs=false)=>({tag,min:0,max:99,children:(tag==='SupportingDocument'?['sequenceNumber','referenceNumber','type',...(gs?['documentLineItemNumber','dateOfValidity']:['dateOfValidity','documentLineItemNumber'])]:['sequenceNumber','referenceNumber','type']).map(scalar)});
const schema={tag:'Declaration',children:[{tag:'GoodsShipment',children:[docSchema('PreviousDocument',true),docSchema('SupportingDocument',true),{tag:'Consignment',children:[docSchema('TransportDocument')]},{tag:'GoodsItem',children:[scalar('goodsItemNumber'),docSchema('PreviousDocument'),docSchema('SupportingDocument'),docSchema('TransportDocument'),scalar('descriptionOfGoods')]}]}]};
const gs='Declaration/GoodsShipment[1]',gi=gs+'/GoodsItem[1]',co=gs+'/Consignment[1]';
const doc=(tag,reference='SYN')=>group(tag,...['sequenceNumber','referenceNumber','type',...(tag==='SupportingDocument'?['dateOfValidity','documentLineItemNumber']:[])].map(t=>leaf(t,{sequenceNumber:'7',referenceNumber:reference,type:'N380',dateOfValidity:'2026-09-30',documentLineItemNumber:'1'}[t])));
function base(tag){return group('Declaration',group('GoodsShipment',group('Consignment',...(tag==='TransportDocument'?[doc(tag)]:[])),group('GoodsItem',leaf('goodsItemNumber','1'),...(tag!=='TransportDocument'?[doc(tag)]:[]),leaf('descriptionOfGoods','KEEP')),group('GoodsItem',leaf('goodsItemNumber','2'),doc('SupportingDocument','SECOND'),leaf('descriptionOfGoods','OTHER'))));}
const selected=tag=>({tag,sourcePath:tag==='TransportDocument'?co:gi,sourceIndex:0,destinationPath:tag==='TransportDocument'?gi:gs,destinationIndex:0});
for(const tag of ['PreviousDocument','SupportingDocument','TransportDocument'])test(tag+': one atomic unsaved move, all values preserved, exact original undo and source immutability',()=>{
 const tree=base(tag),before=JSON.stringify(tree),move=transferDocument(tree,schema,selected(tag));assert(move.ok,move.error);assert.equal(JSON.stringify(tree),before);assert.notDeepEqual(move.tree,tree);
 const options=selected(tag),source=treeAt(move.tree,options.sourcePath),target=treeAt(move.tree,options.destinationPath);assert.equal(source.children.filter(c=>c.tag===tag).length,0);assert.equal(target.children.filter(c=>c.tag===tag).length,1);
 const original=treeAt(tree,options.sourcePath).children.find(c=>c.tag===tag),moved=target.children.find(c=>c.tag===tag);assert.deepEqual(Object.fromEntries(moved.children.map(c=>[c.tag,c.text])),Object.fromEntries(original.children.map(c=>[c.tag,c.text])));
 assert.deepEqual(treeAt(move.tree,gs+'/GoodsItem[2]'),treeAt(tree,gs+'/GoodsItem[2]'));assert(treeAt(move.tree,co));
 if(tag==='SupportingDocument')assert.deepEqual(moved.children.map(c=>c.tag),schema.children[0].children.find(c=>c.tag===tag).children.map(c=>c.tag));
 const undo=undoDocumentTransfer(move.tree,schema,move.undo);assert(undo.ok);assert.equal(JSON.stringify(undo.tree),before);
});
test('explicit insertion preserves existing target and source document order, sequence numbers and original filtered ordinal',()=>{
 const tree=base('SupportingDocument'),parent=treeAt(tree,gi),shipment=treeAt(tree,gs);parent.children.splice(2,0,doc('SupportingDocument','MOVE'),doc('SupportingDocument','LAST'));shipment.children.splice(0,0,doc('SupportingDocument','FIRST'),doc('SupportingDocument','FINAL'));
 const move=transferDocument(tree,schema,{...selected('SupportingDocument'),sourceIndex:1,destinationIndex:1});assert(move.ok);
 const refs=p=>treeAt(move.tree,p).children.filter(c=>c.tag==='SupportingDocument').map(d=>d.children.find(c=>c.tag==='referenceNumber').text);assert.deepEqual(refs(gi),['SYN','LAST']);assert.deepEqual(refs(gs),['FIRST','MOVE','FINAL']);assert.equal(JSON.stringify(undoDocumentTransfer(move.tree,schema,move.undo).tree),JSON.stringify(tree));
});
test('only approved directions, explicit target item, read-only and invalid ordinals are blocked without mutation',()=>{
 const tree=base('TransportDocument');assert.deepEqual(transferTargets(tree,co,'TransportDocument').map(t=>t.path),[gi,gs+'/GoodsItem[2]']);assert(transferDocument(tree,schema,{...selected('TransportDocument'),destinationPath:gs+'/GoodsItem[2]'}).ok);
 for(const [options,flags] of [[{...selected('TransportDocument'),destinationPath:gs},{}],[{...selected('TransportDocument'),sourceIndex:1},{}],[{...selected('TransportDocument'),sourceIndex:0.5},{}],[{...selected('TransportDocument'),destinationIndex:-1},{}],[{...selected('TransportDocument'),destinationIndex:1},{}],[selected('TransportDocument'),{readOnly:true}]]){const result=transferDocument(tree,schema,options,flags);assert(!result.ok);assert.strictEqual(result.tree,tree);}
 assert.deepEqual(transferTargets(tree,gs+'/GoodsItem[2]','TransportDocument'),[]);
});
test('unknown even-empty fields and incompatible nested content block rather than being dropped',()=>{
 for(const extra of [leaf('goodsItemIdentifier','1'),leaf('unknownEmpty',''),group('type',leaf('hiddenValue','KEEP'))]){const tree=base('PreviousDocument');treeAt(tree,gi).children.find(c=>c.tag==='PreviousDocument').children.push(extra);const result=transferDocument(tree,schema,selected('PreviousDocument'));assert(!result.ok);assert.strictEqual(result.tree,tree);assert.match(result.error,/Nepalaikom|nepalaikom|talpa/);}
});
test('destination capacity, required source minimum and scalar cardinality block atomically',()=>{
 const tree=base('PreviousDocument'),limited=structuredClone(schema);limited.children[0].children.find(c=>c.tag==='PreviousDocument').max=0;assert(!transferDocument(tree,limited,selected('PreviousDocument')).ok);
 const required=structuredClone(schema);required.children[0].children.find(c=>c.tag==='GoodsItem').children.find(c=>c.tag==='PreviousDocument').min=1;assert(!transferDocument(tree,required,selected('PreviousDocument')).ok);
 treeAt(tree,gi).children.find(c=>c.tag==='PreviousDocument').children.push(leaf('type','DUPLICATE'));assert(!transferDocument(tree,schema,selected('PreviousDocument')).ok);
});
test('undo preserves later unrelated fields, but rejects changed source/destination collections',()=>{
 const tree=base('SupportingDocument'),move=transferDocument(tree,schema,selected('SupportingDocument'));assert(move.ok);
 const edited=structuredClone(move.tree);treeAt(edited,gs+'/GoodsItem[2]').children.find(c=>c.tag==='descriptionOfGoods').text='NEW';const undo=undoDocumentTransfer(edited,schema,move.undo);assert(undo.ok);assert.equal(treeAt(undo.tree,gs+'/GoodsItem[2]').children.find(c=>c.tag==='descriptionOfGoods').text,'NEW');assert.deepEqual(treeAt(undo.tree,gi),treeAt(tree,gi));
 for(const path of [gs,gi]){const conflict=structuredClone(move.tree);treeAt(conflict,path).children.push(doc('SupportingDocument','LATER'));const blocked=undoDocumentTransfer(conflict,schema,move.undo);assert(!blocked.ok);assert.strictEqual(blocked.tree,conflict);}
});
