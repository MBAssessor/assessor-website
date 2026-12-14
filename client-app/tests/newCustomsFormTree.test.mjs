import test from 'node:test';
import assert from 'node:assert/strict';
import {initializeNewFormTree} from '../src/newCustomsFormTree.js';
import {blankNode,paperField,setPaperValue} from '../src/paperBlankModel.js';
import {bdTypeValues} from '../src/bdTypeModel.js';

const leaf=tag=>({tag,children:[],min:0,max:1,system:false});
const group=(tag,children,max=1)=>({tag,children,min:1,max,system:false});
const spec={id:'ex-ie515-3.10',mode:'new_declaration',tree:group('Declaration',[
  leaf('declarationType'),leaf('additionalDeclarationType'),
  group('GoodsShipment',[group('GoodsItem',[
    leaf('goodsItemNumber'),leaf('descriptionOfGoods'),leaf('netMass'),
    group('Procedure',[leaf('requestedProcedure'),leaf('previousProcedure')]),
  ],9999)]),
])};
const defaults={declarationType:'EX',additionalDeclarationType:'A',requestedProcedure:'10',previousProcedure:'00'};
const settings={preferences:{ask:false,defaults},now:new Date(2026,10,3,12)};
const item='Declaration/GoodsShipment[1]/GoodsItem[1]';
const value=(tree,path)=>paperField(spec,tree,path).value;

test('a staff partial default fills only the additional type on either new source',()=>{
 const before=blankNode(spec.tree),staffPreferences={settings:{additional_declaration_type_default:'A'}};
 const next=initializeNewFormTree(spec,before,{staffPreferences});
 assert.equal(value(next,'Declaration/additionalDeclarationType[1]'),'A');
 assert.equal(value(next,'Declaration/declarationType[1]'),'');
 assert.equal(value(next,item+'/Procedure[1]/requestedProcedure[1]'),'');
 assert.equal(value(next,item+'/Procedure[1]/previousProcedure[1]'),'');
 assert.equal(value(before,'Declaration/additionalDeclarationType[1]'),'');
});
test('staff defaults never replace existing choices or initialize saved/read-only forms',()=>{
 const staffPreferences={settings:{additional_declaration_type_default:'A'}};
 const before=setPaperValue(spec,blankNode(spec.tree),'Declaration/additionalDeclarationType[1]','B');
 assert.equal(value(initializeNewFormTree(spec,before,{staffPreferences}),'Declaration/additionalDeclarationType[1]'),'B');
 const empty=blankNode(spec.tree);
 for(const context of [{recordId:1},{readOnly:true},{messageMode:true}])assert.equal(initializeNewFormTree(spec,empty,{...context,staffPreferences}),empty);
 assert.equal(value(initializeNewFormTree(spec,empty),'Declaration/additionalDeclarationType[1]'),'');
});

test('a populated new proposal receives the same saved defaults as a manual new blank',()=>{
 const blank=blankNode(spec.tree);
 let proposal=setPaperValue(spec,blank,item+'/descriptionOfGoods[1]','Source reviewed description');
 proposal=setPaperValue(spec,proposal,item+'/netMass[1]','20000');
 const before=structuredClone(proposal);
 const manual=initializeNewFormTree(spec,blank,settings);
 const populated=initializeNewFormTree(spec,proposal,settings);
 assert.deepEqual(bdTypeValues(spec,populated),bdTypeValues(spec,manual));
 assert.deepEqual(bdTypeValues(spec,populated),defaults);
 assert.equal(value(populated,item+'/goodsItemNumber[1]'),'1');
 assert.equal(populated.paper_data.values.signature_date,'2026-11-03');
 assert.equal(value(populated,item+'/descriptionOfGoods[1]'),'Source reviewed description');
 assert.equal(value(populated,item+'/netMass[1]'),'20000');
 assert.deepEqual(proposal,before);
});

test('no configured preferences do not invent declaration type or procedure',()=>{
 const result=initializeNewFormTree(spec,blankNode(spec.tree),{now:settings.now});
 assert.deepEqual(bdTypeValues(spec,result),{declarationType:'',additionalDeclarationType:'',requestedProcedure:'',previousProcedure:''});
 assert.equal(value(result,item+'/goodsItemNumber[1]'),'1');
});

test('existing nonempty scope, goods number, provenance and explicit cleared date are preserved',()=>{
 let source=setPaperValue(spec,blankNode(spec.tree),'Declaration/declarationType[1]','EU');
 source=setPaperValue(spec,source,item+'/goodsItemNumber[1]','7');
 source.paper_data={version:1,profile:spec.id,values:{signature_date:''}};
 source.registry_snapshot={id:'preserved-provenance'};
 const result=initializeNewFormTree(spec,source,settings);
 assert.deepEqual(result,source);
 assert.equal(value(result,'Declaration/additionalDeclarationType[1]'),'');
});

test('saved records, read-only forms and related messages never receive new defaults',()=>{
 const source=blankNode(spec.tree);
 for(const scope of [{recordId:1},{readOnly:true},{messageMode:true}]) {
  assert.equal(initializeNewFormTree(spec,source,{...settings,...scope}),source);
 }
 assert.equal(initializeNewFormTree({...spec,mode:'related_message'},source,settings),source);
});

test('repeated initialization is idempotent and does not update the saved date',()=>{
 const first=initializeNewFormTree(spec,blankNode(spec.tree),settings);
 const again=initializeNewFormTree(spec,first,{...settings,now:new Date(2026,10,4,12)});
 assert.equal(again,first);
 assert.equal(again.paper_data.values.signature_date,'2026-11-03');
});
