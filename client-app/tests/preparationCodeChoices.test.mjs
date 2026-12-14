import test from 'node:test';
import assert from 'node:assert/strict';
import {preparationCodeBindings as bindings,preparationCodeContext,preparationCodePrerequisite,preparationCodeResponse} from '../src/preparationCodeChoices.js';
const day='2026-10-30';
const response=key=>({list_id:bindings[key].list,on:day,available:true,items:[{code:'TEST',label:'Test'}],has_more:false,filters:[],field:{path:bindings[key].path}});
test('office roles use their own declaration lists',()=>{
 assert.equal(bindings.exit_office.list,'518COM');assert.equal(bindings.presentation_office.list,'COL');assert.equal(bindings.export_office.list,'COL');
 assert.notEqual(bindings.presentation_office.path,bindings.export_office.path);
});
test('all sixteen bindings validate only their own response',()=>{
 assert.equal(Object.keys(bindings).length,16);
 for(const key of Object.keys(bindings)){const r=response(key);assert.equal(preparationCodeResponse(r,key,day),r);assert.throws(()=>preparationCodeResponse({...r,field:{path:'wrong'}},key,day));}
});
test('country context lists remain distinct',()=>{assert.equal(bindings.country.list,'514COM');assert.equal(bindings.origin.list,'419COM');assert.equal(bindings.un_locode.list,'484COM');assert.equal(bindings.additional_identifier.list,'2LT')});
test('unknown field and wrong list/date are rejected',()=>{
 assert.throws(()=>preparationCodeResponse(response('exit_office'),'missing',day));
 for(const change of [{list_id:'COL'},{on:'2026-10-29'},{field:null}])assert.throws(()=>preparationCodeResponse({...response('exit_office'),...change},'exit_office',day));
});
test('malformed and overfull lists fail without promoting old value',()=>{
 for(const change of [{items:null},{items:Array(51).fill({code:'A',label:'B'})},{items:[{code:'',label:'x'}]},{has_more:'true'},{filters:null}])assert.throws(()=>preparationCodeResponse({...response('origin'),...change},'origin',day));
});
test('unavailable lookup is allowed only without selectable rows',()=>{
 const r={...response('origin'),available:false,items:[]};assert.equal(preparationCodeResponse(r,'origin',day),r);
 assert.throws(()=>preparationCodeResponse({...r,items:[{code:'LT',label:'LT'}]},'origin',day));
});
test('procedure prerequisites never invent EX/A or 10/00',()=>{
 assert.deepEqual(preparationCodeContext({}),{declaration_type:'',additional_declaration_type:'',requested_procedure:'',previous_procedure:''});
 assert.ok(preparationCodePrerequisite('procedure',{declaration_type:'EX'}));
 assert.equal(preparationCodePrerequisite('procedure',{declaration_type:'EX',additional_declaration_type:'A'}),'');
 assert.ok(preparationCodePrerequisite('previous_procedure',{}));
 assert.equal(preparationCodePrerequisite('previous_procedure',{requested_procedure:'10'}),'');
});
test('normalization preserves declared values and excludes unrelated inputs',()=>{
 const input={requested_procedure:'10',previous_procedure:'00',unrelated:'KEEP'};
 assert.deepEqual(preparationCodeContext(input),{declaration_type:'',additional_declaration_type:'',requested_procedure:'10',previous_procedure:'00'});
 assert.equal(input.unrelated,'KEEP');
});
