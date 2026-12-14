import {test} from 'node:test';
import assert from 'node:assert/strict';
import {documentDuplicateWarnings,currentValidationReport} from '../src/documentDuplicateWarnings.js';
import {documentSummary} from '../src/documentSummary.js';
const path='Declaration/GoodsShipment[1]/GoodsItem[1]/SupportingDocument';
const scope={profileId:'ex-ie515-3.10',recordId:10,baseDatasetId:20};
const issue=(ordinal,message='Šis įrašas kartojasi su šio sąrašo 1 eilute.')=>({kind:'conditional',rules:['R1233LT'],path:path+`[${ordinal}]/referenceNumber[1]`,message});
const mark=(issues,extra={})=>documentDuplicateWarnings({profileId:scope.profileId,path,tag:'SupportingDocument',rowCount:3,issues,...extra});

test('mark only diagnosed rows, never infer counterpart from Lithuanian prose',()=>{
 const warnings=mark([issue(2),issue(3)]);
 assert.deepEqual([...warnings.keys()],[1,2]);assert.equal(warnings.has(0),false);
 assert.deepEqual(warnings.get(1),[issue(2).message]);
});
test('equal document numbers alone and unrelated issues never create marks',()=>{
 assert.equal(mark([]).size,0);
 assert.equal(mark([{...issue(2),rules:['R589LT']},{...issue(3),kind:'xsd'},{...issue(1),rules:['R1037LT']},{...issue(1),rules:['R1233LT','R589LT']}]).size,0);
});
test('only the exact parent collection and expected anchor can be marked',()=>{
 const otherParent={...issue(2),path:issue(2).path.replace('GoodsItem[1]','GoodsItem[2]')};
 const otherLevel={...issue(2),path:issue(2).path.replace('/GoodsItem[1]','')};
 const otherGroup={...issue(2),path:issue(2).path.replace('SupportingDocument','PreviousDocument')};
 const otherLeaf={...issue(2),path:issue(2).path.replace('referenceNumber','sequenceNumber')};
 assert.equal(mark([otherParent,otherLevel,otherGroup,otherLeaf]).size,0);
});
test('AdditionalInformation uses its existing code diagnostic without number searching',()=>{
 const infoPath=path.replace('SupportingDocument','AdditionalInformation');
 const warnings=mark([{...issue(2),path:infoPath+'[2]/code[1]'}],{path:infoPath,tag:'AdditionalInformation'});
 assert.deepEqual([...warnings.keys()],[1]);
 assert.equal(mark([{...issue(2),path:infoPath+'[2]/referenceNumber[1]'}],{path:infoPath,tag:'AdditionalInformation'}).size,0);
});
test('no EX rules leak into other profiles or non-document collections',()=>{
 for(const extra of [{profileId:'im-ie415-3.10'},{profileId:undefined},{tag:'Authorisation'},{tag:'GoodsItem'},{path:'Declaration/OtherGroup'}])assert.equal(mark([issue(2)],extra).size,0);
});
test('invalid, out-of-range or unstructured paths fail closed',()=>{
 const broken=[null,{...issue(2),path:42},{...issue(2),message:''},{...issue(2),path:path+'[0]/referenceNumber[1]'},{...issue(2),path:path+'[02]/referenceNumber[1]'},{...issue(2),path:path+'[4]/referenceNumber[1]'},{...issue(2),path:path+'[9007199254740993]/referenceNumber[1]'},{...issue(2),path:path+'[2]/referenceNumber[2]'},{...issue(2),path:path+'[2]/referenceNumber[1]/extra'}];
 assert.equal(mark(broken).size,0);assert.equal(mark([issue(2)],{rowCount:0}).size,0);
});
test('filtered summaries retain original diagnostic ordinals, including hidden related rows',()=>{
 const rows=['A','B','C'].map(text=>({n:{children:[{tag:'referenceNumber',text}]}}));
 const summary=documentSummary(rows,[{tag:'referenceNumber'}],'C'),warnings=mark([issue(2),issue(3)]);
 assert.deepEqual(summary,[{index:2,values:['C']}]);assert.equal(warnings.has(summary[0].index),true);assert.equal(warnings.has(0),false);
});
test('diagnostic messages and source are immutable; repeated messages do not duplicate labels',()=>{
 const messages=[issue(2,'<b>Originalus tekstas</b>'),issue(2,'<b>Originalus tekstas</b>'),issue(2,'Kita pastaba')];
 const before=JSON.stringify(messages);assert.deepEqual(mark(messages).get(1),['<b>Originalus tekstas</b>','Kita pastaba']);assert.equal(JSON.stringify(messages),before);
});
test('current report belongs to the exact checked tree and record/version/profile',()=>{
 const tree={tag:'Declaration',children:[]},result={issues:[issue(2)]},checked={...scope,tree,result};
 assert.strictEqual(currentValidationReport(checked,tree,scope),result);
 for(const extra of [{profileId:'ie513-3.10'},{recordId:11},{baseDatasetId:21}])assert.equal(currentValidationReport(checked,tree,{...scope,...extra}),null);
 assert.equal(currentValidationReport(checked,structuredClone(tree),scope),null);
});
test('editing/removal/reordering suppresses old paths and late responses until recheck',()=>{
 const before={tag:'Declaration',children:[{tag:'SupportingDocument',text:'A'},{tag:'SupportingDocument',text:'A'}]};
 const result={issues:[issue(2)]},old={...scope,tree:before,result};
 for(const children of [[before.children[1],before.children[0]],[before.children[0]],[{tag:'SupportingDocument',text:'B'},before.children[1]]]){
  const edited={...before,children};assert.equal(currentValidationReport(old,edited,scope),null);
  const fresh={...scope,tree:edited,result:{issues:[]}};assert.equal(currentValidationReport(fresh,edited,scope).issues.length,0);
 }
 assert.equal(currentValidationReport({...old,invalidated:true},before,scope),null);
 assert.equal(currentValidationReport(null,before,scope),null);
});
