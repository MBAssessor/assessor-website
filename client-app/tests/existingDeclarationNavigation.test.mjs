import {test} from 'node:test';
import assert from 'node:assert/strict';
import {openExistingDeclaration} from '../src/existingDeclarationNavigation.js';

test('prepared declaration opens its existing Records window',()=>{
  const calls=[];
  openExistingDeclaration(1,{openWindow:to=>calls.push(to),onInline:()=>assert.fail('Second editor')});
  assert.deepEqual(calls,['/records/1']);
});

test('invalid identifiers never reach navigation or a new-declaration route',()=>{
  for(const id of [0,-1,null,'1','../new',NaN,Infinity,1.5]) {
    assert.throws(()=>openExistingDeclaration(id,{openWindow:()=>assert.fail('Invalid route')}));
  }
});

test('workspace refusal does not bypass its capacity or unsaved-input guard',()=>{
  assert.equal(openExistingDeclaration(1,{openWindow:()=>false,onInline:()=>assert.fail('Guard bypass')}),false);
});

test('standalone callers retain the same existing-record fallback',()=>{
  assert.equal(openExistingDeclaration(1,{onInline:id=>id}),1);
  assert.throws(()=>openExistingDeclaration(1));
});
