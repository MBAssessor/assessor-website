import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {blankNode,paperField,setPaperValue,replacePaperNode} from '../src/paperBlankModel.js';
import {changeExOrigin,exOriginRegionState,exRegionResponse,exRegionContext,exRegionSelectionAllowed,EX_REGION_PATH} from '../src/exOriginRegion.js';
const spec=JSON.parse(fs.readFileSync(new URL('../../backend/app/customs/forms/ex-ie515-3.10.json',import.meta.url),'utf8'));
const item=i=>`Declaration/GoodsShipment[1]/GoodsItem[${i}]`,country=i=>item(i)+'/countryOfOrigin[1]',region=i=>item(i)+'/regionOfDispatch[1]';
function fixture(){let tree=blankNode(spec.tree);for(const i of [1,2]){tree=setPaperValue(spec,tree,country(i),'LT');tree=setPaperValue(spec,tree,region(i),i===1?'V':'K')}return tree}
test('region active and required only for same LT item; reading never changes old values',()=>{
 let tree=fixture();tree=setPaperValue(spec,tree,country(2),'PL');const before=JSON.stringify(tree);
 assert.equal(exOriginRegionState(spec,tree,region(1)).editable,true);
 assert.equal(exOriginRegionState(spec,tree,region(1)).required,true);
 assert.equal(exOriginRegionState(spec,tree,region(2)).editable,false);
 assert.equal(exOriginRegionState(spec,tree,region(2)).value,'K');
 assert.equal(exOriginRegionState(spec,tree,region(1),true).editable,false);
 assert.equal(JSON.stringify(tree),before);
});
test('explicit foreign origin change clears only its region in one immutable tree',()=>{
 const tree=fixture(),before=JSON.stringify(tree),next=changeExOrigin(spec,tree,country(1),'PL');
 assert.equal(paperField(spec,next,country(1)).value,'PL');assert.equal(paperField(spec,next,region(1)).value,'');
 assert.equal(paperField(spec,next,country(2)).value,'LT');assert.equal(paperField(spec,next,region(2)).value,'K');assert.equal(JSON.stringify(tree),before);
});
test('clear origin clears its region; unchanged origin does not cause hidden cleanup',()=>{
 const tree=fixture(),next=changeExOrigin(spec,tree,country(1),'');assert.equal(paperField(spec,next,region(1)).value,'');
 assert.equal(changeExOrigin(spec,tree,country(1),'LT'),tree);
 const old=setPaperValue(spec,tree,country(1),'PL');assert.equal(changeExOrigin(spec,old,country(1),'PL'),old);
});
test('readonly and other profile cannot mutate; ambiguity blocks; new LT never guesses region',()=>{
 const tree=fixture();assert.throws(()=>changeExOrigin(spec,tree,country(1),'PL',{readOnly:true}));
 assert.throws(()=>changeExOrigin({...spec,id:'im-ie415-3.10'},tree,country(1),'PL'));
 const foreign=changeExOrigin(spec,tree,country(1),'PL'),lt=changeExOrigin(spec,foreign,country(1),'LT');assert.equal(paperField(spec,lt,region(1)).value,'');
 const changed=structuredClone(tree),g=paperField(spec,changed,item(1)).node;g.children.push({tag:'countryOfOrigin',text:'PL',children:[]});
 assert.equal(exOriginRegionState(spec,changed,region(1)).editable,false);assert.throws(()=>changeExOrigin(spec,changed,country(1),'PL'));
});
const day='2026-10-30',data={list_id:'7LT',on:day,field:{path:EX_REGION_PATH},available:true,items:[{code:'V',label:'Vilniaus apskritis'}],has_more:false};
test('dated exact list/path response accepted; wrong list date path or malformed item rejected',()=>{
 assert.equal(exRegionResponse(data,day),data);
 for(const replacement of [{list_id:'419COM'},{on:'2026-10-29'},{field:{path:'wrong'}},{items:[{code:'',label:'X'}]},{available:false}])assert.throws(()=>exRegionResponse({...data,...replacement},day));
});
test('stale dialog blocked on item, record, user, tenant, readonly or origin change',()=>{
 const ctx={spec,tree:fixture(),recordId:1,clientId:1,userId:1,readOnly:false},opened=exRegionContext(ctx,region(1),day);
 assert.equal(exRegionSelectionAllowed(opened,opened,'V',data,day),true);
 for(const current of [exRegionContext(ctx,region(2),day),...Object.entries({recordId:2,clientId:2,userId:2,readOnly:true}).map(([k,v])=>exRegionContext({...ctx,[k]:v},region(1),day)),exRegionContext({...ctx,tree:changeExOrigin(spec,ctx.tree,country(1),'PL')},region(1),day)])assert.equal(exRegionSelectionAllowed(opened,current,'V',data,day),false);
 assert.equal(exRegionSelectionAllowed(opened,opened,'UNKNOWN',data,day),false);
});
test('renderer integrates in paper and group editor without replacing save handlers or geometry',()=>{
 const blank=fs.readFileSync(new URL('../src/DeclarationBlank.jsx',import.meta.url),'utf8'),group=fs.readFileSync(new URL('../src/GroupEditor.jsx',import.meta.url),'utf8'),sheet=fs.readFileSync(new URL('../src/ExOriginalSheet.jsx',import.meta.url),'utf8');
 assert.match(blank,/ctx\.onChange\(changeExOrigin/);assert.match(blank,/return <ExOriginRegion/);assert.match(group,/tree:draft,onChange:setDraft/);assert.match(group,/renderField\(context,selected/);
 assert.match(sheet,/F\(\[486,475,40,21\],G\+'\/countryOfOrigin\[1\]','34a/);assert.match(sheet,/F\(\[538,475,28,21\],G\+'\/regionOfDispatch\[1\]','34b/);
});
