import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {applyProcedurePreference,completeProcedureKey,procedureKey} from '../src/procedurePreferences.js';

const field=(tag,text='')=>({tag,text,children:[]});
const makeTree=()=>({tag:'Declaration',text:'',children:[
  field('declarationType'),field('additionalDeclarationType'),field('unchanged'),
  {tag:'GoodsShipment',text:'',children:[
    {tag:'GoodsItem',text:'',children:[
      {tag:'Procedure',text:'',children:[field('requestedProcedure'),field('previousProcedure'),field('otherCode')]},
      field('grossMass'),
    ]},
  ]},
]});
const spec={id:'ex-ie515-3.10',mode:'new_declaration'};
const entry={key:{profile_id:'ex-ie515-3.10',declaration_type:'EX',additional_declaration_type:'A',requested_procedure:'10',previous_procedure:'00'},bd_collection:null,kind:null};
const child=(node,tag)=>node.children.find(item=>item.tag===tag);
const item=tree=>child(child(tree,'GoodsShipment'),'GoodsItem');
const procedure=tree=>child(item(tree),'Procedure');

test('exact five-part key retains leading zero and profile',()=>{
  assert.equal(procedureKey(entry),JSON.stringify(['ex-ie515-3.10','EX','A','10','00']));
  assert.notEqual(procedureKey(entry),procedureKey({...entry,key:{...entry.key,previous_procedure:'0'}}));
  assert.notEqual(procedureKey(entry),procedureKey({...entry,key:{...entry.key,profile_id:'im-ie415-3.10'}}));
  assert.equal(completeProcedureKey({...entry,key:{...entry.key,previous_procedure:''}}),false);
});

test('explicit new blank application changes four mapped codes and preserves all other fields',()=>{
  const before=makeTree(),snapshot=structuredClone(before);
  const result=applyProcedurePreference(before,spec,entry,{isNewBlank:true});
  assert.equal(result.ok,true);assert.equal(result.changed,true);assert.equal(result.changes.length,4);
  assert.equal(child(result.tree,'declarationType').text,'EX');
  assert.equal(child(result.tree,'additionalDeclarationType').text,'A');
  assert.equal(child(procedure(result.tree),'requestedProcedure').text,'10');
  assert.equal(child(procedure(result.tree),'previousProcedure').text,'00');
  assert.equal(child(procedure(result.tree),'otherCode').text,'');
  assert.equal(child(item(result.tree),'grossMass').text,'');
  assert.deepEqual(before,snapshot); // no mutation of source tree
  assert.deepEqual(result.tree.children.map(n=>n.tag),before.children.map(n=>n.tag));
});

test('existing, copied, imported, busy and read-only contexts never change source',()=>{
  for(const options of [{isNewBlank:false},{isNewBlank:true,readOnly:true},{isNewBlank:true,busy:true}]){
    const tree=makeTree(),result=applyProcedurePreference(tree,spec,entry,options);
    assert.equal(result.ok,false);assert.equal(result.changed,false);assert.equal(result.tree,tree);
  }
});

test('filled targets or unrelated operator fields are never overwritten',()=>{
  for(const modify of [
    tree=>{child(tree,'declarationType').text='IM'},
    tree=>{child(item(tree),'grossMass').text='250'},
  ]){
    const tree=makeTree();modify(tree);const snapshot=structuredClone(tree);
    const result=applyProcedurePreference(tree,spec,entry,{isNewBlank:true});
    assert.equal(result.ok,false);assert.deepEqual(tree,snapshot);
  }
});

test('mixed goods, missing hierarchy, incomplete key or wrong profile cannot receive defaults',()=>{
  const mixed=makeTree();child(mixed,'GoodsShipment').children.push(structuredClone(item(mixed)));
  assert.equal(applyProcedurePreference(mixed,spec,entry,{isNewBlank:true}).ok,false);
  const missing=makeTree();child(missing,'GoodsShipment').children=[];
  assert.equal(applyProcedurePreference(missing,spec,entry,{isNewBlank:true}).ok,false);
  const incomplete={...entry,key:{...entry.key,previous_procedure:''}};
  assert.equal(applyProcedurePreference(makeTree(),spec,incomplete,{isNewBlank:true}).ok,false);
  assert.equal(applyProcedurePreference(makeTree(),{id:'im-ie415-3.10',mode:'new_declaration'},entry,{isNewBlank:true}).ok,false);
});

test('current official EX profile blank has the four exact targets and applies without altering other nodes',()=>{
  const profile=JSON.parse(readFileSync(new URL('../../backend/app/customs/forms/ex-ie515-3.10.json',import.meta.url),'utf8'));
  const blank=schema=>({tag:schema.tag,text:'',children:schema.children.flatMap(childSchema=>
    childSchema.system?[]:Array.from({length:childSchema.children.length?childSchema.min:1},()=>blank(childSchema)))});
  const before=blank(profile.tree),snapshot=structuredClone(before);
  const result=applyProcedurePreference(before,profile,entry,{isNewBlank:true});
  assert.equal(result.ok,true,result.error);
  assert.equal(result.changes.length,4);
  assert.equal(child(procedure(result.tree),'previousProcedure').text,'00');
  assert.deepEqual(before,snapshot);
  assert.equal(JSON.stringify(result.tree).replace('"EX"','""').replace('"A"','""').replace('"10"','""').replace('"00"','""'),JSON.stringify(before));
});
